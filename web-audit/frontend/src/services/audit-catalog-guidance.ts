import type { AuditItem } from '../types/assistant'

export type CatalogFieldAdviceKind = 'mismatch' | 'matching' | 'proof' | 'unspecified' | 'unavailable'

export interface CatalogFieldAdvice {
  kind: CatalogFieldAdviceKind
  note: string
  suggestion: string
}

function canonicalLevel(value: string): string {
  return value.trim() === '校级' ? '学校级' : value.trim()
}

export function catalogFieldAdvice(item: AuditItem | null | undefined, fieldKey: string): CatalogFieldAdvice | null {
  const reference = item?.event_reference
  if (!item || !reference) return null

  if (fieldKey === 'contest_type' && item.category_key === 'b1') {
    if (reference.status !== 'matched') {
      return { kind: 'unavailable', note: '', suggestion: '当前记录未关联名单赛事，无法自动校验竞赛类型。' }
    }
    const expected = reference.allowed_b1_types || []
    if (!expected.length) return null
    const current = item.fields.find((field) => field.key === 'contest_type')?.value || '未填写'
    const matching = expected.includes(current)
    return {
      kind: matching ? 'matching' : 'mismatch',
      note: reference.catalog_note || '',
      suggestion: matching
        ? `当前填写“${current}”，与名单建议一致。`
        : `表中填写“${current}”，名单建议“${expected.join(' 或 ')}”，请重点核对。`,
    }
  }

  if (fieldKey !== 'level' || item.category_key !== 'b2') return null
  if (reference.status !== 'matched') {
    return { kind: 'unavailable', note: '', suggestion: '当前记录未关联名单赛事，无法自动校验级别。' }
  }
  const current = item.fields.find((field) => field.key === 'level')?.value || '未填写'
  if (reference.level_policy === 'explicit' && reference.expected_b2_level) {
    const matching = canonicalLevel(current) === canonicalLevel(reference.expected_b2_level)
    return {
      kind: matching ? 'matching' : 'mismatch',
      note: reference.catalog_note || '',
      suggestion: matching
        ? `当前填写“${current}”，与名单建议一致。`
        : `表中填写“${current}”，名单建议“${reference.expected_b2_level}”，请重点核对。`,
    }
  }
  if (reference.level_policy === 'proof_required') {
    return {
      kind: 'proof', note: reference.catalog_note || '',
      suggestion: '请以右侧奖状或证明材料中的实际级别为准。',
    }
  }
  if (reference.level_policy === 'unknown') {
    return {
      kind: 'unspecified', note: reference.catalog_note || '',
      suggestion: '名单未规定固定级别，请人工核对右侧证明材料。',
    }
  }
  return null
}
