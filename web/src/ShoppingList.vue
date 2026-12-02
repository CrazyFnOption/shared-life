<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import Sortable from 'sortablejs'
import { ApiError, apiRequest } from './api'
import ShoppingItemName from './ShoppingItemName.vue'
import type { Source } from './types'

interface Item { id: string; name: string; purchased_at: string | null; category_id: string }
interface Category { id: string; name: string }
interface Catalog { default_category_id: string; categories: Category[]; items: Item[] }

const props = defineProps<{ source: Source; refreshKey: number; writable: boolean; visible: boolean }>()
const catalog = ref<Catalog>()
const preferenceKey = computed(() => `shopping-category:${props.source.user_id}:${props.source.family_id}`)
function storedCategory() {
  try { return localStorage.getItem(preferenceKey.value) ?? '' } catch { return '' }
}
const chosenCategory = ref(storedCategory())
const categories = computed(() => catalog.value?.categories ?? [])
const defaultCategory = computed(() => categories.value.find(category => category.id === catalog.value?.default_category_id))
const active = computed(() => categories.value.find(category => category.id === chosenCategory.value)
  ?? defaultCategory.value)
const counts = computed(() => {
  const result = new Map<string, number>()
  for (const item of catalog.value?.items ?? []) {
    result.set(item.category_id, (result.get(item.category_id) ?? 0) + 1)
  }
  return result
})
const text = ref('')
const loading = ref(true)
const saving = ref(false)
const issue = ref('')
const adding = ref(false)
const addButton = ref<HTMLButtonElement>()
const addInput = ref<HTMLInputElement>()
const todoList = ref<HTMLUListElement>()
const sorter = shallowRef<Sortable>()
const grabbed = ref(false)
const editingName = ref('')
const orderPreview = ref<Item[]>()
let ignoreEditUntil = 0
let refreshAfterDrag = false
const categoryMenu = ref<HTMLDetailsElement>()
const categoryButton = ref<HTMLElement>()
const manager = ref<HTMLDialogElement>()
const managingId = ref('')
const managedCategory = ref<HTMLSelectElement>()
const categoryEdit = ref<'new' | 'rename'>()
const categoryName = ref('')
const categoryInput = ref<HTMLInputElement>()
const movingId = ref('')
const moveTo = ref('')
const moveSelect = ref<HTMLSelectElement>()
const pending = computed(() => catalog.value?.items.filter(item => item.category_id === active.value?.id) ?? [])
const visibleItems = computed(() => orderPreview.value ?? pending.value)
const orderLocked = computed(() => !props.writable || saving.value || pending.value.length < 2)
const managed = computed(() => categories.value.find(category => category.id === managingId.value))
const managedItems = computed(() => catalog.value?.items.filter(item => item.category_id === managingId.value) ?? [])
let requestId = 0
let alive = true
let pendingAdd: { id: string; name: string; category_id: string } | undefined
let pendingCategory: { id: string; name: string } | undefined
let categoryToSelect = ''

function request<T>(path: string, body?: unknown, method?: string) {
  return apiRequest<T>(path, props.source.user_id, body, method, undefined, props.source)
}

async function load() {
  if (grabbed.value) {
    refreshAfterDrag = true
    return
  }
  const requestNumber = ++requestId
  try {
    const result = await request<Catalog>('/shopping/catalog')
    if (alive && requestNumber === requestId) {
      if (grabbed.value) {
        refreshAfterDrag = true
        return
      }
      catalog.value = { ...result, items: result.items.filter(item => !item.purchased_at) }
      if (managingId.value && !managed.value) {
        managingId.value = result.default_category_id
        clearManagementForms()
      }
      if (categoryToSelect) {
        managingId.value = result.categories.find(category => category.name === categoryToSelect)?.id ?? managingId.value
        categoryToSelect = ''
      }
      issue.value = ''
    }
  } catch {
    if (alive && requestNumber === requestId) issue.value = '暂时无法读取采购清单。'
  } finally {
    if (alive && requestNumber === requestId) loading.value = false
  }
}

