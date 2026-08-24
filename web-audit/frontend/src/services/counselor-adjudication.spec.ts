import { describe, expect, it } from 'vitest'
import type { AssistantSchema, AuditResult } from '../types/assistant'
import type { CounselorAdjudication } from '../types/counselor-audit'
import { applyCounselorAdjudications, counselorProfileHash, counselorRecordStatus, counselorSourceRecordHash, formatCounselorScoreDelta, roundCounselorScore, validateCounselorAdjudication } from './counselor-adjudication'

const schema: AssistantSchema = {
  schema_version: 1, template_version: 'test', rule_version: 'test', project_filename: '', proof_directory: '', supported_browsers: [],
  categories: [
    { key: 'b1', label: '实践创新参与', short_label: 'B1', start_row: 1, capacity: 10, score_cap: 40, fields: [{ key: 'contest_type', label: '类型', type: 'select', column: 1, options: [{ value: '一类', score: 10 }] }] },
    { key: 'b2', label: '实践创新获奖', short_label: 'B2', start_row: 1, capacity: 10, score_cap: 100, fields: [
      { key: 'level', label: '级别', type: 'select', column: 1, options: [{ value: '国家级', score: 20 }, { value: '学校级', score: 5 }] },
      { key: 'rank', label: '奖项', type: 'select', column: 2, options: [{ value: '一等奖', coefficient: 1 }] },
      { key: 'participation', label: '参与方式', type: 'select', column: 3, options: [{ value: '个人', coefficient: 1 }] },
    ] },
    { key: 'academic', label: '学术成果', short_label: 'B2', start_row: 1, capacity: 10, score_cap: 100, fields: [
      { key: 'achievement_type', label: '成果类型', type: 'select', column: 1, options: [{ value: '论文', score: 10 }] },
      { key: 'author_role', label: '作者', type: 'select', column: 2, options: [{ value: '第一作者', coefficient: 1 }] },
    ] },
    { key: 'c1', label: '学生工作', short_label: 'C1', start_row: 1, capacity: 10, score_cap: 40, fields: [{ key: 'score', label: '分数', type: 'number', column: 1 }] },
    { key: 'c2', label: '文体活动', short_label: 'C2', start_row: 1, capacity: 10, score_cap: 20, fields: [] },
    { key: 'c3', label: '社会实践', short_label: 'C3', start_row: 1, capacity: 10, score_cap: 30, fields: [] },
    { key: 'c4', label: '志愿服务', short_label: 'C4', start_row: 1, capacity: 10, score_cap: 10, fields: [] },
  ],
}

const result: AuditResult = {
  index: 1, status: 'ok', issues: [], student: { name: '测试同学', student_id: '1120240001' },
  items: [
    { record_id: 'b2-1', source_confidence: 'standard', category: 'B2', category_key: 'b2', category_label: '实践创新获奖', index: 1, proof_prefix: 'B2-1', proof_status: '', proof_files: [], fields: [
      { key: 'level', label: '级别', value: '国家级' }, { key: 'rank', label: '奖项', value: '一等奖' }, { key: 'participation', label: '参与方式', value: '个人' },
    ] },
    { record_id: 'c1-1', source_confidence: 'standard', category: 'C1', category_key: 'c1', category_label: '学生工作', index: 1, proof_prefix: 'C1-1', proof_status: '', proof_files: [], fields: [{ key: 'score', label: '分数', value: '8' }] },
  ],
}

function adjudication(overrides: Partial<CounselorAdjudication>): CounselorAdjudication {
  return {
    schema_version: 1, adjudication_id: 'a1', command_id: 'c1', student_key: '2025::1120240001', source_revision_id: 'r1',
    source_record_id: 'b2-1', source_record_hash: 'hash', action: 'accept', field_patches: [], reason: '', status: 'final',
    created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z', actor_id: 'local-counselor', actor_role: 'counselor', visibility: 'student',
    ...overrides,
  }
}

describe('counselor adjudication', () => {
  it('rounds score changes without exposing floating-point tails', () => {
    expect(roundCounselorScore(56 - 59.2)).toBe(-3.2)
    expect(formatCounselorScoreDelta(56 - 59.2)).toBe('-3.2')
    expect(formatCounselorScoreDelta(54 - 54)).toBe('+0')
  })

  it('amends a level and recalculates the effective score without mutating source', () => {
    const effective = applyCounselorAdjudications(result, schema, [adjudication({
      action: 'amend', reason: '按证明认定为学校级', appeal_policy: 'denied',
      field_patches: [{ field_key: 'level', label: '级别', before: '国家级', after: '学校级' }],
    })])
    expect(effective.original_item_scores['b2-1']).toBe(20)
    expect(effective.item_scores['b2-1']).toBe(5)
    expect(effective.result.categories?.B2.total).toBe(5)
    expect(effective.amended_record_ids).toEqual(['b2-1'])
    expect(result.items?.[0].fields[0].value).toBe('国家级')
  })

  it('excludes a record from scores but retains its original score for redline export', () => {
    const effective = applyCounselorAdjudications(result, schema, [adjudication({
      action: 'exclude', reason: '材料不对应', appeal_policy: 'allowed', status: 'awaiting_appeal',
    })])
    expect(effective.excluded_record_ids).toEqual(['b2-1'])
    expect(effective.original_item_scores['b2-1']).toBe(20)
    expect(effective.item_scores['b2-1']).toBe(0)
    expect(effective.result.items?.map((item) => item.record_id)).toEqual(['c1-1'])
    expect(counselorRecordStatus('b2-1', [adjudication({ action: 'exclude', reason: '材料不对应', appeal_policy: 'allowed', status: 'awaiting_appeal' })])).toBe('awaiting_appeal')
  })

  it('allows empty reasons but requires an explicit appeal policy for adverse decisions', () => {
    expect(validateCounselorAdjudication(adjudication({ action: 'exclude' }))).toEqual([
      '必须明确是否允许申诉。',
    ])
    expect(validateCounselorAdjudication(adjudication({ action: 'return_for_appeal', reason: '请补材料', appeal_policy: 'denied' })))
      .toContain('退回学生修改必须允许学生申诉。')
  })

  it('applies a final basic-information amendment without requiring an appeal policy', () => {
    const decision = adjudication({
      source_record_id: 'profile', action: 'amend',
      field_patches: [{ field_key: 'major', label: '专业', before: '', after: '软件工程' }],
    })
    expect(validateCounselorAdjudication(decision)).toEqual([])
    const effective = applyCounselorAdjudications(result, schema, [decision])
    expect(effective.result.student?.major).toBe('软件工程')
    expect(counselorRecordStatus('profile', [decision])).toBe('amended')
    expect(effective.awaiting_appeal_record_ids).not.toContain('profile')
  })

  it('includes proof content fingerprints when binding a decision to a source record', async () => {
    const item = { ...result.items![0], proof_files: ['证明材料/B2-1.pdf'] }
    const first = await counselorSourceRecordHash(item, { ...result, file_fingerprints: { '证明材料/B2-1.pdf': 'a'.repeat(64) } })
    const changed = await counselorSourceRecordHash(item, { ...result, file_fingerprints: { '证明材料/B2-1.pdf': 'b'.repeat(64) } })
    expect(first).not.toBe(changed)
  })

  it('binds the basic-information decision to the student profile', async () => {
    const first = await counselorProfileHash(result)
    const changed = await counselorProfileHash({ ...result, student: { ...result.student, class_name: '睿信2425' } })
    expect(first).not.toBe(changed)
  })
})
