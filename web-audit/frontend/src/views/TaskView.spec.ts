import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import TaskView from './TaskView.vue'

describe('TaskView', () => {
  beforeEach(() => localStorage.clear())
  afterEach(() => vi.unstubAllGlobals())

  async function chooseFile(wrapper: ReturnType<typeof mount>, name: string) {
    const input = wrapper.find('input[type="file"]')
    Object.defineProperty(input.element, 'files', { value: [new File(['table'], name)], configurable: true })
    await input.trigger('change')
  }
  it('shows the student workflow and warning confirmation actions', () => {
    const wrapper = mount(TaskView, { props: { role: 'student' } })
    expect(wrapper.text()).toContain('表 1 → 表 2')
    expect(wrapper.text()).not.toContain('上传一份已填写的表 1')
    expect(wrapper.text()).toContain('选择表 1 文件')
    expect(wrapper.text()).toContain('开始生成')
  })

  it('accepts a workbook dropped anywhere inside the dashed upload area', async () => {
    const wrapper = mount(TaskView, { props: { role: 'student' } })
    const file = new File(['table'], 'dropped-table1.xlsx')
    const dropArea = wrapper.get('.file-drop')

    await dropArea.trigger('dragenter')
    expect(dropArea.classes()).toContain('drop-active')
    await dropArea.trigger('drop', { dataTransfer: { files: [file] } })

    expect(dropArea.classes()).not.toContain('drop-active')
    expect(wrapper.get('.file-list').text()).toContain('dropped-table1.xlsx')
  })

  it('shows the leader merge workflow and supported sorting options', () => {
    const wrapper = mount(TaskView, { props: { role: 'leader' } })
    expect(wrapper.text()).toContain('合并班级表 2')
    expect(wrapper.find('select').text()).toContain('按学号')
    expect(wrapper.text()).toContain('开始合并')
  })

  it('requires a role-specific disclaimer before the first valid submission', async () => {
    const wrapper = mount(TaskView, { props: { role: 'student' } })
    expect(localStorage.getItem('web-audit:disclaimer:student:v1')).toBeNull()
    await chooseFile(wrapper, 'table1.xlsx')
    await wrapper.find('.primary').trigger('click')
    expect(wrapper.get('[role="dialog"]').text()).toContain('学生版免责声明')
    expect(wrapper.get('[role="dialog"]').text()).toContain('保研资格受影响')

    await wrapper.get('.consent input').setValue(true)
    await wrapper.get('.dialog-actions button:last-child').trigger('click')
    expect(localStorage.getItem('web-audit:disclaimer:student:v1')).toBe('accepted')
  })

  it('keeps consent separate for each role', async () => {
    localStorage.setItem('web-audit:disclaimer:student:v1', 'accepted')
    const wrapper = mount(TaskView, { props: { role: 'leader' } })
    await chooseFile(wrapper, 'table2.xlsx')
    await wrapper.find('.primary').trigger('click')
    expect(wrapper.get('[role="dialog"]').text()).toContain('班长版免责声明')
  })

  it('shows only the table 2 download when the workbook has no issues', async () => {
    localStorage.setItem('web-audit:disclaimer:student:v1', 'accepted')
    const session = {
      session_id: 'clean-session',
      status: 'ready_to_finalize',
      issues: [],
      counts: { total: 0, pending: 0, skipped: 0, fixed: 0 },
      event_workflow: { available: true, skipped: false, catalog_version: 'test', current: null, counts: { total: 0, processed: 0, pending: 0 } },
      consistency: { current: null, counts: { total: 0, processed: 0, pending: 0 } },
      workbook_changed: false,
      can_undo: false,
      expires_in_seconds: 3600,
      downloads: null,
    }
    const finalized = {
      ...session,
      status: 'ready',
      downloads: {
        table1: '/api/v1/student/repair-sessions/clean-session/files/table1',
        table2: '/api/v1/student/repair-sessions/clean-session/files/table2',
        all: '/api/v1/student/repair-sessions/clean-session/files/all',
      },
    }
    const fetchMock = vi.fn()
      .mockResolvedValueOnce({ ok: true, json: async () => session } as Response)
      .mockResolvedValueOnce({ ok: true, json: async () => finalized } as Response)
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(TaskView, { props: { role: 'student' } })

    await chooseFile(wrapper, 'table1.xlsx')
    await wrapper.find('.primary').trigger('click')
    await flushPromises()

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(wrapper.get('.repair-result').text()).toContain('下载表 2')
    expect(wrapper.get('.repair-result').text()).not.toContain('修复')
    expect(wrapper.findAll('.result-downloads a')).toHaveLength(1)
    expect(wrapper.find('.restart-button').exists()).toBe(false)
  })
})
