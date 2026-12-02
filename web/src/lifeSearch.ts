import { sameSource } from './sources'
import type { Source } from './types'
import type { MemoRecordView } from './memos/types'
import type { PlanSnapshot } from './plans/types'

export interface LifeSearchResult {
  id: string
  kind: 'memo' | 'wish' | 'plan' | 'task'
  title: string
  excerpt: string
  archived: boolean
}

export function findLifeRecords(
  query: string,
  source: Source,
  memos: MemoRecordView[],
  plans: PlanSnapshot | undefined,
): LifeSearchResult[] {
  const terms = query.normalize('NFKC').toLowerCase().trim().split(/\s+/).filter(Boolean)
  if (!terms.length) return []

  const candidates: (Omit<LifeSearchResult, 'excerpt'> & { body: string })[] = []
  const seenMemos = new Set<string>()
  for (const memo of memos) {
    if (memo.occurrence_key || memo.deleted || seenMemos.has(memo.id)) continue
    seenMemos.add(memo.id)
    candidates.push({ id: memo.id, kind: 'memo', title: memo.title, body: memo.body, archived: Boolean(memo.archived) })
  }
  if (plans && sameSource(plans.source, source)) {
    const parents = new Map(plans.records.filter(record => !record.deleted).map(record => [record.id, record]))
    for (const record of parents.values()) {
      const related = plans.stages.filter(stage => !stage.deleted && stage.plan_id === record.id)
      const body = [record.body_markdown, record.open_questions_markdown, ...related.flatMap(stage => [stage.title, stage.body_markdown])].filter(Boolean).join('\n')
      candidates.push({ id: record.id, kind: record.kind, title: record.title, body, archived: record.archived })
    }
    const stages = new Set(plans.stages.filter(stage => !stage.deleted).map(stage => stage.id))
    for (const task of plans.tasks) {
      const parent = parents.get(task.plan_id)
      if (!parent || parent.archived || task.deleted || !stages.has(task.stage_id)) continue
      candidates.push({ id: task.id, kind: 'task', title: task.title, body: task.body_markdown, archived: parent.archived })
    }
  }

  const results = candidates.flatMap(({ body, ...record }) => {
    // Only text is rendered. Strip attachment URLs and common Markdown syntax.
    const plainBody = body.replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
      .replace(/^\s*\[[^\]]+\]:.*$/gm, '').replace(/[#*_~`]/g, '').replace(/\s+/g, ' ').trim()
    const title = record.title.normalize('NFKC').toLowerCase()
    const searchableBody = plainBody.normalize('NFKC').toLowerCase()
    if (!terms.every(term => title.includes(term) || searchableBody.includes(term))) return []
    const positions = terms.map(term => searchableBody.indexOf(term)).filter(index => index >= 0)
    const start = Math.max(0, (positions.length ? Math.min(...positions) : 0) - 22)
    const excerpt = (start ? '…' : '') + plainBody.slice(start, start + 90) + (start + 90 < plainBody.length ? '…' : '')
    return [{ ...record, excerpt, titleMatch: terms.every(term => title.includes(term)) }]
  })
  return results.sort((a, b) => Number(b.titleMatch) - Number(a.titleMatch) || Number(a.archived) - Number(b.archived))
}
