import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import RepairWorkspace from './RepairWorkspace.vue'
import type { RepairSession } from '../types/api'

const session: RepairSession = {
  session_id: 'repair_session_12345678901234567890',
  status: 'repair_fields',
  counts: { total: 1, pending: 1, skipped: 0, fixed: 0 },
  expires_in_seconds: 3600,
  downloads: null,
  event_workflow: { available: true, skipped: false, catalog_version: 'test', current: null, counts: { total: 0, processed: 0, pending: 0 } },
  consistency: { current: null, counts: { total: 0, processed: 0, pending: 0 } },
  workbook_changed: false,
  can_undo: false,
  issues: [{
    issue_id: 'issue_123',
    code: 'MISSING_REQUIRED_FIELD',
    sheet: 'Sheet1',
    cell: 'I11',
    row: 11,
    column: 'I',
    section: 'B1实践创新参与',
    field_key: 'completion',
    field_label: '完成情况',
    message: 'B1实践创新参与 第11行缺少：完成情况',
    current_value: '',
    status: 'pending',
    editor: { type: 'select', editable: true, options: ['已完成', '进行中'] },
    preview: {
      kind: 'row',
      data_row: 11,
      columns: [
        { column: 'C:D', header: '赛事名称', value: '测试赛事', target: false, span: 2 },
        { column: 'I', header: '完成情况', value: '', target: true },
      ],
    },
  }],
}

afterEach(() => vi.unstubAllGlobals())

describe('RepairWorkspace', () => {
  it('shows the original table1 row and restricts a dropdown issue to its options', () => {
    const wrapper = mount(RepairWorkspace, { props: { session } })

    expect(wrapper.text()).not.toContain('已修复 0 项')
    expect(wrapper.text()).not.toContain('B1实践创新参与 · 第 11 行 · I11')
    expect(wrapper.get('table').text()).toContain('测试赛事')
    expect(wrapper.get('th').attributes('colspan')).toBe('2')
    expect(wrapper.get('td.target').text()).toContain('未填写')
    const options = wrapper.get('select').findAll('option')
    expect(options[0].attributes('hidden')).toBeDefined()
    expect(options.slice(1).map(option => option.text())).toEqual(['已完成', '进行中'])
    expect(wrapper.find('input[type="text"]').exists()).toBe(false)
  })

  it('saves the selected option and advances using the repair API', async () => {
    const completed: RepairSession = {
      ...session,
      status: 'ready_to_finalize',
      counts: { total: 1, pending: 0, skipped: 0, fixed: 1 },
      issues: [],
    }
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(completed), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(RepairWorkspace, { props: { session } })

    await wrapper.get('select').setValue('已完成')
    await wrapper.get('.repair-actions button:last-child').trigger('click')
    await vi.waitFor(() => expect(wrapper.emitted('update')).toBeTruthy())

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/student/repair-sessions/repair_session_12345678901234567890/issues/issue_123',
      expect.objectContaining({ method: 'PATCH' }),
    )
  })
})
