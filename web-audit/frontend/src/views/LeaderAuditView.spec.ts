import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, inject, ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import { auditArchives } from '../api/assistant-api'
import {
  applyStudentDecision, commitAuditSubmission, discoverAuditWorkspace, ensureAuditWorkspacePermission, loadAuditWorkspace, loadWorkspaceStudents,
  importAuditArchive, normalizedAuditArchive, persistStudentAuditState, rememberedAuditWorkspace, supportsAuditWorkspace,
} from '../services/audit-workspace'
import { CURRENT_AUDIT_PARSER_VERSION } from '../types/assistant'
import type { AuditWorkspaceState, AuditWorkspaceStudent } from '../types/audit-workspace'
import { leaderAuditContextKey } from '../types/leader-audit-context'
import LeaderAuditView from './LeaderAuditView.vue'

vi.mock('../api/assistant-api', () => ({ auditArchives: vi.fn() }))
vi.mock('../services/audit-workspace', () => ({
  addAuditConflict: vi.fn(),
  applyStudentDecision: vi.fn(),
  auditResultHasStableIndexes: vi.fn(() => true),
  supportsAuditWorkspace: vi.fn(() => false),
  cleanupFailedAuditTransactions: vi.fn(async () => 0),
  rememberedAuditWorkspace: vi.fn(async () => null),
  ensureAuditWorkspacePermission: vi.fn(async () => false),
  chooseAuditWorkspace: vi.fn(),
  commitAuditSubmission: vi.fn(),
  deleteAuditStudent: vi.fn(),
  discoverAuditWorkspace: vi.fn(),
  forgetAuditWorkspace: vi.fn(),
  importAuditArchive: vi.fn(),
  incompleteAuditTransactions: vi.fn(async () => []),
  loadAuditRevision: vi.fn(),
  loadAuditWorkspace: vi.fn(),
  loadWorkspaceStudents: vi.fn(),
  normalizeStudentDirectory: vi.fn(),
  normalizedAuditArchive: vi.fn(),
  persistStudentAuditState: vi.fn(),
  readAuditObject: vi.fn(),
  replaceAuditArchive: vi.fn(),
  reidentifyAuditStudent: vi.fn(),
  rememberAuditWorkspace: vi.fn(),
  resolveAuditConflict: vi.fn(),
  restoreRevisionDirectory: vi.fn(),
  revisionObjectHash: vi.fn(() => ''),
  saveAuditWorkspace: vi.fn(),
  saveStudentDecision: vi.fn(),
  table1FromStudentDirectory: vi.fn(),
  table2FromStudentDirectory: vi.fn(),
  verifyAuditWorkspace: vi.fn(async () => []),
}))

const DecisionProbe = defineComponent({
  setup() {
    const audit = inject(leaderAuditContextKey)!
    const nextTarget = ref('等待操作')
    const nextLinkedTarget = ref('等待操作')
    const run = async () => {
      nextTarget.value = await audit.decide({ status: 'approved', note: '', revision_id: 'rev-1' }) || '审核结束'
    }
    const runLinked = async () => {
      audit.selectedTargetIndex.value = 1
      nextLinkedTarget.value = await audit.decideMany([
        { targetId: 'record:b1', decision: { status: 'approved', note: '', revision_id: 'rev-linked' } },
        { targetId: 'record:b2', decision: { status: 'approved', note: '', revision_id: 'rev-linked' } },
      ]) || '审核结束'
    }
    return { nextTarget, nextLinkedTarget, run, runLinked }
  },
  template: '<button class="decision-probe" @click="run">{{ nextTarget }}</button><button class="linked-decision-probe" @click="runLinked">{{ nextLinkedTarget }}</button>',
})

