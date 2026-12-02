<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import Icon from './Icon.vue'
import { findLifeRecords } from './lifeSearch'
import type { LifeSearchResult } from './lifeSearch'
import type { MemoRecordView } from './memos/types'
import type { PlanSnapshot } from './plans/types'
import type { Source } from './types'

const props = defineProps<{ source: Source; scopeLabel: string; memos: MemoRecordView[]; plans?: PlanSnapshot }>()
const emit = defineEmits<{ back: []; open: [result: LifeSearchResult] }>()
const labels = { memo: '备忘', wish: '愿望', plan: '计划', task: '任务' }
const query = ref('')
const limit = ref(25)
const input = ref<HTMLInputElement>()
const results = computed(() => findLifeRecords(query.value, props.source, props.memos, props.plans))
onMounted(() => input.value?.focus())
</script>

<template>
  <section class="config-page config-panel life-search-page" aria-labelledby="life-search-title">
    <header class="form-title config-page-head">
      <button type="button" class="config-back" @click="emit('back')"><Icon name="chevron"/>返回</button>
      <p class="config-kicker">{{ scopeLabel }}</p>
      <h2 id="life-search-title" tabindex="-1">搜索</h2>
    </header>
    <input ref="input" v-model="query" type="search" maxlength="100" placeholder="搜索标题或正文" aria-label="搜索标题或正文" @input="limit=25">
    <p v-if="!query.trim()" class="muted search-empty">搜索当前范围的备忘、愿望和计划。</p>
    <p v-else-if="!results.length" class="empty search-empty" role="status">当前范围没有匹配的记录。</p>
    <ul v-else class="search-results">
      <li v-for="item in results.slice(0, limit)" :key="item.kind+':'+item.id">
        <button type="button" @click="emit('open',item)">
          <small>{{ labels[item.kind] }}<template v-if="item.archived"> · 已归档</template></small>
          <strong>{{ item.title }}</strong>
          <span v-if="item.excerpt">{{ item.excerpt }}</span>
        </button>
      </li>
    </ul>
    <button v-if="results.length>limit" type="button" class="text-button" @click="limit+=25">查看更多</button>
  </section>
</template>

<style scoped>
.search-empty {margin-block:20px}
.search-results {list-style:none;padding:0;margin:16px 0}
.search-results li {border-bottom:1px solid var(--sl-line)}
.search-results button {width:100%;display:grid;gap:3px;text-align:left;padding:12px 4px;overflow-wrap:anywhere}
.search-results button:hover {background:var(--sl-brand-soft)}
.search-results small,.search-results span {color:var(--sl-muted);font-size:13px}
</style>
