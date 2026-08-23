import { describe, expect, it } from 'vitest'
import type { AuditItem, AuditResult } from '../types/assistant'
import type { RecordAuditDecision } from '../types/audit-workspace'
import {
  ambiguousAuditMatches, decisionKeyForRecord, diffAuditResults, inheritAuditDecisions, reviewGroups, reviewTargets, studentAuditStatus,
  studentOverviewStatus,
} from './audit-diff'

function item(id: string, name = '全国大学生数学竞赛', date = '2025-05'): AuditItem {
  return {
    record_id: id, source_confidence: 'standard', category: 'B1', category_key: 'b1', category_label: 'B1实践创新参与',
    index: 1, proof_prefix: 'B1-1', proof_status: '有电子证明',
    fields: [{ key: 'name', label: '赛事名称', value: name }, { key: 'date', label: '赛事年月', value: date }],
    proof_files: ['证明材料/B1-1.pdf'],
  }
}

function result(value: AuditItem, source: AuditResult['source_kind'] = 'assistant_standard'): AuditResult {
  return {
    index: 1, status: 'ok', issues: [], student: { name: '测试同学', student_id: '1120240001', class_name: '1班' },
    items: [value], proof_files: value.proof_files, source_kind: source,
    file_fingerprints: { '证明材料/B1-1.pdf': 'a'.repeat(64) },
  }
}