async function save(path: string, body: unknown, method: 'POST' | 'PUT' | 'DELETE') {
  if (!props.writable || saving.value) return false
  saving.value = true
  issue.value = ''
  try {
    await request<void>(path, body, method)
    if (alive) await load()
    return true
  } catch (error) {
    if (alive) {
      const code = error instanceof ApiError ? error.code : ''
      if (code === 'shopping_order_changed') {
        await load()
        if (alive && !issue.value) issue.value = '清单已更新，请重新拖动。'
      } else if (code === 'shopping_item_removed') {
        pendingAdd = undefined
        text.value = ''
        await load()
        if (alive && !issue.value) issue.value = '这项物品已从清单移除。'
      } else if (code === 'shopping_item_not_found') {
        await load()
      } else if (code === 'shopping_category_deleted') {
        pendingCategory = undefined
        issue.value = '该分类已被删除。如需重新创建，请再点一次保存。'
      } else {
        issue.value = code === 'shopping_category_name_taken'
          ? '这个分类名称已存在。' : '保存结果未确认，请同步或重试。'
      }
    }
    return false
  } finally {
    if (alive) saving.value = false
  }
}

async function toggleAdd() {
  adding.value = !adding.value
  await nextTick()
  if (adding.value) addInput.value?.focus()
  else addButton.value?.focus()
}

async function add() {
  const name = text.value.trim()
  const category_id = active.value?.id
  if (!name || !category_id || saving.value) return
  if (pendingAdd?.name !== name || pendingAdd.category_id !== category_id) {
    pendingAdd = { id: crypto.randomUUID(), name, category_id }
  }
  if (await save('/shopping', pendingAdd, 'POST')) {
    text.value = ''
    pendingAdd = undefined
    await nextTick()
    addInput.value?.focus()
    if (todoList.value) todoList.value.scrollTop = todoList.value.scrollHeight
  }
}

function beginNameEdit(key: string) {
  if (!grabbed.value && Date.now() >= ignoreEditUntil) editingName.value = key
}

function endNameEdit(key: string) {
  if (editingName.value === key) editingName.value = ''
}

function dismissNameEdit(event: PointerEvent) {
  if (editingName.value && !saving.value && !(event.target instanceof Element && event.target.closest('.shopping-name-edit'))) {
    editingName.value = ''
  }
}

async function saveOrder(before: Item[], after: Item[], category: string) {
  if (orderLocked.value || active.value?.id !== category) return
  orderPreview.value = after
  try {
    await save('/shopping/categories/' + encodeURIComponent(category) + '/order', {
      previous: before.map(item => item.id), items: after.map(item => item.id),
    }, 'PUT')
  } finally {
    orderPreview.value = undefined
  }
}

function nudgeItem(item: Item, delta: number) {
  const category = active.value?.id
  if (!category || editingName.value || grabbed.value || orderLocked.value) return
  const before = pending.value
  const index = before.findIndex(row => row.id === item.id)
  const destination = index + delta
  if (index < 0 || destination < 0 || destination >= before.length) return
  const after = [...before]
  after.splice(index, 1)
  after.splice(destination, 0, item)
  void saveOrder(before, after, category)
}

