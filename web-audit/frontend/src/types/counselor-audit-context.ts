import type { ComputedRef, InjectionKey, Ref } from 'vue'
import type { AssistantSchema, AuditItem } from './assistant'
import type {
  CounselorAdjudication, CounselorClassState, CounselorEffectiveResult, CounselorLoadedStudent, CounselorPublicationSort, CounselorWorkspaceState,
} from './counselor-audit'

export interface CounselorDecisionInput {
  action: CounselorAdjudication['action']
  reason: string
  appeal_policy?: CounselorAdjudication['appeal_policy']
  field_patches?: CounselorAdjudication['field_patches']
  target_category_key?: CounselorAdjudication['target_category_key']
}

export interface CounselorAuditContext {
  directory: Ref<FileSystemDirectoryHandle | null>
  workspace: Ref<CounselorWorkspaceState | null>
  schema: Ref<AssistantSchema | null>
  students: Ref<CounselorLoadedStudent[]>
  busy: Ref<boolean>
  message: Ref<string>
  progress: Ref<{ active: boolean; detail: string; current: number; total: number }>
  emptyDirectories: Ref<string[]>
  importFailures: Ref<Array<{ name: string; message: string }>>
  sidebarOpen: Ref<boolean>
  search: Ref<string>
  statusFilter: Ref<string>
  publicationSort: Ref<CounselorPublicationSort>
  selectedClassKey: Ref<string>
  selectedStudentKey: Ref<string>
  selectedRecordId: Ref<string>
  classes: ComputedRef<CounselorClassState[]>
  selectedClass: ComputedRef<CounselorClassState | null>
  classStudents: ComputedRef<CounselorLoadedStudent[]>
  selectedStudent: ComputedRef<CounselorLoadedStudent | null>
  selectedRecord: ComputedRef<AuditItem | null>
  selectedIsProfile: ComputedRef<boolean>
  effectiveResult: (student: CounselorLoadedStudent) => CounselorEffectiveResult | null
  recordStatus: (student: CounselorLoadedStudent, recordId: string) => string
  openWorkspace: (handle: FileSystemDirectoryHandle, requestPermission?: boolean) => Promise<void>
  chooseWorkspace: () => Promise<void>
  exitWorkspace: () => Promise<void>
  refreshWorkspace: () => Promise<void>
  cancelRefresh: () => void
  selectClass: (classKey: string) => void
  selectStudent: (studentKey: string) => void
  selectRecord: (recordId: string) => void
  resolveProof: (student: CounselorLoadedStudent, path: string) => Promise<File>
  adjudicate: (student: CounselorLoadedStudent, item: AuditItem, input: CounselorDecisionInput) => Promise<void>
  adjudicateGroup: (student: CounselorLoadedStudent, items: AuditItem[], input: CounselorDecisionInput) => Promise<void>
  adjudicateProfile: (student: CounselorLoadedStudent, input: CounselorDecisionInput) => Promise<void>
  revokeAdjudication: (student: CounselorLoadedStudent, recordId: string) => Promise<void>
  exportPublication: (classKeys?: string[]) => Promise<void>
  replaceClassArchive: (classKey: string, archive: File) => Promise<void>
  exportAppealFeedback: (student: CounselorLoadedStudent) => Promise<void>
  importAppealArchive: (archive: File) => Promise<void>
}

export const counselorAuditContextKey: InjectionKey<CounselorAuditContext> = Symbol('counselor-audit-context')