describe('audit revision diff and decision inheritance', () => {
  it('keeps an approved standard record when its stable id and contents are unchanged', () => {
    const previous = result(item('record-1'))
    const current = result(item('record-1'))
    const changes = diffAuditResults(previous, current)
    expect(changes).toEqual([])
    const decisions = inheritAuditDecisions({
      [decisionKeyForRecord('record-1')]: { status: 'approved', note: '', revision_id: 'old' },
    }, changes, 'new')
    expect(decisions[decisionKeyForRecord('record-1')]).toMatchObject({ status: 'approved', revision_state: 'unchanged' })
  })

  it('resets an approved record when a field changes', () => {
    const changes = diffAuditResults(result(item('record-1')), result(item('record-1', '全国大学生数学竞赛A组')))
    expect(changes).toMatchObject([{ kind: 'record_modified', changed_fields: ['name'] }])
    const decisions = inheritAuditDecisions({
      [decisionKeyForRecord('record-1')]: { status: 'approved', note: '', revision_id: 'old' },
    }, changes, 'new')
    expect(decisions[decisionKeyForRecord('record-1')]).toMatchObject({ status: 'pending', revision_state: 'changed' })
  })

  it('distinguishes a corrected rejection target from unrelated edits', () => {
    const previousDecision: RecordAuditDecision = {
      status: 'rejected', reason_code: 'field', target: 'field:name', note: '名称错误', revision_id: 'old',
    }
    const nameChanges = diffAuditResults(result(item('record-1')), result(item('record-1', '规范名称')))
    const addressed = inheritAuditDecisions({ [decisionKeyForRecord('record-1')]: previousDecision }, nameChanges, 'new')
    expect(addressed[decisionKeyForRecord('record-1')]).toMatchObject({ status: 'pending', revision_state: 'addressed' })

    const dateChanges = diffAuditResults(result(item('record-1')), result(item('record-1', undefined, '2025-06')))
    const unaddressed = inheritAuditDecisions({ [decisionKeyForRecord('record-1')]: previousDecision }, dateChanges, 'new')
    expect(unaddressed[decisionKeyForRecord('record-1')]).toMatchObject({ status: 'rejected', revision_state: 'unaddressed' })
  })

  it('matches ordinary records conservatively despite spaces and row ids changing', () => {
    const previousItem = { ...item('ordinary:b1:6', '全国 大学生数学竞赛'), source_confidence: 'position' as const }
    const currentItem = { ...item('ordinary:b1:7', '全国大学生数学竞赛'), source_confidence: 'position' as const }
    const changes = diffAuditResults(result(previousItem, 'ordinary'), result(currentItem, 'ordinary'))
    expect(changes).toMatchObject([{ kind: 'record_matched', record_id: 'ordinary:b1:7', previous_record_id: 'ordinary:b1:6' }])
    const inherited = inheritAuditDecisions({
      [decisionKeyForRecord('ordinary:b1:6')]: { status: 'approved', note: '', revision_id: 'old' },
    }, changes, 'new')
    expect(inherited[decisionKeyForRecord('ordinary:b1:7')]).toMatchObject({ status: 'approved', revision_state: 'unchanged' })
  })

  it('requires a manual choice when one ordinary record has multiple equally plausible predecessors', () => {
    const previous = {
      ...result(item('ordinary:b1:6', '大学生创新竞赛'), 'ordinary'),
      items: [item('ordinary:b1:6', '大学生创新竞赛'), item('ordinary:b1:7', '大学生创新竞赛')],
    }
    const current = result(item('ordinary:b1:8', '大学生创新竞赛'), 'ordinary')
    expect(ambiguousAuditMatches(previous, current)).toEqual([{
      current_record_id: 'ordinary:b1:8', candidate_record_ids: ['ordinary:b1:6', 'ordinary:b1:7'],
    }])
    expect(diffAuditResults(previous, current, { 'ordinary:b1:8': 'ordinary:b1:7' }))
      .not.toContainEqual(expect.objectContaining({ kind: 'record_added' }))
  })

  it('creates a review tombstone when a previously reviewed record is deleted', () => {
    const current = { ...result(item('unused')), items: [], proof_files: [] }
    const changes = diffAuditResults(result(item('record-1')), current)
    expect(changes).toMatchObject([{ kind: 'record_removed', record_id: 'record-1' }])
    const decisions = inheritAuditDecisions({}, changes, 'new')
    expect(decisions['removed:record-1']).toMatchObject({ status: 'pending', revision_state: 'removed' })
    expect(reviewTargets(current, changes).at(-1)).toMatchObject({ id: 'removed:record-1', kind: 'removed' })
  })

  it('only marks a student approved when every current target is approved', () => {
    const current = result(item('record-1'))
    const targets = reviewTargets(current, [])
    const decisions: Record<string, RecordAuditDecision> = Object.fromEntries(targets.map((target) => [target.id, { status: 'approved', note: '', revision_id: 'r1' }]))
    expect(studentAuditStatus(current, decisions, targets, false)).toBe('approved')
    decisions[decisionKeyForRecord('record-1')].status = 'pending'
    expect(studentAuditStatus(current, decisions, targets, false)).toBe('in_progress')
  })

  it('does not approve a student while workbook protection has a blocking issue', () => {
    const current = { ...result(item('record-1')), status: 'needs_review' as const, issues: ['表1工作表保护已被移除，请重点核对公式和计算分。'] }
    const targets = reviewTargets(current, [])
    const decisions: Record<string, RecordAuditDecision> = Object.fromEntries(targets.map((target) => [target.id, { status: 'approved', note: '', revision_id: 'r1' }]))
    expect(studentAuditStatus(current, decisions, targets, false)).toBe('in_progress')
  })

  it('groups detailed student states into the four overview filters', () => {
    expect(studentOverviewStatus('pending')).toBe('pending')
    expect(studentOverviewStatus('in_progress')).toBe('pending')
    expect(studentOverviewStatus('resubmitted')).toBe('pending')
    expect(studentOverviewStatus('invalid')).toBe('pending')
    expect(studentOverviewStatus('returned')).toBe('returned')
    expect(studentOverviewStatus('approved')).toBe('approved')
  })

  it('places reciprocal B1 and B2 links into one review group at the B1 position', () => {
    const b1 = item('b1-record')
    b1.event_reference = {
      status: 'matched', catalog_event_name: '全国大学生数学竞赛', written_name: '数学竞赛', catalog_version: '1',
      record_number: 'B1-1', link_group_id: 'group-1', linked_b1_record: 'B1-1', linked_b2_records: 'B2-1',
    }
    const b2: AuditItem = {
      ...item('b2-record'), category: 'B2', category_key: 'b2', category_label: 'B2创新成果', proof_prefix: 'B2-1',
      event_reference: {
        status: 'matched', catalog_event_name: '全国大学生数学竞赛', written_name: '数学竞赛', catalog_version: '1',
        record_number: 'B2-1', link_group_id: 'group-1', linked_b1_record: 'B1-1', linked_b2_records: 'B2-1',
      },
    }
    const current = { ...result(b1), items: [b1, b2] }
    const groups = reviewGroups(reviewTargets(current, []))

    expect(groups).toHaveLength(2)
    expect(groups[1]).toMatchObject({ linked: true, label: 'B1-1 + B2-1', title: '全国大学生数学竞赛' })
    expect(groups[1].targets.map((target) => target.id)).toEqual(['record:b1-record', 'record:b2-record'])
  })
})
