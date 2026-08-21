import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import EventWorkflow from './EventWorkflow.vue'
import type { EventCatalogOption, RepairSession } from '../types/api'

const bOption: EventCatalogOption = {
  event_id: 'event_math',
  canonical_name: '全国大学生数学竞赛',
  display_name: '全国大学生数学竞赛',
  classification: 'b_event',
  allowed_b1_types: ['学科竞赛（5分/次）'],
  expected_b2_level: '国家级',
  level_policy: 'explicit',
  department: '测试部门',
  note: '国家级',
  source_sheets: ['固定赛事'],
  conditional_type: false,
  score: 0.95,
  confidence: 'high',
}

function session(option: EventCatalogOption = bOption): RepairSession {
  return {
    session_id: 'repair_session_12345678901234567890',
    status: 'normalize_event_names',
    issues: [],
    counts: { total: 0, pending: 0, skipped: 0, fixed: 0 },
    event_workflow: {
      available: true,
      skipped: false,
      catalog_version: 'test',
      counts: { total: 1, processed: 0, pending: 1 },
      current: {
        event_item_id: 'event_item_1',
        original_title: '2025年全国大学生数学竞赛',
        pairing_status: 'paired',
        pairing_id: 'event_pair_1',
        distinct_titles: ['2025年全国大学生数学竞赛'],
        recommended: option,
        alternatives: [option],
        catalog_version: 'test',
        locations: [{
          section: 'B1实践创新参与',
          row: 11,
          cell: 'C11',
          preview: {
            kind: 'row',
            columns: [
              { column: 'C', header: '赛事名称', value: '2025年全国大学生数学竞赛', target: true },
              { column: 'G', header: '竞赛类型', value: '科创活动（10分/次）', target: false },
            ],
          },
        }],
      },
    },
    consistency: { current: null, counts: { total: 0, processed: 0, pending: 0 } },
    workbook_changed: false,
    can_undo: false,
    expires_in_seconds: 3600,
    downloads: null,
  }
}

afterEach(() => vi.unstubAllGlobals())

