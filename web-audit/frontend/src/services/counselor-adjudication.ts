import type { AssistantCategory, AssistantSchema, AuditItem, AuditResult, CategoryKey, ProjectEntry } from '../types/assistant'
import type { CounselorAdjudication, CounselorEffectiveResult } from '../types/counselor-audit'
import { entryScore } from './project-scoring'

export const COUNSELOR_PROFILE_RECORD_ID = 'profile'

const categoryLabels: Record<CategoryKey, string> = {
  b1: 'B1', b2: 'B2', academic: 'B2', c1: 'C1', c2: 'C2', c3: 'C3', c4: 'C4',
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

export function roundCounselorScore(value: number): number {
  const rounded = Math.round(value * 100) / 100
  return Object.is(rounded, -0) ? 0 : rounded
}

export function formatCounselorScoreDelta(value: number): string {
  const rounded = roundCounselorScore(value)
  return `${rounded >= 0 ? '+' : ''}${rounded}`
}

function category(schema: AssistantSchema, key: CategoryKey): AssistantCategory {
  const found = schema.categories.find((item) => item.key === key)
  if (!found) throw new Error(`当前规则不支持 ${key.toUpperCase()} 类别。`)
  return found
}

function entryFromItem(item: AuditItem): ProjectEntry {
  return {
    id: item.record_id,
    values: Object.fromEntries(item.fields.map((field) => [field.key, field.value])),
    proofs: [],
    catalog_event_id: item.event_reference?.catalog_event_id || '',
    catalog_event_name: item.event_reference?.catalog_event_name || '',
    event_match_status: item.event_reference?.status || '',
    unlisted_event_acknowledged: item.event_reference?.status !== 'matched',
  }
}

export function auditItemScore(schema: AssistantSchema, item: AuditItem): number {
  return entryScore(category(schema, item.category_key), entryFromItem(item))
}

function latestAdjudications(adjudications: CounselorAdjudication[]): Map<string, CounselorAdjudication> {
  const result = new Map<string, CounselorAdjudication>()
  for (const adjudication of adjudications) {
    if (adjudication.status === 'superseded' || adjudication.status === 'conflicted') continue
    const previous = result.get(adjudication.source_record_id)
    if (!previous || previous.updated_at.localeCompare(adjudication.updated_at) <= 0) {
      result.set(adjudication.source_record_id, adjudication)
    }
  }
  return result
}

function amendedItem(schema: AssistantSchema, source: AuditItem, adjudication: CounselorAdjudication): AuditItem {
  const item = clone(source)
  if (adjudication.target_category_key) {
    const target = category(schema, adjudication.target_category_key)
    item.category_key = target.key
    item.category = categoryLabels[target.key]
    item.category_label = target.label
  }
  const patches = new Map(adjudication.field_patches.map((patch) => [patch.field_key, patch]))
  const targetCategory = category(schema, item.category_key)
  item.fields = targetCategory.fields.map((field) => {
    const existing = source.fields.find((candidate) => candidate.key === field.key)
    const patch = patches.get(field.key)
    return { key: field.key, label: field.label, value: patch?.after ?? existing?.value ?? '' }
  })
  return item
}

function amendedProfile(source: AuditResult, adjudication: CounselorAdjudication): AuditResult['student'] {
  const profile = clone(source.student || {})
  for (const patch of adjudication.field_patches) {
    if (['term', 'name', 'student_id', 'grade', 'class_name', 'major', 'advisor'].includes(patch.field_key)) {
      profile[patch.field_key as keyof typeof profile] = patch.after
    }
  }
  return profile
}

export function validateCounselorAdjudication(adjudication: CounselorAdjudication): string[] {
  const issues: string[] = []
  const isProfile = adjudication.source_record_id === COUNSELOR_PROFILE_RECORD_ID
  if (!adjudication.adjudication_id.trim()) issues.push('裁决标识不能为空。')
  if (!adjudication.command_id.trim()) issues.push('操作标识不能为空。')
  if (!adjudication.source_record_id.trim()) issues.push('必须关联一条原记录。')
  if (isProfile && !['accept', 'amend'].includes(adjudication.action)) issues.push('基本信息仅支持通过原信息或由辅导员直接修正。')
  if (!isProfile && adjudication.action !== 'accept' && !adjudication.appeal_policy) issues.push('必须明确是否允许申诉。')
  if (adjudication.action === 'return_for_appeal' && adjudication.appeal_policy !== 'allowed') issues.push('退回学生修改必须允许学生申诉。')
  if (adjudication.action === 'amend' && !adjudication.field_patches.length && !adjudication.target_category_key) {
    issues.push('修改后认定至少要改变一个字段或类别。')
  }
  if (adjudication.action !== 'amend' && (adjudication.field_patches.length || adjudication.target_category_key)) {
    issues.push('只有修改后认定可以保存字段或类别修改。')
  }
  return issues
}

export function applyCounselorAdjudications(
  source: AuditResult,
  schema: AssistantSchema,
  adjudications: CounselorAdjudication[],
): CounselorEffectiveResult {
  const current = latestAdjudications(adjudications)
  const originalItemScores: Record<string, number> = {}
  const itemScores: Record<string, number> = {}
  const excluded: string[] = []
  const amended: string[] = []
  const awaitingAppeal: string[] = []
  const effectiveItems: AuditItem[] = []

  const profileAdjudication = current.get(COUNSELOR_PROFILE_RECORD_ID)
  if (profileAdjudication?.status === 'awaiting_appeal' || profileAdjudication?.action === 'return_for_appeal') {
    awaitingAppeal.push(COUNSELOR_PROFILE_RECORD_ID)
  }

  for (const sourceItem of source.items || []) {
    originalItemScores[sourceItem.record_id] = auditItemScore(schema, sourceItem)
    const adjudication = current.get(sourceItem.record_id)
    if (adjudication?.action === 'exclude') {
      excluded.push(sourceItem.record_id)
      itemScores[sourceItem.record_id] = 0
      continue
    }
    const item = adjudication?.action === 'amend' ? amendedItem(schema, sourceItem, adjudication) : clone(sourceItem)
    if (adjudication?.action === 'amend') amended.push(sourceItem.record_id)
    if (adjudication?.status === 'awaiting_appeal' || adjudication?.action === 'return_for_appeal') awaitingAppeal.push(sourceItem.record_id)
    itemScores[sourceItem.record_id] = auditItemScore(schema, item)
    effectiveItems.push(item)
  }

  const totals = new Map<string, number>([['B1', 0], ['B2', 0], ['C1', 0], ['C2', 0], ['C3', 0], ['C4', 0]])
  for (const item of effectiveItems) {
    const key = categoryLabels[item.category_key]
    totals.set(key, roundCounselorScore((totals.get(key) || 0) + itemScores[item.record_id]))
  }
  const cap = (label: string, keys: CategoryKey[]) => Math.min(
    ...keys.map((key) => category(schema, key).score_cap),
    totals.get(label) || 0,
  )
  totals.set('B1', cap('B1', ['b1']))
  totals.set('B2', cap('B2', ['b2', 'academic']))
  totals.set('C1', cap('C1', ['c1']))
  totals.set('C2', cap('C2', ['c2']))
  totals.set('C3', cap('C3', ['c3']))
  totals.set('C4', cap('C4', ['c4']))

  const result = clone(source)
  if (profileAdjudication?.action === 'amend') result.student = amendedProfile(source, profileAdjudication)
  result.items = effectiveItems
  result.categories = Object.fromEntries([...totals.entries()].map(([key, total]) => [
    key, { detail: source.categories?.[key]?.detail || '', total: roundCounselorScore(total) },
  ]))
  return {
    result,
    item_scores: itemScores,
    original_item_scores: originalItemScores,
    excluded_record_ids: excluded,
    amended_record_ids: amended,
    awaiting_appeal_record_ids: awaitingAppeal,
    b_total: roundCounselorScore(Math.min(100, (totals.get('B1') || 0) + (totals.get('B2') || 0))),
    c_total: roundCounselorScore(Math.min(100, ['C1', 'C2', 'C3', 'C4'].reduce((sum, key) => sum + (totals.get(key) || 0), 0))),
  }
}

export function counselorRecordStatus(
  recordId: string,
  adjudications: CounselorAdjudication[],
): 'pending' | 'accepted' | 'amended' | 'excluded' | 'awaiting_appeal' {
  const adjudication = latestAdjudications(adjudications).get(recordId)
  if (!adjudication) return 'pending'
  if (adjudication.status === 'awaiting_appeal' || adjudication.action === 'return_for_appeal') return 'awaiting_appeal'
  if (adjudication.action === 'accept') return 'accepted'
  if (adjudication.action === 'amend') return 'amended'
  return 'excluded'
}

export async function counselorSourceRecordHash(item: AuditItem, result: AuditResult): Promise<string> {
  const proofs = (item.proof_files || []).map((path) => [path, result.file_fingerprints?.[path] || '']).sort(([left], [right]) => left.localeCompare(right))
  const bytes = new TextEncoder().encode(JSON.stringify({ item, proofs }))
  const digest = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

export async function counselorProfileHash(result: AuditResult): Promise<string> {
  const bytes = new TextEncoder().encode(JSON.stringify(result.student || {}))
  const digest = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
}
