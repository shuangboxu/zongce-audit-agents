import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import type { AssistantCategory, AssistantSchema, CatalogEvent, FillProject, ProjectEntry } from '../types/assistant'
import C3CatalogReview from './C3CatalogReview.vue'
import { associateExactC3Entries } from '../services/c3-catalog-review'

function category(key: AssistantCategory['key'], capacity = 10): AssistantCategory {
  const fields: AssistantCategory['fields'] = key === 'b1' ? [
    { key: 'contest_type', label: '竞赛类型', type: 'select', column: 7, options: [{ value: '学科竞赛（5分/次）' }] },
  ] : []
  return { key, label: key.toUpperCase(), short_label: key.toUpperCase(), start_row: 1, capacity, score_cap: 100, fields }
}

const schema: AssistantSchema = {
  schema_version: 1, template_version: '1', rule_version: '1', project_filename: 'project.json', proof_directory: '证明材料', supported_browsers: [],
  categories: [category('b1'), category('b2'), category('academic'), category('c1'), category('c2'), category('c3'), category('c4')],
}

const baseEvent: Omit<CatalogEvent, 'event_id' | 'canonical_name' | 'display_name' | 'classification'> = {
  allowed_b1_types: ['学科竞赛（5分/次）'], expected_b2_level: null, level_policy: 'proof_required', department: '', note: '', source_sheets: [],
}
const events: CatalogEvent[] = [
  { ...baseEvent, event_id: 'c3-baike', canonical_name: '北理百科知识竞赛', display_name: '北理百科知识竞赛', classification: 'c3' },
  { ...baseEvent, event_id: 'b-humanities', canonical_name: '人文知识竞赛', display_name: '人文知识竞赛', classification: 'b_event' },
]

function entry(id: string, name: string, award = '仅参与，无获奖'): ProjectEntry {
  return {
    id, catalog_event_id: '', proofs: [],
    values: { name, date: '2025-09', participation_score: 3, team: '个人/系数1', award, proof_status: '有电子证明' },
  }
}

function project(c3Entries: ProjectEntry[]): FillProject {
  return {
    schema_version: 1, app_version: '1', project_id: 'p', created_at: '', updated_at: '', template_version: '1', template_hashes: {}, rule_version: '1', catalog_version: 'catalog-1',
    student: { term: '', name: '', student_id: '', grade: '', class_name: '', major: '', advisor: '' },
    entries: { b1: [], b2: [], academic: [], c1: [], c2: [], c3: c3Entries, c4: [] },
  }
}

describe('C3 catalog review', () => {
  it('normalizes a high-confidence C3 name with one click and can keep the original', async () => {
    const value = project([entry('c3-1', '2025百科知识竞赛'), entry('c3-2', '2025百科知识竞赛')])
    const wrapper = mount(C3CatalogReview, { props: { schema, project: value, events, directory: null } })
    expect(wrapper.text()).toContain('2 项需要确认')
    await wrapper.findAll('button').find((button) => button.text() === '使用C3名单名称')!.trigger('click')
    expect(value.entries.c3[0].values.name).toBe('北理百科知识竞赛')
    expect(value.entries.c3[0].catalog_event_id).toBe('c3-baike')
    await wrapper.findAll('button').find((button) => button.text() === '保留在C3')!.trigger('click')
    expect(value.entries.c3[1].catalog_review?.decision).toBe('kept_c3')
    expect(wrapper.text()).not.toContain('项需要确认')
  })

  it('moves a likely B event into B1 and preserves its written name', async () => {
    const value = project([entry('c3-humanities', '2025北京理工大学人文知识竞赛')])
    const wrapper = mount(C3CatalogReview, { props: { schema, project: value, events, directory: null } })
    expect(wrapper.text()).toContain('可能属于B类')
    await wrapper.get('button:not(.secondary-action):not(.text-action)').trigger('click')
    expect(value.entries.c3).toHaveLength(0)
    expect(value.entries.b1).toHaveLength(1)
    expect(value.entries.b1[0]).toMatchObject({
      catalog_event_id: 'b-humanities',
      values: { name: '2025北京理工大学人文知识竞赛', contest_type: '学科竞赛（5分/次）' },
    })
  })

  it('creates linked B1 and B2 records for an awarded C3 entry', async () => {
    const value = project([entry('c3-humanities', '2025北京理工大学人文知识竞赛', '校级 二等奖或第2、3名/10分')])
    const wrapper = mount(C3CatalogReview, { props: { schema, project: value, events, directory: null } })
    await wrapper.findAll('button').find((button) => button.text() === '转为B1并创建B2')!.trigger('click')
    expect(value.entries.b1).toHaveLength(1)
    expect(value.entries.b2[0]).toMatchObject({ linked_b1_id: value.entries.b1[0].id, b1_resolution: 'create', reuse_linked_b1_proofs: true })
    expect(wrapper.emitted('navigate')?.[0]?.[0]).toBe('entries.b2.0.values.level')
  })

  it('silently associates an already standard C3 name before generation', () => {
    const value = project([entry('c3-exact', '北理百科知识竞赛')])
    expect(associateExactC3Entries(value, events)).toBe(1)
    expect(value.entries.c3[0]).toMatchObject({ catalog_event_id: 'c3-baike', event_match_status: 'matched' })
    expect(associateExactC3Entries(value, events)).toBe(0)
  })
})