describe('EventWorkflow', () => {
  it('shows the source Table1 row and submits an explicit normalization choice', async () => {
    const completed = { ...session(), status: 'ready_to_finalize' as const, event_workflow: { ...session().event_workflow, current: null, counts: { total: 1, processed: 1, pending: 0 } } }
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(completed), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(EventWorkflow, { props: { session: session() } })

    expect(wrapper.text()).not.toContain('系统只提供建议，名称不会在你确认前改动')
    expect(wrapper.find('.repair-issue > .issue-context').exists()).toBe(false)
    expect(wrapper.find('.source-records summary').exists()).toBe(false)
    expect(wrapper.get('table').text()).toContain('2025年全国大学生数学竞赛')
    expect((wrapper.get('#event-write-name-input').element as HTMLInputElement).value).toBe('全国大学生数学竞赛')
    await wrapper.get('#event-write-name-input').setValue('全国大学生数学竞赛（北京赛区）')
    const normalize = wrapper.findAll('button').find(button => button.text() === '确认并继续')
    expect(normalize).toBeTruthy()
    await normalize?.trigger('click')
    await vi.waitFor(() => expect(wrapper.emitted('update')).toBeTruthy())
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining('/events/event_item_1'),
      expect.objectContaining({ method: 'PATCH' }),
    )
    const request = fetchMock.mock.calls[0][1] as RequestInit
    expect(JSON.parse(String(request.body))).toMatchObject({
      action: 'normalize',
      selected_event_id: 'event_math',
      custom_name: '全国大学生数学竞赛（北京赛区）',
      location_names: { C11: '全国大学生数学竞赛（北京赛区）' },
    })
  })

  it('keeps search hidden until the last Other option is selected', async () => {
    const searched = { ...bOption, event_id: 'event_modeling', canonical_name: '美国大学生数学建模竞赛', display_name: '美国大学生数学建模竞赛' }
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ options: [searched] }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(EventWorkflow, { props: { session: session() } })

    expect(wrapper.find('#event-search-input').exists()).toBe(false)
    const choices = wrapper.findAll('#event-options > *')
    expect(choices.at(-1)?.text()).toContain('其他')
    expect(choices.at(-1)?.text()).toContain('搜索完整名单')

    await choices.at(-1)?.find('input').setValue(true)
    expect(wrapper.find('#event-search-input').exists()).toBe(true)
    expect((wrapper.get('#event-search-input').element as HTMLInputElement).value).toBe('2025年全国大学生数学竞赛')
    await wrapper.get('.event-search button').trigger('click')
    await flushPromises()

    expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining('events/search?q=2025%E5%B9%B4%E5%85%A8%E5%9B%BD%E5%A4%A7%E5%AD%A6%E7%94%9F%E6%95%B0%E5%AD%A6%E7%AB%9E%E8%B5%9B'))
    expect(wrapper.get('#event-search-results').text()).toContain('美国大学生数学建模竞赛')
    await wrapper.get('input[name="event-search-option"]').setValue(true)
    expect((wrapper.get('#event-write-name-input').element as HTMLInputElement).value).toBe('美国大学生数学建模竞赛')
  })

  it('fills the selected catalog name into the write-name field on request', async () => {
    const preserved = session()
    preserved.event_workflow.current!.locations[0] = {
      ...preserved.event_workflow.current!.locations[0],
      original_title: '2025年第五届全国大学生数学比赛',
      preserve_original_name: true,
    }
    const wrapper = mount(EventWorkflow, { props: { session: preserved } })

    expect((wrapper.get('#event-write-name-input').element as HTMLInputElement).value).toBe('2025年第五届全国大学生数学比赛')
    expect(wrapper.findAll('.fill-event-name')).toHaveLength(1)
    await wrapper.get('.fill-event-name').trigger('click')
    expect((wrapper.get('#event-write-name-input').element as HTMLInputElement).value).toBe('全国大学生数学竞赛')
  })

  it('warns for a C3 catalog match and loads the guided conversion fields', async () => {
    const c3Option = { ...bOption, event_id: 'event_c3', classification: 'c3' as const, canonical_name: '校园文化艺术赛事', display_name: '校园文化艺术赛事' }
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      available: true,
      target_row: 19,
      target_mode: 'empty',
      fields: [{ key: 'name', label: '活动名称', cell: 'C19', value: '校园文化艺术赛事', editor: { type: 'text', editable: true } }],
    }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(EventWorkflow, { props: { session: session(c3Option) } })
    await flushPromises()

    expect(wrapper.text()).toContain('该项目在名单中计入 C3')
    expect(wrapper.text()).toContain('移入 C3 第 19 行前请确认')
    expect((wrapper.get('.conversion-fields input').element as HTMLInputElement).value).toBe('校园文化艺术赛事')
  })

  it('handles a B2-only event inside the normalization card', async () => {
    const orphan = session()
    orphan.event_workflow.current = {
      ...orphan.event_workflow.current!,
      pairing_status: 'b2_only',
      locations: [orphan.event_workflow.current!.locations[0]],
      b1_link_candidates: [],
    }
    const completed = { ...orphan, status: 'review_event_fields' as const }
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(completed), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(EventWorkflow, { props: { session: orphan } })

    expect(wrapper.text()).toContain('未找到对应的 B1 参与记录')
    expect(wrapper.text()).not.toContain('参与分已在往年计入')
    await wrapper.get('input[value="no_b1"]').setValue(true)
    expect(wrapper.text()).toContain('参与分已在往年计入')
    await wrapper.get('input[value="previous_year"]').setValue(true)
    await wrapper.get('.workflow-main-actions button:last-child').trigger('click')
    await vi.waitFor(() => expect(wrapper.emitted('update')).toBeTruthy())
    const request = fetchMock.mock.calls[0][1] as RequestInit
    expect(JSON.parse(String(request.body))).toMatchObject({
      action: 'normalize',
      participation_action: 'previous_year',
    })
  })

  it('submits the edited B1 fill values for a B2-only event', async () => {
    const orphan = session()
    orphan.event_workflow.current = {
      ...orphan.event_workflow.current!,
      pairing_status: 'b2_only',
      b1_link_candidates: [],
    }
    const plan = {
      available: true,
      target_row: 11,
      fields: [
        { key: 'name', label: '赛事名称', cell: 'C11', value: '全国大学生数学竞赛', editor: { type: 'text', editable: true } },
        { key: 'contest_type', label: '竞赛类型', cell: 'G11', value: '', editor: { type: 'text', editable: true } },
        { key: 'completion', label: '完成情况', cell: 'I11', value: '', editor: { type: 'text', editable: true } },
      ],
    }
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(plan), { status: 200, headers: { 'Content-Type': 'application/json' } }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ ...orphan, status: 'review_event_fields' }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(EventWorkflow, { props: { session: orphan } })

    await wrapper.get('input[value="create_b1"]').setValue(true)
    await flushPromises()
    await wrapper.get('input[id="event-write-name-input"]').setValue('全国大学生数学竞赛（个人赛）')
    const editable = wrapper.findAll('.b1-fill-plan input:not(:disabled)')
    await editable[0].setValue('学科竞赛（5分/次）')
    await editable[1].setValue('统计学期内参与且完成')
    await wrapper.get('.workflow-main-actions button:last-child').trigger('click')
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    const request = fetchMock.mock.calls[1][1] as RequestInit
    expect(JSON.parse(String(request.body))).toMatchObject({
      participation_action: 'create_b1',
      values: {
        name: '全国大学生数学竞赛（个人赛）',
        contest_type: '学科竞赛（5分/次）',
        completion: '统计学期内参与且完成',
      },
    })
  })

  it('allows a possible B1/B2 pair to be separated', async () => {
    const possible = session()
    possible.event_workflow.current = { ...possible.event_workflow.current!, pairing_status: 'possible_pair' }
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(possible), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(EventWorkflow, { props: { session: possible } })

    expect(wrapper.text()).toContain('发现名称相近的 B1、B2 记录')
    expect(wrapper.text()).toContain('按同一赛事处理不会合并或删除记录')
    const separate = wrapper.findAll('.more-actions button').find(button => button.text() === '分别规范名称')
    expect(separate).toBeTruthy()
    await separate?.trigger('click')
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalled())
    const request = fetchMock.mock.calls[0][1] as RequestInit
    expect(JSON.parse(String(request.body))).toMatchObject({ action: 'separate' })
  })

  it('explains that multiple B1 records remain independent when their names are normalized together', async () => {
    const multiple = session()
    multiple.event_workflow.current = {
      ...multiple.event_workflow.current!,
      pairing_status: 'possible_pair',
      record_counts: { b1: 2, b2: 1, total: 3, allows_multiple: true },
      locations: [
        { ...multiple.event_workflow.current!.locations[0], original_title: '全国大学生数学竞赛国家级', suggested_name: '全国大学生数学竞赛（国家级）', name_qualifier: '国家级' },
        { ...multiple.event_workflow.current!.locations[0], row: 12, cell: 'C12', original_title: '全国大学生数学竞赛省部级', suggested_name: '全国大学生数学竞赛（省部级）', name_qualifier: '省部级' },
        { ...multiple.event_workflow.current!.locations[0], section: 'B2创新成果', row: 15, cell: 'C15', original_title: '全国大学生数学竞赛', suggested_name: '全国大学生数学竞赛' },
      ],
    }
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ ...multiple, status: 'review_event_fields' }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(EventWorkflow, { props: { session: multiple } })

    expect(wrapper.text()).toContain('2 条 B1、1 条 B2 将分别保留')
    expect(wrapper.text()).toContain('按同一赛事处理不会合并或删除记录')
    expect((wrapper.get('#event-write-name-input').element as HTMLInputElement).value).toBe('全国大学生数学竞赛（国家级）')
    expect((wrapper.get('#event-write-name-C12').element as HTMLInputElement).value).toBe('全国大学生数学竞赛（省部级）')
    expect((wrapper.get('#event-write-name-C15').element as HTMLInputElement).value).toBe('全国大学生数学竞赛')
    const normalize = wrapper.findAll('.workflow-main-actions button').find(button => button.text() === '确认并继续')
    expect(normalize).toBeTruthy()
    expect(wrapper.find('.related-records-note.warning').exists()).toBe(false)
    await normalize?.trigger('click')
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalled())
    const request = fetchMock.mock.calls[0][1] as RequestInit
    expect(JSON.parse(String(request.body))).toMatchObject({
      location_names: {
        C11: '全国大学生数学竞赛（国家级）',
        C12: '全国大学生数学竞赛（省部级）',
        C15: '全国大学生数学竞赛',
      },
    })
  })
})
