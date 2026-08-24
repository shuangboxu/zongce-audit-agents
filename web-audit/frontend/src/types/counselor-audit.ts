import type { AuditResult, CategoryKey } from './assistant'

export type CounselorAdjudicationAction = 'accept' | 'amend' | 'exclude' | 'return_for_appeal'
export type CounselorAppealPolicy = 'allowed' | 'denied'
export type CounselorAdjudicationStatus = 'final' | 'awaiting_appeal' | 'superseded' | 'conflicted'

export interface CounselorFieldPatch {
  field_key: string
  label: string
  before: string
  after: string
}

export interface CounselorAdjudication {
  schema_version: 1
  adjudication_id: string
  command_id: string
  student_key: string
  source_revision_id: string
  source_record_id: string
  source_record_hash: string
  action: CounselorAdjudicationAction
  field_patches: CounselorFieldPatch[]
  target_category_key?: CategoryKey
  reason: string
  internal_note?: string
  appeal_policy?: CounselorAppealPolicy
  status: CounselorAdjudicationStatus
  created_at: string
  updated_at: string
  actor_id: string
  actor_role: 'counselor'
  visibility: 'student' | 'internal'
}

export interface CounselorEffectiveResult {
  result: AuditResult
  item_scores: Record<string, number>
  original_item_scores: Record<string, number>
  excluded_record_ids: string[]
  amended_record_ids: string[]
  awaiting_appeal_record_ids: string[]
  b_total: number
  c_total: number
}

export type CounselorStudentStatus = 'pending' | 'in_progress' | 'awaiting_appeal' | 'appeal_resubmitted' | 'closed' | 'invalid'
export type CounselorClassStatus = 'pending' | 'in_progress' | 'awaiting_appeal' | 'publishable' | 'invalid'
export type CounselorPublicationSort = 'keep' | 'name_pinyin' | 'student_id' | 'class_name' | 'major' | 'b_total' | 'c_total'

export interface CounselorStudentRevision {
  schema_version: 1
  revision_id: string
  parent_revision_id?: string
  class_key: string
  student_key: string
  tree_fingerprint: string
  created_at: string
  result: AuditResult
  file_manifest: Array<{ path: string; sha256: string; size: number }>
}

export interface CounselorStudentState {
  schema_version: 1
  student_key: string
  class_key: string
  current_revision_id: string
  revision_ids: string[]
  adjudication_ids: string[]
  status: CounselorStudentStatus
  updated_at: string
}

export interface CounselorClassState {
  schema_version: 1
  class_key: string
  directory_name: string
  class_name: string
  grade: string
  term: string
  advisor: string
  current_package_revision_id: string
  package_revision_ids: string[]
  student_keys: string[]
  status: CounselorClassStatus
  source_kind: 'standard' | 'legacy_inferred'
  updated_at: string
}

export interface CounselorPackageRevision {
  schema_version: 1
  revision_id: string
  parent_revision_id?: string
  package_id: string
  class_key: string
  directory_name: string
  tree_fingerprint: string
  created_at: string
  student_revision_ids: Record<string, string>
  table2_object?: { sha256: string; size: number; name: string }
  audit_parser_version?: number
  source_kind: 'standard' | 'legacy_inferred'
}

export interface CounselorStudentSubmission {
  directory_name: string
  archive: File
  members: Record<string, Uint8Array>
  tree_fingerprint: string
}

export interface CounselorDiscoveredClass {
  directory_name: string
  package_id: string
  class_name: string
  grade: string
  term: string
  advisor: string
  source_kind: 'standard' | 'legacy_inferred'
  tree_fingerprint: string
  students: CounselorStudentSubmission[]
  table2?: File
  source_archive?: File
}

export interface CounselorWorkspaceState {
  schema_version: 1
  workspace_id: string
  counselor_name: string
  revision: number
  created_at: string
  updated_at: string
  classes: Record<string, CounselorClassState>
  students: Record<string, CounselorStudentState>
  adjudications: Record<string, CounselorAdjudication>
  command_ids: string[]
}

export interface CounselorAuditEvent {
  schema_version: 1
  event_id: string
  subject_type: 'workspace' | 'class' | 'student' | 'record' | 'appeal' | 'publication'
  subject_id: string
  action: string
  previous_status?: string
  next_status?: string
  actor_id: string
  actor_role: 'counselor' | 'student' | 'leader' | 'system'
  reason?: string
  source_revision_id?: string
  created_at: string
}

export interface CounselorLoadedStudent {
  state: CounselorStudentState
  revision: CounselorStudentRevision
  adjudications: CounselorAdjudication[]
}

export interface CounselorPublicationSnapshot {
  schema_version: 1
  snapshot_id: string
  class_keys: string[]
  student_revision_ids: string[]
  adjudication_ids: string[]
  rule_version: string
  sort_by?: CounselorPublicationSort
  file_sha256: string
  file_size: number
  created_at: string
}
