import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AssistantSchema, AuditItem } from '../types/assistant'
import type { CounselorAdjudication, CounselorEffectiveResult, CounselorLoadedStudent } from '../types/counselor-audit'
import CounselorRecordAdjudication from './CounselorRecordAdjudication.vue'

const schema: AssistantSchema = {
  schema_version: 1, template_version: 'test', rule_version: 'test', project_filename: '', proof_directory: '', supported_browsers: [],
  categories: [
    { key: 'b1', label: '实践创新参与', short_label: 'B1', start_row: 1, capacity: 10, score_cap: 40, fields: [{ key: 'contest_type', label: '竞赛类型', type: 'select', column: 1, options: [{ value: '学科竞赛（5分/次）', score: 5 }, { value: '科创活动（10分/次）', score: 10 }] }] },
    { key: 'b2', label: '创新成果（赛事）', short_label: 'B2赛事', start_row: 1, capacity: 10, score_cap: 100, fields: [
      { key: 'level', label: '级别', type: 'select', column: 1, options: [{ value: '国家级', score: 70 }, { value: '省部级', score: 40 }] },
      { key: 'rank', label: '名次', type: 'select', column: 2, options: [{ value: '一等奖', coefficient: 1 }] },
      { key: 'participation', label: '团队参与', type: 'select', column: 3, options: [{ value: '第一作者', coefficient: 1 }] },
    ] },
    { key: 'academic', label: '学术成果', short_label: 'B2学术', start_row: 1, capacity: 10, score_cap: 100, fields: [] },
    { key: 'c1', label: '社会工作', short_label: 'C1', start_row: 1, capacity: 10, score_cap: 40, fields: [{ key: 'score', label: '认定分数', type: 'number', column: 1 }] },
    { key: 'c2', label: '社会实践', short_label: 'C2', start_row: 1, capacity: 10, score_cap: 20, fields: [] },
    { key: 'c3', label: '文体活动', short_label: 'C3', start_row: 1, capacity: 10, score_cap: 30, fields: [] },
    { key: 'c4', label: '志愿服务', short_label: 'C4', start_row: 1, capacity: 10, score_cap: 10, fields: [] },
  ],
}
const item: AuditItem = {
  record_id: 'c1-1', source_confidence: 'standard', category: 'C1', category_key: 'c1', category_label: '社会工作', index: 1,
  proof_prefix: 'C1-1', proof_status: '有证明', proof_files: ['证明材料/C1-1.pdf', '证明材料/C1-1-2.png'],
  fields: [{ key: 'score', label: '认定分数', value: '8' }],
}
const student = {
  state: { schema_version: 1, student_key: 'term::1', class_key: 'class', current_revision_id: 'revision', revision_ids: ['revision'], adjudication_ids: [], status: 'pending', updated_at: '' },
  revision: { schema_version: 1, revision_id: 'revision', class_key: 'class', student_key: 'term::1', tree_fingerprint: 'tree', created_at: '', result: { index: 0, status: 'ok', issues: [], items: [item] }, file_manifest: [] },
  adjudications: [],
} satisfies CounselorLoadedStudent
const effective = {
  result: student.revision.result, item_scores: { 'c1-1': 8 }, original_item_scores: { 'c1-1': 8 }, excluded_record_ids: [], amended_record_ids: [], awaiting_appeal_record_ids: [], b_total: 0, c_total: 8,
} satisfies CounselorEffectiveResult

const b2Item: AuditItem = {
  record_id: 'b2-1', source_confidence: 'standard', category: 'B2', category_key: 'b2', category_label: '创新成果（赛事）', index: 1,
  proof_prefix: 'B2-1', proof_status: '有证明', proof_files: [],
  fields: [{ key: 'level', label: '级别', value: '国家级' }, { key: 'rank', label: '名次', value: '一等奖' }, { key: 'participation', label: '团队参与', value: '第一作者' }],
}

function decision(overrides: Partial<CounselorAdjudication>): CounselorAdjudication {
  return {
    schema_version: 1, adjudication_id: 'decision', command_id: 'command', student_key: 'term::1', source_revision_id: 'revision',
    source_record_id: 'b2-1', source_record_hash: 'hash', action: 'accept', field_patches: [], reason: '', status: 'final',
    created_at: '2026-08-24T00:00:00Z', updated_at: '2026-08-24T00:00:00Z', actor_id: 'local-counselor', actor_role: 'counselor', visibility: 'student',
    ...overrides,
  }
}

function b2Student(adjudications: CounselorAdjudication[] = []): CounselorLoadedStudent {
  return {
    ...student,
    revision: { ...student.revision, result: { ...student.revision.result, items: [b2Item] } },
    adjudications,
  }
}