watch([todoList, () => props.visible], ([list, visible], _, onCleanup) => {
  if (!list || !visible) return
  refreshAfterDragIfNeeded()
  let before: Item[] = []
  let category = ''
  let originalNext: Node | null = null
  const sortable = Sortable.create(list, {
    draggable: '.shopping-row',
    handle: '.shopping-name-button',
    disabled: orderLocked.value,
    delay: 220,
    touchStartThreshold: 6,
    forceFallback: true,
    fallbackTolerance: 4,
    fallbackOnBody: true,
    animation: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 140,
    easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
    ghostClass: 'shopping-sort-placeholder',
    chosenClass: 'shopping-sort-chosen',
    fallbackClass: 'shopping-sort-float',
    scroll: list,
    scrollSensitivity: 36,
    scrollSpeed: 9,
    bubbleScroll: false,
    onChoose(event) {
      grabbed.value = true
      editingName.value = ''
      before = [...pending.value]
      category = active.value?.id ?? ''
      originalNext = event.item.nextSibling
    },
    onUnchoose() {
      if (grabbed.value) ignoreEditUntil = Date.now() + 180
      grabbed.value = false
      queueMicrotask(refreshAfterDragIfNeeded)
    },
    onEnd(event) {
      // Sortable moves real nodes. Restore Vue's original DOM before Vue
      // applies the final order so keyed rows and focus stay in sync.
      const ids = sortable.toArray()
      const top = list.scrollTop
      list.insertBefore(event.item, originalNext)
      list.scrollTop = top
      const origin = 'originalEvent' in event ? event.originalEvent : undefined
      if (origin instanceof Event && ['touchcancel', 'pointercancel'].includes(origin.type)) return
      if (!category || ids.length !== before.length || ids.every((id, index) => id === before[index]?.id)) return
      const indexed = new Map(before.map(item => [item.id, item]))
      const ordered = ids.map(id => indexed.get(id))
      if (ordered.every((item): item is Item => !!item)) void saveOrder(before, ordered, category)
    },
  })
  sorter.value = sortable
  onCleanup(() => {
    if (Sortable.active === sortable) Sortable.ghost?.remove()
    sortable.destroy()
    sorter.value = undefined
    grabbed.value = false
  })
}, { flush: 'post' })
watch(orderLocked, locked => sorter.value?.option('disabled', locked))

function renameItem(item: Item, name: string) {
  return save('/shopping/' + encodeURIComponent(item.id) + '/name', { name }, 'PUT')
}

function completePurchase(item: Item) {
  void save('/shopping/' + encodeURIComponent(item.id), { purchased: true }, 'PUT')
}

function closeMenu(focus = false) {
  if (categoryMenu.value) categoryMenu.value.open = false
  if (focus) categoryButton.value?.focus()
}

function dismissMenu(event: MouseEvent) {
  if (categoryMenu.value?.open && !categoryMenu.value.contains(event.target as Node)) closeMenu()
}

function chooseCategory(category: Category) {
  editingName.value = ''
  chosenCategory.value = category.id
  try { localStorage.setItem(preferenceKey.value, category.id) } catch { /* Optional preference. */ }
  closeMenu(true)
}

function clearManagementForms() {
  editingName.value = ''
  categoryToSelect = ''
  categoryEdit.value = undefined
  movingId.value = ''
  moveTo.value = ''
}

function openManager() {
  closeMenu(true)
  clearManagementForms()
  managingId.value = active.value?.id ?? ''
  manager.value?.showModal()
}

function closeManager() {
  if (!saving.value) {
    editingName.value = ''
    manager.value?.close()
  }
}

async function editCategory(mode: 'new' | 'rename') {
  categoryEdit.value = mode
  categoryName.value = mode === 'new' ? '' : categories.value.find(category => category.id === managingId.value)?.name ?? ''
  movingId.value = ''
  await nextTick()
  categoryInput.value?.focus()
  categoryInput.value?.select()
}

async function saveCategory() {
  const name = categoryName.value.trim()
  if (!name) return
  if (categoryEdit.value === 'new') {
    if (pendingCategory?.name !== name) pendingCategory = { id: crypto.randomUUID(), name }
    if (!await save('/shopping/categories', pendingCategory, 'POST')) return
    pendingCategory = undefined
    if (issue.value) {
      categoryToSelect = name
      issue.value = '分类已保存，刷新后即可查看。'
    } else {
      managingId.value = categories.value.find(category => category.name === name)?.id ?? managingId.value
    }
  } else if (!await save('/shopping/categories/' + encodeURIComponent(managingId.value), { name }, 'PUT')) {
    return
  }
  categoryEdit.value = undefined
  await nextTick()
  managedCategory.value?.focus()
}

async function deleteCategory() {
  const category = managed.value
  const fallback = defaultCategory.value
  if (!category || !fallback || category.id === fallback.id || !props.writable || saving.value) return
  if (!window.confirm(`删除「${category.name}」？其中的物品将移到「${fallback.name}」。`)) return
  if (await save('/shopping/categories/' + encodeURIComponent(category.id), undefined, 'DELETE')) {
    clearManagementForms()
    managingId.value = fallback.id
    await nextTick()
    managedCategory.value?.focus()
  }
}

