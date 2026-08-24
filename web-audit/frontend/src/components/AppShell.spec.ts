import { mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, describe, expect, it } from 'vitest'
import AppShell from './AppShell.vue'

const wrappers: Array<ReturnType<typeof mount>> = []

afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
})

async function mountShell(path = '/leader/audit') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/student', component: { template: '<div />' } },
      { path: '/student/fill', component: { template: '<div />' } },
      { path: '/leader', component: { template: '<div />' } },
      { path: '/leader/audit', component: { template: '<div />' } },
      { path: '/counselor', component: { template: '<div />' } },
      { path: '/counselor/audit', component: { template: '<div />' } },
    ],
  })
  await router.push(path)
  await router.isReady()
  const wrapper = mount(AppShell, { global: { plugins: [router] }, slots: { default: '<div class="content">内容</div>' } })
  wrappers.push(wrapper)
  return wrapper
}

describe('app navigation drawer', () => {
  it('is collapsed by default and opens from the top-left menu button', async () => {
    const wrapper = await mountShell()
    const button = wrapper.get('.app-menu-button')

    expect(wrapper.find('.app-header').exists()).toBe(false)
    expect(wrapper.find('.app-navigation').exists()).toBe(false)
    expect(button.attributes('aria-expanded')).toBe('false')

    await button.trigger('click')

    expect(button.attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('.app-navigation').text()).toContain('综测表格工具')
    expect(wrapper.get('.app-side-nav a.active').text()).toContain('本地审核')
  })

  it('closes with Escape and after navigating to another function', async () => {
    const wrapper = await mountShell()
    await wrapper.get('.app-menu-button').trigger('click')
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.app-navigation').exists()).toBe(false)

    await wrapper.get('.app-menu-button').trigger('click')
    await wrapper.findAll('.app-side-nav a')[1].trigger('click')
    await wrapper.vm.$nextTick()
    expect(wrapper.find('.app-navigation').exists()).toBe(false)
  })

  it('shows separate counselor audit and table2 merge entries with one active item', async () => {
    const wrapper = await mountShell('/counselor/audit')
    await wrapper.get('.app-menu-button').trigger('click')

    const links = wrapper.findAll('.app-side-nav a')
    expect(links.map((link) => link.text())).toEqual(expect.arrayContaining([
      expect.stringContaining('辅导员审核'),
      expect.stringContaining('多班表2合并'),
    ]))
    const active = wrapper.findAll('.app-side-nav a.active')
    expect(active).toHaveLength(1)
    expect(active[0].text()).toContain('辅导员审核')
  })
})
