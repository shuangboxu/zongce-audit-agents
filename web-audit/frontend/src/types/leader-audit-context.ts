import type { ComputedRef, InjectionKey, Ref } from 'vue'
import type {
  AuditReviewGroup, AuditReviewTarget, AuditStudentOverviewStatus, AuditStudentStatus, AuditSubmissionRevision, AuditWorkspaceConflict,
  AuditWorkspaceState, AuditWorkspaceStudent, RecordAuditDecision,
} from './audit-workspace'

export interface AuditInclusionRow {
  student: AuditWorkspaceStudent
  included: boolean
  reasons: string[]
}

export interface AuditTargetDecision {
  targetId: string
  decision: RecordAuditDecision
}

export interface LeaderAuditContext {
  directory: Ref<FileSystemDirectoryHandle | null>
  workspace: Ref<AuditWorkspaceState | null>
  students: Ref<AuditWorkspaceStudent[]>
  selectedKey: Ref<string>
  selectedTargetIndex: Ref<number>
  busy: Ref<boolean>
  message: Ref<string>
  search: Ref<string>
  statusFilter: Ref<'all' | AuditStudentOverviewStatus>
  deleteImportedZip: Ref<boolean>
  forceIncludeIncomplete: Ref<boolean>
  workspaceIssues: Ref<string[]>
  summarySort: Ref<AuditWorkspaceState['summary_sort']>
  previousRevision: Ref<AuditSubmissionRevision | null>
  statusLabels: Record<AuditStudentStatus, string>
  overviewStatusLabels: Record<AuditStudentOverviewStatus, string>
  overviewStatus: (student: AuditWorkspaceStudent) => AuditStudentOverviewStatus
  filteredStudents: ComputedRef<AuditWorkspaceStudent[]>
  selected: ComputedRef<AuditWorkspaceStudent | null>
  targets: ComputedRef<AuditReviewTarget[]>
  targetGroups: ComputedRef<AuditReviewGroup[]>
  selectedTarget: ComputedRef<AuditReviewTarget | null>
  selectedGroup: ComputedRef<AuditReviewGroup | null>
  selectedDecision: ComputedRef<RecordAuditDecision | undefined>
  stats: ComputedRef<Record<AuditStudentOverviewStatus, number>>
  selectedChangeCounts: ComputedRef<{ modified: number; added: number; removed: number }>
  openConflicts: ComputedRef<AuditWorkspaceConflict[]>
  inclusionRows: ComputedRef<AuditInclusionRow[]>
  decisionLabel: (status?: RecordAuditDecision['status']) => string
  identityValue: (conflictId: string, key: 'name' | 'student_id') => string
  updateIdentity: (conflictId: string, key: 'name' | 'student_id', event: Event) => void
  matchCandidateValue: (currentRecordId: string, candidates: string[]) => string
  updateMatchCandidate: (currentRecordId: string, event: Event) => void
  previousRecordTitle: (recordId: string) => string
  refreshWorkspace: () => Promise<void>
  selectStudent: (studentKey: string) => Promise<void>
  resolveProof: (name: string, previous: boolean) => Promise<File>
  decide: (decision: RecordAuditDecision) => Promise<string | null>
  decideMany: (decisions: AuditTargetDecision[]) => Promise<string | null>
  resolveMatch: (currentRecordId: string, candidates: string[]) => Promise<void>
  dismissConflict: (conflict: AuditWorkspaceConflict) => Promise<void>
  applyConflictIdentity: (conflict: AuditWorkspaceConflict) => Promise<void>
  cleanupTransactions: () => Promise<void>
  restoreSelected: () => Promise<void>
  replaceStudent: (student: AuditWorkspaceStudent, event: Event) => Promise<void>
  removeStudent: (student: AuditWorkspaceStudent) => Promise<void>
  mergeApprovedTable2: () => Promise<void>
  exportCounselorPackage: () => Promise<void>
  exportInclusionReport: () => void
  exportFeedback: () => void
  exportAuditJson: () => void
}

export const leaderAuditContextKey: InjectionKey<LeaderAuditContext> = Symbol('leader-audit-context')