describe('leader audit workspace entry', () => {
  it('keeps the temporary ZIP audit fallback when folder access is unavailable', async () => {
    const wrapper = mount(LeaderAuditView, { global: { stubs: { RouterView: true } } })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('选择班级审核工作区')
    expect(wrapper.text()).toContain('当前浏览器不支持持续写入文件夹')
    expect(wrapper.text()).toContain('临时检查ZIP')
  })

  it('restores saved students before scanning for changed files in the background', async () => {
    const handle = { name: '睿信2424' } as FileSystemDirectoryHandle
    const workspace: AuditWorkspaceState = {
      schema_version: 1, workspace_id: 'workspace', created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
      expected_term: '', expected_class_name: '', expected_template_version: '', summary_sort: 'student_id', students: {}, conflicts: [],
    }
    const student: AuditWorkspaceStudent = {
      state: {
        student_key: '1120240915', canonical_name: '陈卓凡+1120240915', directory_name: '陈卓凡+1120240915',
        current_revision_id: 'rev-1', revision_ids: ['rev-1'], status: 'pending', decisions: {}, proof_links: {}, updated_at: '2026-01-01T00:00:00Z',
      },
      revision: {
        schema_version: 1, revision_id: 'rev-1', created_at: '2026-01-01T00:00:00Z', directory_name: '陈卓凡+1120240915',
        archive_name: '陈卓凡+1120240915.zip', tree_fingerprint: 'tree',
        result: { index: 1, status: 'ok', issues: [], audit_parser_version: CURRENT_AUDIT_PARSER_VERSION },
        changes: [], file_manifest: [], match_conflicts: [],
      },
    }
    vi.mocked(supportsAuditWorkspace).mockReturnValueOnce(true)
    vi.mocked(rememberedAuditWorkspace).mockResolvedValueOnce(handle)
    vi.mocked(ensureAuditWorkspacePermission).mockResolvedValueOnce(true)
    vi.mocked(loadAuditWorkspace).mockResolvedValueOnce(workspace)
    vi.mocked(loadWorkspaceStudents).mockResolvedValueOnce([student]).mockResolvedValueOnce([student])
    vi.mocked(discoverAuditWorkspace).mockResolvedValueOnce({ submissions: [], archives: [], ignored: [] })
    const wrapper = mount(LeaderAuditView, { global: { stubs: { RouterView: true } } })

    await flushPromises()

    expect(wrapper.text()).toContain('睿信2424')
    expect(loadWorkspaceStudents).toHaveBeenCalled()
    expect(vi.mocked(loadWorkspaceStudents).mock.invocationCallOrder[0]).toBeLessThan(vi.mocked(discoverAuditWorkspace).mock.invocationCallOrder[0])
    expect(auditArchives).not.toHaveBeenCalled()
    expect(wrapper.find('.audit-operation-progress').exists()).toBe(false)
  })

  it('rebuilds a stale local snapshot and keeps the newly parsed advisor', async () => {
    const handle = { name: '睿信2424' } as FileSystemDirectoryHandle
    const workspace: AuditWorkspaceState = {
      schema_version: 1, workspace_id: 'workspace-advisor', created_at: '', updated_at: '',
      expected_term: '', expected_class_name: '睿信2424', expected_template_version: '', summary_sort: 'student_id', students: {}, conflicts: [],
    }
    const staleStudent: AuditWorkspaceStudent = {
      state: {
        student_key: '1120240915', canonical_name: '陈卓凡+1120240915', directory_name: '陈卓凡+1120240915',
        current_revision_id: 'rev-old', revision_ids: ['rev-old'], status: 'pending', decisions: {}, proof_links: {}, updated_at: '',
      },
      revision: {
        schema_version: 1, revision_id: 'rev-old', created_at: '', directory_name: '陈卓凡+1120240915',
        archive_name: '陈卓凡+1120240915.zip', tree_fingerprint: 'same-tree',
        result: {
          index: 1, status: 'ok', issues: [], audit_parser_version: 2,
          student: { name: '陈卓凡', student_id: '1120240915', class_name: '睿信2424', advisor: '' },
        },
        changes: [], file_manifest: [], match_conflicts: [],
      },
    }
    const refreshedStudent = structuredClone(staleStudent)
    refreshedStudent.state.current_revision_id = 'rev-current'
    refreshedStudent.state.revision_ids.push('rev-current')
    refreshedStudent.revision.revision_id = 'rev-current'
    refreshedStudent.revision.parent_revision_id = 'rev-old'
    refreshedStudent.revision.result.audit_parser_version = CURRENT_AUDIT_PARSER_VERSION
    refreshedStudent.revision.result.student!.advisor = '测试辅导员'
    const submission = {
      directory_name: '陈卓凡+1120240915', archive: new File(['zip'], '陈卓凡+1120240915.zip'),
      members: {}, tree_fingerprint: 'same-tree',
    }
    vi.mocked(supportsAuditWorkspace).mockReturnValueOnce(true)
    vi.mocked(rememberedAuditWorkspace).mockResolvedValueOnce(handle)
    vi.mocked(ensureAuditWorkspacePermission).mockResolvedValueOnce(true)
    vi.mocked(loadAuditWorkspace).mockResolvedValueOnce(workspace)
    vi.mocked(loadWorkspaceStudents).mockResolvedValueOnce([staleStudent]).mockResolvedValueOnce([refreshedStudent])
    vi.mocked(discoverAuditWorkspace).mockResolvedValueOnce({ submissions: [submission], archives: [], ignored: [] })
    vi.mocked(auditArchives).mockResolvedValueOnce({
      contract_version: 2,
      results: [{
        index: 1, status: 'ok', issues: [], audit_parser_version: CURRENT_AUDIT_PARSER_VERSION,
        student: { name: '陈卓凡', student_id: '1120240915', class_name: '睿信2424', advisor: '测试辅导员' },
      }],
      summary: { total: 1, ok: 1, needs_review: 0, invalid: 0 }, retention: 'memory-only',
    })
    vi.mocked(commitAuditSubmission).mockResolvedValueOnce(refreshedStudent)

    mount(LeaderAuditView, { global: { stubs: { RouterView: true } } })
    await flushPromises()

    expect(auditArchives).toHaveBeenCalledWith([submission.archive])
    expect(commitAuditSubmission).toHaveBeenCalledWith(
      handle, workspace, submission,
      expect.objectContaining({
        audit_parser_version: CURRENT_AUDIT_PARSER_VERSION,
        student: expect.objectContaining({ advisor: '测试辅导员' }),
      }),
    )
  })

  it('shows the current unzip and source ZIP cleanup progress while refreshing', async () => {
    vi.useFakeTimers()
    const handle = { name: '睿信2424' } as FileSystemDirectoryHandle
    const workspace: AuditWorkspaceState = {
      schema_version: 1, workspace_id: 'workspace-progress', created_at: '', updated_at: '',
      expected_term: '', expected_class_name: '', expected_template_version: '', summary_sort: 'student_id', students: {}, conflicts: [],
    }
    const source = new File(['zip'], '陈卓凡+1120240915.zip', { type: 'application/zip' })
    let finishNormalization!: (file: File) => void
    const normalization = new Promise<File>((resolve) => { finishNormalization = resolve })
    vi.mocked(supportsAuditWorkspace).mockReturnValueOnce(true)
    vi.mocked(rememberedAuditWorkspace).mockResolvedValueOnce(handle)
    vi.mocked(ensureAuditWorkspacePermission).mockResolvedValueOnce(true)
    vi.mocked(loadAuditWorkspace).mockResolvedValueOnce(workspace)
    vi.mocked(loadWorkspaceStudents).mockResolvedValueOnce([]).mockResolvedValueOnce([])
    vi.mocked(discoverAuditWorkspace).mockResolvedValueOnce({ submissions: [], archives: [source], ignored: [] })
    vi.mocked(normalizedAuditArchive).mockReturnValueOnce(normalization)
    vi.mocked(auditArchives).mockResolvedValue({
      contract_version: 2,
      results: [{ index: 1, status: 'ok', issues: [], student: { name: '陈卓凡', student_id: '1120240915' } }],
      summary: { total: 1, ok: 1, needs_review: 0, invalid: 0 }, retention: 'memory-only',
    })
    vi.mocked(importAuditArchive).mockResolvedValueOnce({
      directory_name: '陈卓凡+1120240915', archive: source, members: {}, tree_fingerprint: 'tree',
    })
    const wrapper = mount(LeaderAuditView, { global: { stubs: { RouterView: true } } })

    await flushPromises()
    expect(wrapper.find('.audit-operation-progress').exists()).toBe(false)

    vi.advanceTimersByTime(700)
    await flushPromises()
    expect(wrapper.get('.audit-operation-progress').text()).toContain('正在读取并解压 陈卓凡+1120240915.zip')
    expect(wrapper.get('.audit-operation-progress').text()).toContain('1 / 1 份')
    expect(wrapper.get('.audit-operation-progress').text()).toContain('处理完成前不会提前删除原 ZIP')

    finishNormalization(source)
    await flushPromises()
    expect(wrapper.find('.audit-operation-progress').exists()).toBe(false)
    vi.useRealTimers()
  })

  it('returns the next review item before the local decision write finishes', async () => {
    const handle = { name: '睿信2424' } as FileSystemDirectoryHandle
    const workspace: AuditWorkspaceState = {
      schema_version: 1, workspace_id: 'workspace-fast-decision', created_at: '', updated_at: '',
      expected_term: '', expected_class_name: '', expected_template_version: '', summary_sort: 'student_id', students: {}, conflicts: [],
    }
    const student: AuditWorkspaceStudent = {
      state: {
        student_key: '1120240001', canonical_name: '测试同学+1120240001', directory_name: '测试同学+1120240001',
        current_revision_id: 'rev-1', revision_ids: ['rev-1'], status: 'pending', proof_links: {}, updated_at: '',
        decisions: {
          profile: { status: 'pending', note: '', revision_id: 'rev-1' },
          'record:r1': { status: 'pending', note: '', revision_id: 'rev-1' },
        },
      },
      revision: {
        schema_version: 1, revision_id: 'rev-1', created_at: '', directory_name: '测试同学+1120240001', archive_name: '学生.zip', tree_fingerprint: 'tree',
        result: {
          index: 1, status: 'ok', issues: [], student: { name: '测试同学', student_id: '1120240001' },
          items: [{
            record_id: 'r1', source_confidence: 'standard', category: 'B1', category_key: 'b1', category_label: 'B1', index: 1,
            proof_prefix: 'B1-1', proof_status: '有电子证明', proof_files: [], fields: [{ key: 'name', label: '赛事名称', value: '测试赛事' }],
          }],
        },
        changes: [], file_manifest: [], match_conflicts: [],
      },
    }
    workspace.students[student.state.student_key] = student.state
    let finishPersistence!: () => void
    const pendingPersistence = new Promise<void>((resolve) => { finishPersistence = resolve })
    vi.mocked(supportsAuditWorkspace).mockReturnValueOnce(true)
    vi.mocked(rememberedAuditWorkspace).mockResolvedValueOnce(handle)
    vi.mocked(ensureAuditWorkspacePermission).mockResolvedValueOnce(true)
    vi.mocked(loadAuditWorkspace).mockResolvedValueOnce(workspace)
    vi.mocked(loadWorkspaceStudents).mockResolvedValueOnce([student])
    vi.mocked(discoverAuditWorkspace).mockReturnValueOnce(new Promise(() => undefined))
    vi.mocked(applyStudentDecision).mockImplementationOnce((_workspace, current, targetId, decision) => {
      current.state.decisions[targetId] = decision
    })
    vi.mocked(persistStudentAuditState).mockReturnValueOnce(pendingPersistence)
    const wrapper = mount(LeaderAuditView, { global: { stubs: { RouterView: DecisionProbe } } })
    await flushPromises()

    await wrapper.get('.decision-probe').trigger('click')
    await flushPromises()

    expect(wrapper.get('.decision-probe').text()).toBe('record:r1')
    expect(persistStudentAuditState).toHaveBeenCalled()
    finishPersistence()
    await flushPromises()
  })

  it('applies linked B1 and B2 decisions separately but persists the group once', async () => {
    const handle = { name: '睿信2424' } as FileSystemDirectoryHandle
    const workspace: AuditWorkspaceState = {
      schema_version: 1, workspace_id: 'workspace-linked-decision', created_at: '', updated_at: '',
      expected_term: '', expected_class_name: '', expected_template_version: '', summary_sort: 'student_id', students: {}, conflicts: [],
    }
    const linkedReference = {
      status: 'matched' as const, catalog_event_name: '全国大学生数学竞赛', written_name: '数学竞赛', catalog_version: '1',
      link_group_id: 'group-1',
    }
    const student: AuditWorkspaceStudent = {
      state: {
        student_key: '1120240002', canonical_name: '关联同学+1120240002', directory_name: '关联同学+1120240002',
        current_revision_id: 'rev-linked', revision_ids: ['rev-linked'], status: 'pending', proof_links: {}, updated_at: '',
        decisions: {
          profile: { status: 'approved', note: '', revision_id: 'rev-linked' },
          'record:b1': { status: 'pending', note: '', revision_id: 'rev-linked' },
          'record:b2': { status: 'pending', note: '', revision_id: 'rev-linked' },
          'record:c1': { status: 'pending', note: '', revision_id: 'rev-linked' },
        },
      },
      revision: {
        schema_version: 1, revision_id: 'rev-linked', created_at: '', directory_name: '关联同学+1120240002', archive_name: '学生.zip', tree_fingerprint: 'tree-linked',
        result: {
          index: 1, status: 'ok', issues: [], student: { name: '关联同学', student_id: '1120240002' },
          items: [
            {
              record_id: 'b1', source_confidence: 'standard', category: 'B1', category_key: 'b1', category_label: 'B1', index: 1,
              proof_prefix: 'B1-1', proof_status: '有电子证明', proof_files: [], fields: [],
              event_reference: { ...linkedReference, record_number: 'B1-1', linked_b1_record: 'B1-1', linked_b2_records: 'B2-1' },
            },
            {
              record_id: 'b2', source_confidence: 'standard', category: 'B2', category_key: 'b2', category_label: 'B2', index: 1,
              proof_prefix: 'B2-1', proof_status: '有电子证明', proof_files: [], fields: [],
              event_reference: { ...linkedReference, record_number: 'B2-1', linked_b1_record: 'B1-1', linked_b2_records: 'B2-1' },
            },
            {
              record_id: 'c1', source_confidence: 'standard', category: 'C1', category_key: 'c1', category_label: 'C1', index: 1,
              proof_prefix: 'C1-1', proof_status: '有电子证明', proof_files: [], fields: [],
            },
          ],
        },
        changes: [], file_manifest: [], match_conflicts: [],
      },
    }
    workspace.students[student.state.student_key] = student.state
    vi.mocked(applyStudentDecision).mockClear()
    vi.mocked(persistStudentAuditState).mockClear()
    vi.mocked(supportsAuditWorkspace).mockReturnValueOnce(true)
    vi.mocked(rememberedAuditWorkspace).mockResolvedValueOnce(handle)
    vi.mocked(ensureAuditWorkspacePermission).mockResolvedValueOnce(true)
    vi.mocked(loadAuditWorkspace).mockResolvedValueOnce(workspace)
    vi.mocked(loadWorkspaceStudents).mockResolvedValueOnce([student])
    vi.mocked(discoverAuditWorkspace).mockReturnValueOnce(new Promise(() => undefined))
    vi.mocked(applyStudentDecision).mockImplementation((_workspace, current, targetId, decision) => {
      current.state.decisions[targetId] = decision
    })
    vi.mocked(persistStudentAuditState).mockResolvedValue()
    const wrapper = mount(LeaderAuditView, { global: { stubs: { RouterView: DecisionProbe } } })
    await flushPromises()

    await wrapper.get('.linked-decision-probe').trigger('click')
    await flushPromises()

    expect(wrapper.get('.linked-decision-probe').text()).toBe('record:c1')
    expect(applyStudentDecision).toHaveBeenCalledTimes(2)
    expect(student.state.decisions['record:b1'].status).toBe('approved')
    expect(student.state.decisions['record:b2'].status).toBe('approved')
    expect(persistStudentAuditState).toHaveBeenCalledTimes(1)
  })
})
