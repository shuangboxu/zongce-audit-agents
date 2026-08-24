import { computed, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it, vi } from 'vitest'
import type { CounselorClassState } from '../../types/counselor-audit'
import type { CounselorAuditContext } from '../../types/counselor-audit-context'
import { counselorAuditContextKey } from '../../types/counselor-audit-context'
import CounselorClassOverviewView from './CounselorClassOverviewView.vue'

describe('counselor class overview', () => {
  it('opens the class roster instead of starting record review', async () => {
    const classState: CounselorClassState = {
      schema_version: 1, class_key: 'class-2424', directory_name: 'class-2424', class_name: '睿信2424',
      grade: '睿信2024级', term: '2024-2025(2)', advisor: '辅导员', current_package_revision_id: 'revision-1',
      package_revision_ids: ['revision-1'], student_keys: [], status: 'pending', source_kind: 'standard', updated_at: '',
    }
    const selectClass = vi.fn()
    const exportPublication = vi.fn()
    const publicationSort = ref('student_id' as const)
    const context = {
      classes: computed(() => [classState]), students: ref([]), busy: ref(false),
      emptyDirectories: ref([]), importFailures: ref([]), message: ref(''),
      publicationSort, exportPublication, selectClass,
    } as unknown as CounselorAuditContext
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', name: 'counselor-audit-overview', component: { template: '<div />' } },
        { path: '/class/:classKey', name: 'counselor-audit-class', component: { template: '<div />' } },
      ],
    })
    await router.push('/')
    await router.isReady()
    const wrapper = mount(CounselorClassOverviewView, {
      global: { plugins: [router], provide: { [counselorAuditContextKey as symbol]: context } },
    })

    const action = wrapper.findAll('button').find((button) => button.text().includes('进入班级名单'))
    expect(action).toBeDefined()
    expect(wrapper.text()).not.toContain('开始流水审核')
    expect(wrapper.text()).toContain('审核完成')
    expect(wrapper.text()).not.toContain('已结案')
    await wrapper.get('select[aria-label="公示表2学生排序"]').setValue('name_pinyin')
    expect(publicationSort.value).toBe('name_pinyin')
    const exportButton = wrapper.findAll('button').find((button) => button.text().includes('导出所选'))
    await exportButton!.trigger('click')
    expect(exportPublication).toHaveBeenCalledWith(['class-2424'])
    await action!.trigger('click')

    expect(selectClass).toHaveBeenCalledWith('class-2424')
    await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('counselor-audit-class'))
    expect(router.currentRoute.value.params.classKey).toBe('class-2424')
  })
})
