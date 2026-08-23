import type { AuditItem, AuditResult, ProjectStudent } from './assistant'

export type AuditStudentStatus = 'pending' | 'in_progress' | 'returned' | 'resubmitted' | 'approved' | 'invalid'
export type AuditStudentOverviewStatus = 'pending' | 'returned' | 'approved'
export type AuditDecisionStatus = 'pending' | 'approved' | 'rejected'
export type AuditReasonCode = 'field' | 'event' | 'score' | 'proof_missing' | 'proof_unclear' | 'proof_mismatch' | 'duplicate' | 'other'

export interface RecordAuditDecision {
  status: AuditDecisionStatus
  reason_code?: AuditReasonCode
  target?: string
  note: string
  reviewed_at?: string
  revision_id: string
  revision_state?: 'unchanged' | 'changed' | 'addressed' | 'unaddressed' | 'added' | 'removed'
}

export type AuditChangeKind = 'profile_changed' | 'system_changed' | 'record_added' | 'record_removed' | 'record_modified' | 'record_matched'

export interface AuditRevisionChange {
  kind: AuditChangeKind
  record_id: string
  previous_record_id?: string
  category_key?: string
  summary: string
  changed_fields: string[]
  proof_added: string[]
  proof_removed: string[]
  previous_item?: AuditItem
  current_item?: AuditItem
}

export interface AuditSubmissionRevision {
  schema_version: 1
  revision_id: string
  parent_revision_id?: string
  created_at: string
  directory_name: string
  archive_name: string
  tree_fingerprint: string
  result: AuditResult
  changes: AuditRevisionChange[]
  file_manifest: Array<{ path: string; sha256: string; size: number }>
  match_conflicts: Array<{ current_record_id: string; candidate_record_ids: string[] }>
}

export interface AuditStudentState {
  student_key: string
  canonical_name: string
  directory_name: string
  current_revision_id: string
  revision_ids: string[]
  status: AuditStudentStatus
  decisions: Record<string, RecordAuditDecision>
  proof_links: Record<string, string[]>
  last_approved_revision_id?: string
  updated_at: string
}

export type AuditConflictKind = 'identity' | 'duplicate' | 'import' | 'integrity' | 'ambiguous_match'

export interface AuditWorkspaceConflict {
  id: string
  kind: AuditConflictKind
  title: string
  detail: string
  source_name?: string
  student_key?: string
  status: 'open' | 'resolved'
  created_at: string
  resolved_at?: string
}

export interface AuditWorkspaceState {
  schema_version: 1
  workspace_id: string
  created_at: string
  updated_at: string
  expected_term: string
  expected_class_name: string
  expected_template_version: string
  summary_sort: 'keep' | 'name_pinyin' | 'student_id' | 'class_name' | 'major' | 'b_total' | 'c_total'
  students: Record<string, AuditStudentState>
  conflicts: AuditWorkspaceConflict[]
  checksum?: string
}

export interface AuditWorkspaceStudent {
  state: AuditStudentState
  revision: AuditSubmissionRevision
}

export interface AuditReviewTarget {
  id: string
  kind: 'profile' | 'system' | 'record' | 'removed'
  label: string
  title: string
  item?: AuditItem
  previous_item?: AuditItem
  student?: Partial<ProjectStudent>
  issues?: string[]
  change?: AuditRevisionChange
}

export interface AuditReviewGroup {
  id: string
  label: string
  title: string
  targets: AuditReviewTarget[]
  linked: boolean
}

export interface AuditDirectorySubmission {
  directory_name: string
  archive: File
  members: Record<string, Uint8Array>
  tree_fingerprint: string
  transaction_name?: string
  source_archive_name?: string
  delete_source_archive?: boolean
}

export interface AuditWorkspaceDiscovery {
  submissions: AuditDirectorySubmission[]
  archives: File[]
  ignored: string[]
}
