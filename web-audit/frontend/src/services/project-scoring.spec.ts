import { describe, expect, it } from 'vitest'
import type { AssistantSchema, CatalogEvent, FillProject } from '../types/assistant'
import { b1LinkCandidates, categoryScore, eventMatches, exactEvent, linkedB1, rankEventMatches, validateProject } from './project-scoring'
import { desiredProofNames } from './proof-manager'

const schema: AssistantSchema = {
  schema_version: 1, template_version: '2025-v1', rule_version: '1', project_filename: 'p.json', proof_directory: '证明材料', supported_browsers: [],
  profile_fields: {
    term: { label: '统计学期', type: 'select', required: true, options: ['2025-2026(1)'] },
    name: { label: '姓名', type: 'text', required: true },
    student_id: { label: '学号', type: 'text', required: true },
    grade: { label: '年级', type: 'select', required: true, options: ['2024级'] },
    class_name: { label: '行政班级', type: 'select', required: true, options: ['1班'] },
    major: { label: '专业', type: 'select', required: true, options: ['专业'] },
    advisor: { label: '辅导员', type: 'select', options: ['辅导员甲'] },
  },
  categories: [
    { key: 'b1', label: 'B1', short_label: 'B1', start_row: 6, capacity: 12, score_cap: 40, fields: [
      { key: 'name', label: '名称', type: 'text', column: 3, required: true },
      { key: 'date', label: '日期', type: 'month', column: 5, required: true },
      { key: 'contest_type', label: '类型', type: 'select', column: 7, required: true, options: [{ value: '竞赛', score: 5 }] },
    ] },
    { key: 'b2', label: 'B2赛事', short_label: 'B2', start_row: 19, capacity: 11, score_cap: 100, fields: [
      { key: 'name', label: '名称', type: 'text', column: 3, required: true },
      { key: 'date', label: '日期', type: 'month', column: 4, required: true },
      { key: 'level', label: '级别', type: 'select', column: 5, options: [{ value: '国家级', score: 70 }] },
      { key: 'rank', label: '名次', type: 'select', column: 7, options: [{ value: '二等奖', coefficient: .8 }] },
      { key: 'participation', label: '参与', type: 'select', column: 10, options: [{ value: '第二作者', coefficient: .8 }] },
    ] },
  ],
}

function project(): FillProject {
  return {
    schema_version: 1, app_version: '1', project_id: 'p', created_at: '', updated_at: '', template_version: '2025-v1', template_hashes: {}, rule_version: '1', catalog_version: '1',
    student: { term: '2025-2026(1)', name: '测试', student_id: '1120240001', grade: '2024级', class_name: '1班', major: '专业', advisor: '' },
    entries: {
      b1: [{ id: 'b1', catalog_event_id: 'event-1', values: { name: '全国大学生数学竞赛', date: '2025-09', contest_type: '竞赛' }, proofs: [{ name: 'B1-1.pdf', type: 'application/pdf', size: 1, sha256: 'a' }] }],
      b2: [{ id: 'b2', catalog_event_id: 'event-1', values: { name: '全国 大学生数学竞赛', date: '2025-09', level: '国家级', rank: '二等奖', participation: '第二作者' }, proofs: [{ name: 'B2-1.jpg', type: 'image/jpeg', size: 1, sha256: 'b' }, { name: 'B2-1-2.pdf', type: 'application/pdf', size: 1, sha256: 'c' }] }],
      academic: [{ id: 'academic', catalog_event_id: '', values: { name: '论文' }, proofs: [{ name: 'B2-2.pdf', type: 'application/pdf', size: 1, sha256: 'd' }] }],
      c1: [], c2: [], c3: [], c4: [],
    },
  }
}

const events: CatalogEvent[] = [{ event_id: 'event-1', canonical_name: '全国大学生数学竞赛', display_name: '全国大学生数学竞赛', classification: 'b_event', allowed_b1_types: [], expected_b2_level: '国家级', level_policy: 'explicit', department: '', note: '', source_sheets: [] }]

