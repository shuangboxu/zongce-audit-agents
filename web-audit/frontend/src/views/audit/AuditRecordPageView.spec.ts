import { computed, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it, vi } from 'vitest'
import type { AuditReviewTarget, AuditWorkspaceStudent } from '../../types/audit-workspace'
import type { LeaderAuditContext } from '../../types/leader-audit-context'
import { leaderAuditContextKey } from '../../types/leader-audit-context'
import AuditRecordPageView from './AuditRecordPageView.vue'

function target(id: string, label: string): AuditReviewTarget {
  return { id, kind: 'system', label, title: `${label} 自动检查`, issues: ['待人工确认'] }
}

describe('audit record workflow page', () => {
  it('moves to the next route after one decision is saved', async () => {
    const targets = ref([target('system:first', '检查1'), target('system:second', '检查2')])
    const selectedTargetIndex = ref(0)
    const student = ref<AuditWorkspaceStudent>({
      state: {
        student_key: '1120240001', canonical_name: '测试同学+1120240001', directory_name: '测试同学+1120240001',
        current_revision_id: 'rev-1', revision_ids: ['rev-1'], status: 'pending',
        decisions: {
          'system:first': { status: 'pending', note: '', revision_id: 'rev-1' },
          'system:second': { status: 'pending', note: '', revision_id: 'rev-1' },
        },
        proof_links: {}, updated_at: '2026-01-01T00:00:00Z',
      },
      revision: {
        schema_version: 1, revision_id: 'rev-1', created_at: '2026-01-01T00:00:00Z',
        directory_name: '测试同学+1120240001', archive_name: '测试同学+1120240001.zip', tree_fingerprint: 'tree',
        result: { index: 1, status: 'needs_review', issues: [], student: { name: '测试同学', student_id: '1120240001' }, proof_files: [] },
        changes: [], file_manifest: [], match_conflicts: [],
      },
    })
    const decide = vi.fn(async () => {
      selectedTargetIndex.value = 1
      return 'system:second'
    })
    const targetGroups = computed(() => targets.value.map((current) => ({
      id: `single:${current.id}`, label: current.label, title: current.title, targets: [current], linked: false,
    })))
    const context = {
      selectedKey: ref('1120240001'), selectedTargetIndex, students: ref([student.value]),
      selected: computed(() => student.value), targets: computed(() => targets.value),
      targetGroups,
      selectedTarget: computed(() => targets.value[selectedTargetIndex.value] || null),
      selectedGroup: computed(() => targetGroups.value[selectedTargetIndex.value] || null),
      selectedDecision: computed(() => student.value.state.decisions[targets.value[selectedTargetIndex.value].id]),
      statusLabels: { pending: '待审核', in_progress: '审核中', returned: '已退回', resubmitted: '已重新提交', approved: '已通过', invalid: '文件异常' },
      decisionLabel: (status = 'pending') => ({ pending: '待审核', approved: '已通过', rejected: '已驳回' }[status]),
      selectStudent: vi.fn(async () => undefined), resolveProof: vi.fn(), decide, decideMany: vi.fn(), message: ref(''),
    } as unknown as LeaderAuditContext
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/leader/audit/student/:studentKey', name: 'leader-audit-student', component: { template: '<div />' } },
        { path: '/leader/audit/student/:studentKey/review/:targetId', name: 'leader-audit-review', component: { template: '<div />' } },
        { path: '/leader/audit', name: 'leader-audit-overview', component: { template: '<div />' } },
      ],
    })
    await router.push('/leader/audit/student/1120240001/review/system:first')
    await router.isReady()
    const wrapper = mount(AuditRecordPageView, {
      global: { plugins: [router], provide: { [leaderAuditContextKey as symbol]: context } },
    })

    const firstQueueItem = wrapper.findAll('.audit-review-queue > button')[0]
    const backLink = wrapper.get('.audit-review-topbar nav a')
    expect(backLink.text()).toBe('← 返回测试同学总览')
    expect(backLink.attributes('href')).toBe('/leader/audit/student/1120240001')
    expect(wrapper.findAll('.audit-review-topbar nav a')).toHaveLength(1)
    expect(firstQueueItem.classes()).toContain('status-pending')
    expect(firstQueueItem.text()).toContain('○ 待审核')
    expect(wrapper.get('.audit-queue-status-summary').text()).toContain('待审 2')
    student.value.state.decisions['system:first'].status = 'rejected'
    await wrapper.vm.$nextTick()
    expect(firstQueueItem.classes()).toContain('status-rejected')
    expect(firstQueueItem.text()).toContain('! 已驳回')
    student.value.state.decisions['system:first'].status = 'pending'
    await wrapper.vm.$nextTick()

    await wrapper.get('.audit-decision-actions button').trigger('click')
    await flushPromises()

    expect(decide).toHaveBeenCalledWith(expect.objectContaining({ status: 'approved' }))
    expect(router.currentRoute.value.name).toBe('leader-audit-review')
    expect(router.currentRoute.value.params.targetId).toBe('system:second')
  })
})
