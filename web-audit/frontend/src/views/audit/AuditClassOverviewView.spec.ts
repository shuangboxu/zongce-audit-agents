import { computed, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it, vi } from 'vitest'
import type { LeaderAuditContext } from '../../types/leader-audit-context'
import type { AuditWorkspaceStudent } from '../../types/audit-workspace'
import { leaderAuditContextKey } from '../../types/leader-audit-context'
import AuditClassOverviewView from './AuditClassOverviewView.vue'

describe('audit class summary drawer', () => {
  it('opens summary parameters from the top-right action', async () => {
    const context = {
      students: ref([]), filteredStudents: computed(() => []), inclusionRows: computed(() => []),
      search: ref(''), statusFilter: ref('all'), deleteImportedZip: ref(true), forceIncludeIncomplete: ref(false),
      summarySort: ref('student_id'), busy: ref(false), message: ref(''), workspaceIssues: ref([]),
      openConflicts: computed(() => []), stats: computed(() => ({ pending: 0, returned: 0, approved: 0 })),
      statusLabels: { pending: '待审核', in_progress: '审核中', returned: '已退回', resubmitted: '已重新提交', approved: '已通过', invalid: '文件异常' },
      overviewStatusLabels: { pending: '待审核', returned: '已退回', approved: '已通过' },
      overviewStatus: (student: AuditWorkspaceStudent) => student.state.status === 'approved' ? 'approved' : student.state.status === 'returned' ? 'returned' : 'pending',
      refreshWorkspace: vi.fn(), cleanupTransactions: vi.fn(), mergeApprovedTable2: vi.fn(),
      exportInclusionReport: vi.fn(), exportFeedback: vi.fn(), exportAuditJson: vi.fn(),
    } as unknown as LeaderAuditContext
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: { template: '<div />' } }] })
    await router.push('/')
    await router.isReady()
    const wrapper = mount(AuditClassOverviewView, {
      global: { plugins: [router], provide: { [leaderAuditContextKey as symbol]: context } },
    })

    await wrapper.get('.audit-summary-trigger').trigger('click')

    expect(document.body.textContent).toContain('汇总排序')
    expect(document.body.textContent).toContain('强制纳入未通过学生')
    expect(document.body.textContent).toContain('其他导出')
    expect(wrapper.findAll('.audit-overview button').map((button) => button.text())).toEqual([
      '0全部学生', '0待审核', '0已退回', '0已通过',
    ])
  })

  it('offers replacement and permanent deletion for each student', async () => {
    const student: AuditWorkspaceStudent = {
      state: {
        student_key: '1120240915', canonical_name: '陈卓凡+1120240915', directory_name: '陈卓凡+1120240915',
        current_revision_id: 'rev-1', revision_ids: ['rev-1'], status: 'pending', decisions: {}, proof_links: {}, updated_at: '',
      },
      revision: {
        schema_version: 1, revision_id: 'rev-1', created_at: '', directory_name: '陈卓凡+1120240915', archive_name: '学生.zip', tree_fingerprint: 'tree',
        result: { index: 1, status: 'ok', issues: [], student: { name: '陈卓凡', student_id: '1120240915', class_name: '睿信2424' } },
        changes: [], file_manifest: [], match_conflicts: [],
      },
    }
    const replaceStudent = vi.fn()
    const removeStudent = vi.fn()
    const context = {
      students: ref([student]), filteredStudents: computed(() => [student]), inclusionRows: computed(() => []),
      search: ref(''), statusFilter: ref('all'), deleteImportedZip: ref(true), forceIncludeIncomplete: ref(false),
      summarySort: ref('student_id'), busy: ref(false), message: ref(''), workspaceIssues: ref([]),
      openConflicts: computed(() => []), stats: computed(() => ({ pending: 1, returned: 0, approved: 0 })),
      statusLabels: { pending: '待审核', in_progress: '审核中', returned: '已退回', resubmitted: '已重新提交', approved: '已通过', invalid: '文件异常' },
      overviewStatusLabels: { pending: '待审核', returned: '已退回', approved: '已通过' },
      overviewStatus: (current: AuditWorkspaceStudent) => current.state.status === 'approved' ? 'approved' : current.state.status === 'returned' ? 'returned' : 'pending',
      refreshWorkspace: vi.fn(), cleanupTransactions: vi.fn(), mergeApprovedTable2: vi.fn(),
      exportInclusionReport: vi.fn(), exportFeedback: vi.fn(), exportAuditJson: vi.fn(), replaceStudent, removeStudent,
    } as unknown as LeaderAuditContext
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: { template: '<div />' } }] })
    await router.push('/')
    await router.isReady()
    const wrapper = mount(AuditClassOverviewView, {
      global: { plugins: [router], provide: { [leaderAuditContextKey as symbol]: context } },
    })

    expect(wrapper.text()).toContain('替换材料')
    expect(wrapper.text()).toContain('删除')
    const replacementInput = wrapper.get('input[type=file]')
    Object.defineProperty(replacementInput.element, 'files', {
      configurable: true, value: [new File(['zip'], '修改后.zip', { type: 'application/zip' })],
    })
    await replacementInput.trigger('change')
    await wrapper.get('.student-delete-action').trigger('click')
    expect(replaceStudent).toHaveBeenCalledWith(student, expect.any(Event))
    expect(removeStudent).toHaveBeenCalledWith(student)
  })
})