describe('assistant project rules', () => {
  it('calculates category scores and links spacing variants through one catalog identity', () => {
    const value = project()
    expect(categoryScore(schema, value, 'b1')).toBe(5)
    expect(categoryScore(schema, value, 'b2')).toBe(44.8)
    expect(linkedB1(value, value.entries.b2[0])?.id).toBe('b1')
    expect(exactEvent('全国 大学生数学竞赛', events)?.event_id).toBe('event-1')
  })

  it('ranks similar catalog names and reports field paths', () => {
    expect(eventMatches('全国大学生数学比赛', events)[0]?.event_id).toBe('event-1')
    const value = project()
    value.entries.b1[0].values.date = '2025-09-01'
    expect(validateProject(schema, value).some((item) => item.path.endsWith('.date'))).toBe(true)
  })

  it('ignores years and rounds when ranking C3 and B catalog names', () => {
    const catalog: CatalogEvent[] = [
      { ...events[0], event_id: 'c3-1', canonical_name: '北理百科知识竞赛', display_name: '北理百科知识竞赛', classification: 'c3' },
      { ...events[0], event_id: 'b-1', canonical_name: '人文知识竞赛', display_name: '人文知识竞赛', classification: 'b_event' },
    ]
    expect(rankEventMatches('2025百科知识竞赛', catalog)[0]).toMatchObject({ event: { event_id: 'c3-1' }, score: 0.96 })
    expect(rankEventMatches('2025北京理工大学人文知识竞赛', catalog)[0]).toMatchObject({ event: { event_id: 'b-1' }, score: 0.94 })
    expect(rankEventMatches('睿信书院国防知识竞赛', catalog)[0].score).toBeLessThan(0.9)
  })

  it('rejects profile values outside the spreadsheet selection lists', () => {
    const value = project()
    value.student.term = '随意填写的学期'
    value.student.major = '名单外专业'
    const problems = validateProject(schema, value)
    expect(problems.some((item) => item.path === 'student.term')).toBe(true)
    expect(problems.some((item) => item.path === 'student.major')).toBe(true)
  })

  it('requires a B event catalog identity or an explicit unlisted-event acknowledgement', () => {
    const value = project()
    value.entries.b1[0].catalog_event_id = ''
    expect(validateProject(schema, value).some((item) => item.path.endsWith('.catalog_event_id'))).toBe(true)
    value.entries.b1[0].unlisted_event_acknowledged = true
    value.entries.b1[0].event_match_status = 'unlisted'
    expect(validateProject(schema, value).some((item) => item.path.endsWith('.catalog_event_id'))).toBe(false)
  })

  it('uses continuous B2 proof numbering and switches to multi-file names', () => {
    const value = project()
    const names = [...desiredProofNames(value).values()]
    expect(names).toContain('B1-1.pdf')
    expect(names).toContain('B2-1-1.jpg')
    expect(names).toContain('B2-1-2.pdf')
    expect(names).toContain('B2-2.pdf')
  })

  it('keeps a no-credit draft in the local project without counting or validating it', () => {
    const value = project()
    value.entries.b1.push({
      id: 'draft', catalog_event_id: 'no-credit', excluded_from_scoring: true,
      values: { name: '目前不加综测项目' }, proofs: [],
    })

    expect(categoryScore(schema, value, 'b1')).toBe(5)
    expect(validateProject(schema, value).some((issue) => issue.path.startsWith('entries.b1.1'))).toBe(false)
  })

  it('recommends B1 records by catalog identity, normalized name and date', () => {
    const value = project()
    const b2 = value.entries.b2[0]
    value.entries.b1.push({
      id: 'b1-other', catalog_event_id: 'event-1',
      values: { name: '同一赛事的另一个项目', date: '2025-05', contest_type: '竞赛' }, proofs: [],
    })

    const candidates = b1LinkCandidates(value, b2)
    expect(candidates.map((candidate) => candidate.entry.id)).toEqual(['b1', 'b1-other'])
    expect(candidates[0].reasons).toEqual(['同一名单赛事', '填写名称一致', '赛事时间一致'])
  })
})
