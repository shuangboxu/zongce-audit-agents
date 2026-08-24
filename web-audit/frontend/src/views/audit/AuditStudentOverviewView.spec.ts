import { computed, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it, vi } from 'vitest'
import type { AuditReviewTarget, AuditWorkspaceStudent, RecordAuditDecision } from '../../types/audit-workspace'
import type { LeaderAuditContext } from '../../types/leader-audit-context'
import { leaderAuditContextKey } from '../../types/leader-audit-context'
import AuditStudentOverviewView from './AuditStudentOverviewView.vue'

describe('audit student overview scores', () => {
  it('shows category scores from table 1 instead of review progress counts', async () => {
    const targets: AuditReviewTarget[] = [
      { id: 'system:approved', kind: 'system', label: '基本信息', title: '基本信息', change: { kind: 'profile_changed', record_id: 'profile', summary: '基本信息有修改', changed_fields: ['profile'], proof_added: [], proof_removed: [] } },
      { id: 'system:rejected', kind: 'system', label: 'B1-1', title: '退回项目' },
      { id: 'system:pending', kind: 'system', label: 'C1-1', title: '待审项目', change: { kind: 'record_modified', record_id: 'c1-1', summary: '项目有修改', changed_fields: ['score'], proof_added: [], proof_removed: [] } },
    ]
    const student: AuditWorkspaceStudent = {
      state: {
        student_key: '1120240001', canonical_name: '测试同学+1120240001', directory_name: '测试同学+1120240001',
        current_revision_id: 'rev-1', revision_ids: ['rev-1'], status: 'pending', decisions: {
          'system:approved': { status: 'approved', note: '', revision_id: 'rev-1' },
          'system:rejected': { status: 'rejected', note: '', revision_id: 'rev-1' },
          'system:pending': { status: 'pending', note: '', revision_id: 'rev-1' },
        }, proof_links: {}, updated_at: '',
      },
      revision: {
        schema_version: 1, revision_id: 'rev-1', created_at: '', directory_name: '测试同学+1120240001', archive_name: '学生.zip', tree_fingerprint: 'tree',
        result: {
          index: 1, status: 'ok', issues: [], student: { name: '测试同学', student_id: '1120240001' },
          categories: {
            B1: { detail: '', total: 30 }, B2: { detail: '', total: 92.5 }, C1: { detail: '', total: 8 },
            C2: { detail: '', total: 16.8 }, C3: { detail: '', total: 19 }, C4: { detail: '', total: 5 },
          },
        },
        changes: [], file_manifest: [], match_conflicts: [],
      },
    }
    const context = {
      selectedKey: ref(student.state.student_key), students: ref([student]), selected: computed(() => student),
      targets: computed(() => targets), targetGroups: computed(() => targets.map((target) => ({
        id: `single:${target.id}`, label: target.label, title: target.title, targets: [target], linked: false,
      }))), selectedChangeCounts: computed(() => ({ modified: 0, added: 0, removed: 0 })),
      statusLabels: { pending: '待审核', in_progress: '审核中', returned: '已退回', resubmitted: '已重新提交', approved: '已通过', invalid: '文件异常' },
      decisionLabel: vi.fn((status: RecordAuditDecision['status'] = 'pending') => ({ pending: '待审核', approved: '已通过', rejected: '已驳回' }[status])), selectStudent: vi.fn(async () => undefined),
      previousRevision: ref(null), previousRecordTitle: vi.fn(), matchCandidateValue: vi.fn(), updateMatchCandidate: vi.fn(), resolveMatch: vi.fn(),
    } as unknown as LeaderAuditContext
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/leader/audit', name: 'leader-audit-overview', component: { template: '<div />' } },
        { path: '/leader/audit/student/:studentKey', name: 'leader-audit-student', component: AuditStudentOverviewView },
        { path: '/leader/audit/student/:studentKey/review/:targetId', name: 'leader-audit-review', component: { template: '<div />' } },
      ],
    })
    await router.push('/leader/audit/student/1120240001')
    await router.isReady()
    const wrapper = mount(AuditStudentOverviewView, {
      global: { plugins: [router], provide: { [leaderAuditContextKey as symbol]: context } },
    })

    const scoreSummary = wrapper.get('.audit-score-summary')
    expect(scoreSummary.text()).toContain('分类得分')
    expect(scoreSummary.text()).toContain('92.5 分')
    expect(scoreSummary.text()).toContain('16.8 分')
    expect(scoreSummary.text()).toContain('B类总分100 分')
    expect(scoreSummary.text()).toContain('C类总分48.8 分')
    expect(scoreSummary.findAll('article.total')).toHaveLength(2)
    expect(wrapper.text()).not.toContain('分类进度')
    expect(scoreSummary.text()).not.toContain('已处理')
    expect(wrapper.get('.target-decision.approved').text()).toBe('已通过')
    expect(wrapper.get('.target-decision.rejected').text()).toBe('已驳回')
    expect(wrapper.get('.target-decision.pending').text()).toBe('待审核')
    expect(wrapper.findAll('.target-change')).toHaveLength(1)
    expect(wrapper.get('.target-change').element.closest('button')?.textContent).toContain('待审项目')
  })
})