async function beginMove(item: Item) {
  categoryEdit.value = undefined
  movingId.value = item.id
  moveTo.value = ''
  await nextTick()
  moveSelect.value?.focus()
}

async function moveItem(item: Item) {
  if (!moveTo.value) return
  if (await save('/shopping/' + encodeURIComponent(item.id) + '/category', { category_id: moveTo.value }, 'PUT')) {
    movingId.value = ''
    moveTo.value = ''
    await nextTick()
    managedCategory.value?.focus()
  }
}

function refreshAfterDragIfNeeded() {
  if (!refreshAfterDrag || !alive || grabbed.value || !props.visible) return
  refreshAfterDrag = false
  if (!saving.value) void load()
}

watch(() => props.refreshKey, () => { if (!saving.value) void load() }, { immediate: true })
onMounted(() => {
  document.addEventListener('click', dismissMenu)
  document.addEventListener('pointerdown', dismissNameEdit, true)
})
onUnmounted(() => {
  alive = false
  document.removeEventListener('click', dismissMenu)
  document.removeEventListener('pointerdown', dismissNameEdit, true)
})
</script>

<template>
  <section class="shopping" aria-labelledby="shopping-title" :aria-busy="loading || saving">
    <div class="home-focus-heading">
      <div class="shopping-heading">
        <h2 id="shopping-title">采购清单</h2>
        <details v-if="active" ref="categoryMenu" class="shopping-category-menu" @keydown.esc.stop="closeMenu(true)">
          <summary ref="categoryButton" :title="active.name">
            <span>{{ active.name }}</span><span class="shopping-chevron" aria-hidden="true">⌄</span>
          </summary>
          <div class="shopping-category-options" aria-label="采购分类">
            <button v-for="category in categories" :key="category.id" type="button"
              :aria-current="category.id === active.id ? 'true' : undefined" :disabled="saving"
              @click="chooseCategory(category)">
              <span>{{ category.name }}</span><small :aria-label="`待采购 ${counts.get(category.id) ?? 0} 项`">{{ counts.get(category.id) ?? 0 }}</small>
            </button>
            <button type="button" class="shopping-manage-option" :disabled="saving" @click="openManager">管理分类</button>
          </div>
        </details>
      </div>
      <button ref="addButton" type="button" class="text-button" :aria-expanded="adding"
        aria-controls="shopping-add" :disabled="!active || !writable || saving" @click="toggleAdd">
        {{ adding ? '收起' : '＋ 添加物品' }}
      </button>
    </div>
    <form v-show="adding" id="shopping-add" class="shopping-add" @submit.prevent="add"
      @keydown.esc.stop="!saving && toggleAdd()">
      <input ref="addInput" v-model="text" type="text" maxlength="120" aria-label="需要采购的物品"
        placeholder="输入物品名称" :disabled="!writable || saving">
      <button class="primary" type="submit" :disabled="!writable || saving || !text.trim()">添加</button>
    </form>
    <div v-if="issue" class="shopping-issue" role="status">
      <span>{{ issue }}</span>
      <button class="text-button" type="button" :disabled="saving" @click="load">刷新</button>
    </div>
    <ul v-if="visible && pending.length" :key="active?.id" ref="todoList" class="home-focus-list shopping-items"
      :aria-label="pending.length > 3 ? '待采购，上下滑动查看更多' : '待采购'"
      :tabindex="pending.length > 3 ? 0 : undefined">
      <li v-for="item in visibleItems" :key="item.id" :data-id="item.id" class="shopping-row"
        aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"
        @contextmenu="event => { if (grabbed) event.preventDefault() }"
        @keydown.alt.up.prevent="nudgeItem(item, -1)" @keydown.alt.down.prevent="nudgeItem(item, 1)">
        <ShoppingItemName :name="item.name" :writable="writable" :saving="saving"
          :editing="editingName === 'home:' + item.id" :save="name => renameItem(item, name)"
          @edit="beginNameEdit('home:' + item.id)" @close="endNameEdit('home:' + item.id)" />
        <button type="button" class="home-list-action" :aria-label="'购买完成并移除：' + item.name"
          :disabled="!writable || saving" @click="completePurchase(item)">已购买</button>
      </li>
    </ul>
    <p v-else-if="visible && !loading && !issue" class="home-focus-empty">暂无待采购物品。</p>
    <dialog ref="manager" class="shopping-manager" aria-labelledby="shopping-manager-title"
      @click.self="closeManager" @cancel.prevent="closeManager">
      <div class="shopping-manager-body">
        <div class="shopping-manager-heading">
          <h3 id="shopping-manager-title">管理分类</h3>
          <button type="button" class="text-button shopping-close" aria-label="关闭分类管理" :disabled="saving" @click="closeManager">×</button>
        </div>
        <div class="shopping-manage-controls">
          <select ref="managedCategory" v-model="managingId" aria-label="当前管理的分类" :disabled="saving" @change="clearManagementForms">
            <option v-for="category in categories" :key="category.id" :value="category.id">{{ category.name }}</option>
          </select>
          <button type="button" class="subtle" :disabled="!writable || saving" @click="editCategory('rename')">改名</button>
          <button type="button" class="subtle" :disabled="!writable || saving" @click="editCategory('new')">＋ 新建</button>
        </div>
        <form v-if="categoryEdit" class="shopping-add" @submit.prevent="saveCategory">
          <input ref="categoryInput" v-model="categoryName" :aria-label="categoryEdit === 'new' ? '新分类名称' : '分类名称'"
            placeholder="输入分类名称" maxlength="24" :disabled="!writable || saving" required>
          <button type="submit" class="primary" :disabled="!writable || saving || !categoryName.trim()">保存</button>
        </form>
        <div v-if="issue" class="shopping-issue">
          <span role="status">{{ issue }}</span>
          <button type="button" class="text-button" :disabled="saving" @click="load">刷新</button>
        </div>
        <button v-if="managed && managed.id !== defaultCategory?.id" type="button"
          class="text-button shopping-delete" :disabled="!writable || saving" @click="deleteCategory">删除分类</button>
        <ul v-if="managedItems.length" class="shopping-manage-items">
          <li v-for="item in managedItems" :key="item.id">
            <div class="shopping-managed-item">
              <ShoppingItemName :name="item.name" :writable="writable" :saving="saving"
                :editing="editingName === 'manage:' + item.id" :save="name => renameItem(item, name)"
                @edit="beginNameEdit('manage:' + item.id)" @close="endNameEdit('manage:' + item.id)" />
              <button v-if="categories.length > 1 && movingId !== item.id" type="button" class="text-button" :aria-label="'移动：' + item.name"
                :disabled="!writable || saving" @click="beginMove(item)">移动</button>
              <button v-else-if="movingId === item.id" type="button" class="text-button" :disabled="saving" @click="movingId = ''">取消</button>
            </div>
            <form v-if="movingId === item.id" class="shopping-move" @submit.prevent="moveItem(item)">
              <select :ref="node => { if (node) moveSelect = node as HTMLSelectElement }" v-model="moveTo"
                aria-label="移至分类" :disabled="!writable || saving" required>
                <option value="" disabled>选择目标分类</option>
                <option v-for="category in categories.filter(category => category.id !== managingId)"
                  :key="category.id" :value="category.id">{{ category.name }}</option>
              </select>
              <button type="submit" class="primary" :disabled="!writable || saving || !moveTo">确认移动</button>
            </form>
          </li>
        </ul>
        <p v-else class="home-focus-empty">这个分类还没有物品。</p>
      </div>
    </dialog>
  </section>
