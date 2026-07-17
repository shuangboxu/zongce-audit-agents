import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import TaskView from './TaskView.vue'

describe('TaskView', () => {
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
})
