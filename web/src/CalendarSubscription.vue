<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { apiRequest } from './api'
import Icon from './Icon.vue'
import { sourceKey, sourcesFor } from './sources'
import type { AccountContext, Source } from './types'

type Subscription = { active: boolean; include_title: boolean }
type Preview = { count: number; items: { title: string; starts_at: string }[] }

const props = defineProps<{ context: AccountContext; initialSource: Source }>()
const emit = defineEmits<{ close: [] }>()
const endpoint = '/calendar-subscription'
const sources = computed(() => sourcesFor(props.context, props.initialSource.user_id))
const initialKey = computed(() => sourceKey(props.initialSource))
const selected = ref(initialKey.value)
const origin = computed(() => sources.value.find(source => sourceKey(source) === selected.value))
const currentKey = computed(() => origin.value && sourceKey(origin.value))
const status = ref<Subscription>()
const titles = ref(false)
const preview = ref<Preview>()
const link = ref('')
const linkInput = ref<HTMLInputElement>()
const busy = ref(false)
const error = ref('')
const message = ref('')
const stopping = ref(false)
const https = window.location.protocol === 'https:'
const formatter = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', dateStyle: 'medium', timeStyle: 'short',
})

let pending: AbortController | undefined
function cancel() {
  pending?.abort()
  pending = undefined
}

async function perform<T>(path: string, method: 'GET' | 'POST' | 'PUT' | 'DELETE', failure: string,
  accept: (result: T) => void, body?: { include_title: boolean }) {
  const source = origin.value
  if (!source || pending) return
  const request = new AbortController()
  pending = request
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const result = await apiRequest<T>(path, source.user_id, body, method, undefined, source, request.signal)
    if (pending === request) accept(result)
  } catch {
    if (pending === request) error.value = failure
  } finally {
    if (pending === request) {
      pending = undefined
      busy.value = false
    }
  }
}

function load() {
  void perform<Subscription>(endpoint, 'GET', '未能读取订阅状态，请重试。', result => {
    status.value = result
    titles.value = result.include_title
  })
}

function showPreview() {
  preview.value = undefined
  void perform<Preview>(endpoint + '/preview', 'POST', '未能预览订阅，请重试。', result => {
    preview.value = result
  }, { include_title: titles.value })
}

function issue() {
  if (!https || !preview.value || !status.value) return
  link.value = ''
  status.value = undefined
  void perform<Subscription & { url: string }>(endpoint, 'PUT', '生成结果未确认，请重新读取订阅状态。', result => {
    status.value = { active: result.active, include_title: result.include_title }
    link.value = result.url
    preview.value = undefined
    message.value = '链接已生成。'
  }, { include_title: titles.value })
}

function revoke() {
  if (!stopping.value) return
  link.value = ''
  preview.value = undefined
  status.value = undefined
  stopping.value = false
  void perform<void>(endpoint, 'DELETE', '停用结果未确认，请重新读取订阅状态。', () => {
    status.value = { active: false, include_title: false }
    titles.value = false
    message.value = '订阅已停用。'
  })
}

async function copy() {
  const value = link.value
  if (!value) return
  try {
    await navigator.clipboard.writeText(value)
    if (link.value === value) message.value = '已复制订阅链接。'
  } catch {
    if (link.value === value) {
      linkInput.value?.focus()
      linkInput.value?.select()
      message.value = '请手动复制选中的链接。'
    }
  }
}

watch(initialKey, key => { selected.value = key })
watch(sources, options => {
  if (!options.some(source => sourceKey(source) === selected.value)) selected.value = sourceKey(options[0]!)
})
watch(currentKey, () => {
  cancel()
  status.value = undefined
  titles.value = false
  preview.value = undefined
  link.value = ''
  busy.value = false
  stopping.value = false
  error.value = ''
  message.value = ''
  load()
}, { immediate: true })
onBeforeUnmount(cancel)
</script>