</template>

<style scoped>
.shopping { margin-top: 16px; min-width: 0; }
.shopping-heading { display: flex; align-items: center; gap: 10px; min-width: 0; }
.shopping-heading h2, .home-focus-heading > button { flex: none; }
.shopping-category-menu { position: relative; min-width: 0; }
.shopping-category-menu > summary {
  display: flex; align-items: center; gap: 6px; min-height: 44px; padding-inline: 8px;
  border-radius: 8px; color: var(--sl-brand); font-size: 13px; cursor: pointer; list-style: none;
}
.shopping-category-menu > summary::-webkit-details-marker { display: none; }
.shopping-category-menu > summary > span:first-child { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.shopping-chevron { flex: none; }
.shopping-category-options {
  position: absolute; z-index: 5; top: calc(100% + 2px); inset-inline-start: 0;
  width: 10.75rem; max-height: min(60dvh, 22rem); overflow: auto; padding: 5px;
  background: var(--sl-paper); border: 1px solid var(--sl-line); border-radius: 12px;
  box-shadow: 0 6px 24px #173b301f;
}
.shopping .shopping-category-options button {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; width: 100%; min-height: 44px;
  padding: 7px 9px; border: 0; border-radius: 7px; background: transparent; color: var(--sl-ink);
  text-align: start; font-size: 13px;
}
.shopping .shopping-category-options button:hover,
.shopping .shopping-category-options button[aria-current] { background: var(--sl-brand-soft); }
.shopping .shopping-category-options button[aria-current] { color: var(--sl-brand); }
.shopping-category-options button span { overflow-wrap: anywhere; }
.shopping-category-options small { color: var(--sl-muted); }
.shopping .shopping-category-options .shopping-manage-option { border-top: 1px solid var(--sl-line); color: var(--sl-brand); }
.shopping-add { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; margin-bottom: 10px; }
.shopping-add input, .shopping-add button { height: 48px; margin: 0; padding-block: 0; }
.shopping-add button { padding-inline: 14px; }
.shopping-issue { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 13px; color: var(--sl-muted); }
.shopping .shopping-items {
  --home-focus-row-height: 54px;
  max-height: calc(3 * var(--home-focus-row-height) + 4px);
}
.shopping-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: calc(var(--home-focus-row-height) + 1px);
  padding: 4px 12px;
}
.shopping-row:first-child { min-height: var(--home-focus-row-height); }
.shopping-row :deep(.shopping-name-button) { -webkit-touch-callout: none; user-select: none; }
.shopping-sort-chosen { background: var(--sl-brand-soft); }
.shopping-sort-placeholder { box-shadow: inset 3px 0 0 var(--sl-brand); }
.shopping-sort-placeholder > * { opacity: 0; }
.shopping-row.shopping-sort-float {
  background: var(--sl-paper); border: 1px solid var(--sl-line); border-radius: 12px;
  box-shadow: 0 4px 16px #173b3024; cursor: grabbing; opacity: .98 !important;
}
.shopping-sort-float > * { opacity: 1; }
.shopping-sort-float > .home-list-action { display: none; }
.shopping-row:has(.shopping-name-edit) > button,
.shopping-managed-item:has(.shopping-name-edit) > button { display: none; }
.shopping-manager {
  width: min(calc(100% - 32px), 440px); max-height: calc(100dvh - 32px); margin: auto; padding: 0;
  border: 1px solid var(--sl-line); border-radius: 18px; background: var(--sl-paper); color: var(--sl-ink);
}
.shopping-manager::backdrop { background: #173b3055; }
.shopping-manager-body { padding: 16px; }
.shopping-manager-heading, .shopping-managed-item { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.shopping-manager-heading { margin-bottom: 12px; }
.shopping-manager-heading h3 { margin: 0; }
.shopping-close { min-width: 44px; border-radius: 9px; font-size: 21px; }
.shopping-manage-controls, .shopping-move { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; gap: 8px; margin-bottom: 12px; }
.shopping-manager select, .shopping-manager button { min-height: 44px; }
.shopping-manager select {
  min-width: 0; width: 100%; margin: 0; padding: 6px 8px; border: 1px solid var(--sl-line);
  border-radius: 9px; color: var(--sl-ink); background-color: var(--sl-paper);
}
.shopping-manager .primary, .shopping-manager .subtle { padding: 6px 10px; white-space: nowrap; }
.shopping-delete { color: var(--sl-danger, #a12d2d); margin-inline-start: auto; display: block; }
.shopping-manage-items { list-style: none; margin: 0; padding: 0; }
.shopping-manage-items li { border-top: 1px solid var(--sl-line); padding: 4px 0; }
.shopping-managed-item > .text-button { flex: none; min-width: 44px; }
.shopping-move { grid-template-columns: minmax(0, 1fr) auto; margin: 4px 0; }
</style>