describe('CounselorRecordAdjudication', () => {
  beforeEach(() => {
    vi.stubGlobal('URL', { createObjectURL: vi.fn(() => 'blob:proof'), revokeObjectURL: vi.fn() })
  })

  it('opens the first image proof ahead of other formats', async () => {
    const resolveProof = vi.fn(async (_student, path: string) => new File(['proof'], path))
    mount(CounselorRecordAdjudication, { props: { student, item, schema, effective, resolveProof } })
    await vi.waitFor(() => expect(resolveProof).toHaveBeenCalledWith(student, '证明材料/C1-1-2.png'))
  })

  it('allows an empty reason and defaults to allowing an appeal', async () => {
    const wrapper = mount(CounselorRecordAdjudication, { props: { student, item: { ...item, proof_files: [] }, schema, effective, resolveProof: vi.fn() } })
    expect(wrapper.text()).toContain('退回学生修改')
    expect(wrapper.get('.counselor-submit-action').text()).toBe('提交')
    await wrapper.get('input[value="exclude"]').setValue(true)
    expect(wrapper.get<HTMLInputElement>('input[value="allowed"]').element.checked).toBe(true)
    expect(wrapper.text()).toContain('审核原因（选填）')
    await wrapper.get('.counselor-decision-dock > button').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toMatchObject({ action: 'exclude', reason: '', appeal_policy: 'allowed' })
  })

  it('does not preselect an action for a pending record and hides score comparisons for acceptance', async () => {
    const wrapper = mount(CounselorRecordAdjudication, { props: { student, item: { ...item, proof_files: [] }, schema, effective, resolveProof: vi.fn() } })
    expect(wrapper.findAll<HTMLInputElement>('.counselor-action-choice input').every((input) => !input.element.checked)).toBe(true)
    expect(wrapper.find('.counselor-score-change').exists()).toBe(false)
    await wrapper.get('input[value="accept"]').setValue(true)
    expect(wrapper.text()).toContain('已按学生提交的原字段和原分数认定。')
    expect(wrapper.find('.counselor-score-change').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('8 → 8')
  })

  it('restores an amended decision and shows its effective score instead of a new acceptance preview', async () => {
    const amendment = decision({
      action: 'amend', appeal_policy: 'allowed', status: 'awaiting_appeal',
      field_patches: [{ field_key: 'level', label: '级别', before: '国家级', after: '省部级' }],
    })
    const loaded = b2Student([amendment])
    const amendedEffective: CounselorEffectiveResult = {
      result: loaded.revision.result, item_scores: { 'b2-1': 40 }, original_item_scores: { 'b2-1': 70 },
      excluded_record_ids: [], amended_record_ids: ['b2-1'], awaiting_appeal_record_ids: ['b2-1'], b_total: 40, c_total: 0,
    }
    const wrapper = mount(CounselorRecordAdjudication, { props: { student: loaded, item: b2Item, schema, effective: amendedEffective, resolveProof: vi.fn() } })
    await vi.waitFor(() => expect(wrapper.get<HTMLInputElement>('input[value="amend"]').element.checked).toBe(true))
    expect(wrapper.get<HTMLSelectElement>('.counselor-field select').element.value).toBe('b2')
    expect(wrapper.text()).toContain('70 → 40')
    expect(wrapper.text()).toContain('-30')
    expect(wrapper.text()).toContain('40 / 0')
  })

  it('restores an exclusion as zero and does not leave the former score in the total preview', async () => {
    const exclusion = decision({ action: 'exclude', appeal_policy: 'allowed', status: 'awaiting_appeal' })
    const loaded = b2Student([exclusion])
    const excludedEffective: CounselorEffectiveResult = {
      result: { ...loaded.revision.result, items: [] }, item_scores: { 'b2-1': 0 }, original_item_scores: { 'b2-1': 70 },
      excluded_record_ids: ['b2-1'], amended_record_ids: [], awaiting_appeal_record_ids: ['b2-1'], b_total: 0, c_total: 0,
    }
    const wrapper = mount(CounselorRecordAdjudication, { props: { student: loaded, item: b2Item, schema, effective: excludedEffective, resolveProof: vi.fn() } })
    await vi.waitFor(() => expect(wrapper.get<HTMLInputElement>('input[value="exclude"]').element.checked).toBe(true))
    expect(wrapper.text()).toContain('70 → 0')
    expect(wrapper.text()).toContain('-70')
    expect(wrapper.text()).toContain('0 / 0')
  })

  it('warns when the submitted B1 type conflicts with the event catalog recommendation', () => {
    const riskItem: AuditItem = {
      ...b2Item, record_id: 'b1-1', category: 'B1', category_key: 'b1', category_label: '实践创新参与',
      fields: [{ key: 'contest_type', label: '竞赛类型', value: '科创活动（10分/次）' }],
      event_reference: {
        status: 'matched', catalog_event_name: '全国大学生数学竞赛', written_name: '全国大学生数学竞赛', catalog_version: '1',
        allowed_b1_types: ['学科竞赛（5分/次）'], catalog_note: '按赛事名单认定',
      },
    }
    const loaded = { ...student, revision: { ...student.revision, result: { ...student.revision.result, items: [riskItem] } } }
    const riskEffective = { ...effective, result: loaded.revision.result, item_scores: { 'b1-1': 10 }, original_item_scores: { 'b1-1': 10 }, b_total: 10, c_total: 0 }
    const wrapper = mount(CounselorRecordAdjudication, { props: { student: loaded, item: riskItem, schema, effective: riskEffective, resolveProof: vi.fn() } })
    expect(wrapper.get('.counselor-catalog-alert').text()).toContain('表中填写“科创活动（10分/次）”，名单建议“学科竞赛（5分/次）”')
  })
})
