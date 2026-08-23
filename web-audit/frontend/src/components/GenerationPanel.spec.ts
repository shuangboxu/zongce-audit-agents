import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import type { AssistantCategory, AssistantSchema, FillProject } from '../types/assistant'
import GenerationPanel from './GenerationPanel.vue'

function category(key: AssistantCategory['key'], fields: AssistantCategory['fields'] = []): AssistantCategory {
  return { key, label: key.toUpperCase(), short_label: key.toUpperCase(), start_row: 1, capacity: 10, score_cap: 100, fields }
}

const schema: AssistantSchema = {
  schema_version: 1,
  template_version: '2025-v1',
  rule_version: '1',
  project_filename: 'project.json',
  proof_directory: '证明材料',
  supported_browsers: [],
  profile_fields: {
    term: { label: '统计学期', type: 'select', options: ['2025-2026(1)'] },
    grade: { label: '年级', type: 'select', options: ['2024级'] },
    class_name: { label: '班级', type: 'select', options: ['睿信2401'] },
    major: { label: '专业', type: 'select', options: ['人工智能'] },
    advisor: { label: '辅导员', type: 'select', options: [] },
    name: { label: '姓名', type: 'text' },
    student_id: { label: '学号', type: 'text' },
  },
  categories: [
    category('b1'),
    category('b2', [
      { key: 'rank', label: '名次/名次系数', type: 'select', column: 7, required: true, options: ['一等奖'] },
      { key: 'participation', label: '团队参与系数', type: 'select', column: 10, required: true, options: ['第1作者'] },
    ]),
    category('academic'), category('c1'), category('c2'), category('c3'), category('c4'),
  ],
}

function project(): FillProject {
  return {
    schema_version: 1,
    app_version: '1',
    project_id: 'generation-test',
    created_at: '', updated_at: '', template_version: '2025-v1', template_hashes: {},
    rule_version: '1', catalog_version: '1',
    student: {
      term: '2025-2026(1)', name: '', student_id: '1120240001', grade: '2024级',
      class_name: '睿信2401', major: '人工智能', advisor: '',
    },
    entries: {
      b1: [],
      b2: [{ id: 'b2-1', values: { rank: '', participation: '' }, proofs: [], catalog_event_id: '' }],
      academic: [], c1: [], c2: [], c3: [], c4: [],
    },
  }
}

describe('generation problem navigation', () => {
  it('shows the score overview directly below the generation heading without explanatory notes', () => {
    const wrapper = mount(GenerationPanel, {
      props: { schema, project: project(), events: [], directory: null, mode: 'folder' },
    })

    const scoreSummary = wrapper.get('.generation-score-summary')
    expect(scoreSummary.get('header').text()).toBe('分类得分')
    expect(scoreSummary.findAll('article')).toHaveLength(8)
    expect(scoreSummary.findAll('article.total')).toHaveLength(2)
    expect(wrapper.text()).not.toContain('先检查字段和本地材料')
    expect(wrapper.text()).not.toContain('分数取自当前表1')
  })

  it('emits the exact validation path for every field problem', async () => {
    const wrapper = mount(GenerationPanel, {
      props: { schema, project: project(), events: [], directory: null, mode: 'folder' },
    })

    const buttons = wrapper.findAll('.problem-list button')
    expect(buttons.length).toBe(3)
    for (const button of buttons) await button.trigger('click')

    expect(wrapper.emitted('navigate')?.map((event) => event[0])).toEqual([
      'student.name',
      'entries.b2.0.values.rank',
      'entries.b2.0.values.participation',
    ])
    await wrapper.find('.current-template button').trigger('click')
    expect(wrapper.emitted('changeTemplate')).toHaveLength(1)
  })
})