<template>
  <section class="config-page config-panel" aria-labelledby="calendar-subscription-title">
    <header class="form-title config-page-head">
      <button type="button" class="config-back" @click="emit('close')"><Icon name="chevron"/>返回</button>
      <p class="config-kicker">通知与设备</p>
      <h2 id="calendar-subscription-title" tabindex="-1">系统日历订阅</h2>
    </header>
    <div class="stack calendar-settings">
      <label>范围
        <span class="calendar-select">
          <select v-model="selected" :disabled="busy">
            <option v-for="source in sources" :key="sourceKey(source)" :value="sourceKey(source)">
              {{ source.scope === 'private' ? '私人' : context.families.find(family => family.id === source.family_id)?.name }}
            </option>
          </select>
          <Icon name="chevron" aria-hidden="true"/>
        </span>
      </label>
      <template v-if="status">
        <p class="form-note">{{ status.active ? `已启用 · ${status.include_title ? '显示事项标题' : '显示同在提醒'}` : '尚未启用' }}</p>
        <label class="calendar-toggle">
          <input v-model="titles" type="checkbox" :disabled="busy || stopping" @change="preview = undefined"/>
          <span>显示事项标题</span>
        </label>
        <p class="form-note">{{ titles ? '系统日历会显示事项标题和时间。' : '系统日历只显示「同在提醒」和时间。' }}</p>
        <p class="form-note">订阅只读，更新时间由日历客户端决定。日历客户端需要能访问同在的 HTTPS 地址。</p>
        <div class="calendar-actions">
          <button class="primary" type="button" :disabled="busy || stopping" @click="showPreview">预览订阅内容</button>
          <button v-if="status.active && !stopping" class="subtle" type="button" :disabled="busy" @click="stopping = true">停用订阅</button>
        </div>
        <div v-if="preview && !stopping" class="stack calendar-result" aria-live="polite">
          <p class="form-note">{{ preview.count ? `未来一年内有 ${preview.count} 次提醒。` : '未来一年内暂无提醒。' }}</p>
          <ul v-if="preview.items.length" class="calendar-preview">
            <li v-for="(item, index) in preview.items" :key="index">
              <time :datetime="item.starts_at">{{ formatter.format(new Date(item.starts_at)) }}</time>
              <span>{{ item.title }}</span>
            </li>
          </ul>
          <p v-if="!https" class="form-note">请通过同在的 HTTPS 地址打开此页面，再生成订阅链接。</p>
          <p v-else class="form-note">{{ status.active ? '更换后，原链接立即失效，请在日历里重新订阅。' : '链接仅在生成时显示，持有者可以查看此范围内用于订阅的提醒。' }}</p>
          <div v-if="https"><button class="primary" type="button" :disabled="busy" @click="issue">{{ status.active ? '更换订阅链接' : '生成订阅链接' }}</button></div>
        </div>
        <div v-if="stopping" class="stack calendar-result">
          <p class="form-note">停用后，链接会立即失效。日历客户端已下载的内容可能仍需手动移除。</p>
          <div class="calendar-actions">
            <button class="primary" type="button" :disabled="busy" @click="revoke">确认停用</button>
            <button class="subtle" type="button" :disabled="busy" @click="stopping = false">取消</button>
          </div>
        </div>
        <div v-if="link && !stopping" class="stack calendar-result">
          <label>订阅链接<input ref="linkInput" :value="link" readonly spellcheck="false" autocomplete="off"/></label>
          <div><button class="primary" type="button" @click="copy">复制订阅链接</button></div>
          <p class="form-note">请在系统日历里选择添加订阅日历，粘贴此链接。请像密码一样保管链接。</p>
        </div>
        <p v-else-if="status.active && !preview && !stopping" class="form-note">链接仅在生成时显示。需要新的链接时，请先预览再更换。</p>
      </template>
      <p v-if="busy" class="form-note" role="status">正在处理…</p>
      <p v-if="message" class="form-note" role="status">{{ message }}</p>
      <div v-if="error" role="alert" class="field-error">
        <p>{{ error }}</p>
        <button v-if="!status" class="subtle" type="button" @click="load">重新读取订阅状态</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.calendar-settings { gap: 12px; }
.calendar-select { position: relative; display: block; margin-top: 8px; }
.calendar-select select { appearance: none; -webkit-appearance: none; height: 48px; margin: 0; padding: 0 36px 0 12px; }
.calendar-select svg { position: absolute; right: 12px; top: 50%; transform: translateY(-50%); width: 16px; pointer-events: none; }
.calendar-toggle { display: flex; align-items: center; gap: 8px; min-height: 44px; width: fit-content; }
.calendar-toggle input { width: 18px; min-height: 18px; margin: 0; }
.calendar-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.calendar-actions button, .calendar-result button { width: auto; }
.calendar-result { border-top: 1px solid var(--sl-line); padding-top: 12px; }
.calendar-preview { display: grid; gap: 6px; padding: 0; margin: 0; list-style: none; }
.calendar-preview li { display: flex; flex-wrap: wrap; column-gap: 8px; overflow-wrap: anywhere; }
.calendar-preview time { color: var(--sl-muted); }
</style>
