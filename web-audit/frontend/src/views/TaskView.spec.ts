import { mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it } from 'vitest'
import TaskView from './TaskView.vue'

describe('TaskView', () => {
  beforeEach(() => localStorage.clear())

  async function chooseFile(wrapper: ReturnType<typeof mount>, name: string) {
    const input = wrapper.find('input[type="file"]')
    Object.defineProperty(input.element, 'files', { value: [new File(['table'], name)], configurable: true })
    await input.trigger('change')
  }
  it('shows the student workflow and warning confirmation actions', () => {
    const wrapper = mount(TaskView, { props: { role: 'student' } })
    expect(wrapper.text()).toContain('生成个人表 2')
    expect(wrapper.text()).toContain('选择表 1 文件')
    expect(wrapper.text()).toContain('开始生成')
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
})
