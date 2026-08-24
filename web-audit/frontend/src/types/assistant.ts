export type FieldType = 'text' | 'month' | 'select' | 'number'

export interface AssistantOption {
  value: string
  score?: number
  coefficient?: number
  participation_coefficient?: number
  award_coefficient?: number
  maximum_score?: number
}

export interface AssistantField {
  key: string
  label: string
  type: FieldType
  column: number
  required?: boolean
  maximum_length?: number
  minimum?: number
  maximum?: number
  step?: number
  event_name?: boolean
  options?: Array<string | AssistantOption>
}

export interface AssistantCategory {
  key: CategoryKey
  label: string
  short_label: string
  start_row: number
  capacity: number
  score_cap: number
  fields: AssistantField[]
}

export interface AssistantProfileField {
  label: string
  type: 'text' | 'select'
  required?: boolean
  maximum_length?: number
  options?: string[]
}

export type CategoryKey = 'b1' | 'b2' | 'academic' | 'c1' | 'c2' | 'c3' | 'c4'

export interface AssistantSchema {
  schema_version: number
  template_version: string
  rule_version: string
  project_filename: string
  proof_directory: string
  supported_browsers: string[]
  profile_fields?: Record<keyof ProjectStudent, AssistantProfileField>
  profile_rules?: {
    source: string
    items: Array<{ class_name: string; advisor: string; major: string; term: string }>
    class_names: string[]
    advisors: string[]
    majors?: string[]
  }
  categories: AssistantCategory[]
}

export interface ProjectStudent {
  term: string
  name: string
  student_id: string
  grade: string
  class_name: string
  major: string
  advisor: string
}

export interface ProofReference {
  name: string
  type: string
  size: number
  sha256: string
  original_name?: string
  marking?: {
    method: 'ocr' | 'document_text' | 'manual'
    target: 'name' | 'student_id' | 'manual'
    color: string
    box: [number, number, number, number]
    source_name?: string
    source_sha256?: string
  }
}

export interface ProofLocationCandidate {
  target: 'name' | 'student_id'
  box: [number, number, number, number]
  confidence?: number
  page?: number
  image_data_url?: string
}

export interface ProofLocationResult {
  method: 'ocr' | 'document_text'
  candidates: ProofLocationCandidate[]
  retention: 'deleted'
  width?: number
  height?: number
  text_layer?: boolean
  page_count?: number
  ocr_available?: boolean
  ocr_max_pages?: number
}

export interface ProofOcrJob {
  job_id: string
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'
  created_at: string
  expires_at?: string | null
  processed_pages: number
  total_pages: number
  queue_position?: number
  candidates?: ProofLocationCandidate[]
  message?: string
  code?: string
  retention: 'temporary'
  status_url?: string
}

export interface ProjectEntry {
  id: string
  values: Record<string, string | number | null>
  proofs: ProofReference[]
  catalog_event_id: string
  catalog_event_name?: string
  event_match_status?: 'matched' | 'unlisted' | ''
  unlisted_event_acknowledged?: boolean
  b1_resolution?: 'create' | 'linked' | 'previous_year' | 'keep' | ''
  linked_b1_id?: string
  reuse_linked_b1_proofs?: boolean
  linked_proofs_initialized?: boolean
  excluded_from_scoring?: boolean
  validation_status?: 'draft' | 'needs_attention' | 'ready'
  catalog_review?: {
    source_name: string
    decision: 'normalized_c3' | 'kept_c3' | 'moved_to_b1' | 'moved_to_b1_b2'
    event_id: string
    event_name: string
    classification: CatalogEvent['classification']
    decided_at: string
  }
}

export interface FillProject {
  schema_version: number
  app_version: string
  project_id: string
  created_at: string
  updated_at: string
  template_version: string
  template_hashes: Record<string, string>
  rule_version: string
  catalog_version: string
  student: ProjectStudent
  entries: Record<CategoryKey, ProjectEntry[]>
  template_selection?: ProjectTemplateSelection
  custom_templates?: Partial<Record<'table1' | 'table2', { name: string; local_name?: string; sha256: string; selected_at: string }>>
  generation?: {
    generated_at: string
    table1_sha256: string
    table2_sha256: string
    archive_sha256: string
  }
  appeal?: {
    schema_version: 1
    appeal_id: string
    source_revision_id: string
    student_key: string
    target_record_ids: string[]
    issued_at: string
  }
  checksum?: string
}

export interface CatalogEvent {
  event_id: string
  canonical_name: string
  display_name: string
  classification: 'b_event' | 'c3' | 'no_credit'
  allowed_b1_types: string[]
  expected_b2_level: string | null
  level_policy: string
  department: string
  note: string
  source_sheets: string[]
  score?: number
}

export interface AssistantManifest {
  template_version: string
  schema_version: number
  rule_version: string
  files: Record<string, { name: string; sha256: string }>
  attachments?: Record<string, { name: string; path: string; sha256: string }>
  endpoints?: Record<string, string>
  processing: { storage: string; server: string; retention: string; third_party_transfer: boolean }
}

export interface ValidationProblem {
  path: string
  message: string
}

export type WorkspaceMode = 'folder' | 'fallback'

// Keep this aligned with backend/app/services/assistant_service.py.
// A parser bump forces local audit snapshots to be rebuilt without changing source files.
export const CURRENT_AUDIT_PARSER_VERSION = 5

export interface AuditResult {
  index: number
  status: 'ok' | 'needs_review' | 'invalid'
  issues: string[]
  counts?: { table1: number; table2: number; proofs: number }
  student?: Partial<ProjectStudent>
  categories?: Record<string, { detail: string; total: number }>
  items?: AuditItem[]
  proof_files?: string[]
  source_kind?: 'assistant_standard' | 'ordinary'
  source_version?: string
  audit_parser_version?: number
  template_version?: string
  file_fingerprints?: Record<string, string>
  submission_fingerprint?: string
}

export interface AuditItem {
  record_id: string
  source_confidence: 'standard' | 'position' | 'inferred' | 'manual'
  fingerprint?: string
  category: string
  category_key: CategoryKey
  category_label: string
  index: number
  proof_prefix: string
  proof_status: string
  fields: Array<{ key: string; label: string; value: string }>
  proof_files: string[]
  event_reference?: {
    status: 'matched' | 'unlisted'
    catalog_event_id?: string
    catalog_event_name: string
    written_name: string
    catalog_version: string
    record_number?: string
    link_group_id?: string
    linked_b1_record?: string
    linked_b2_records?: string
    participation_resolution?: string
    association_source?: '助手标准批注' | '普通表格唯一推断' | ''
    catalog_note?: string
    allowed_b1_types?: string[]
    expected_b2_level?: string | null
    level_policy?: 'explicit' | 'proof_required' | 'unknown'
    guidance_catalog_version?: string
  } | null
}

export interface TemplateValidationResult {
  compatible: boolean
  kind: 'table1' | 'table2'
  sha256: string
  mapping: {
    worksheet: string
    categories?: Array<{ key: CategoryKey; label: string; start_row: number; end_row: number; capacity: number }>
    first_data_row?: number
    data_columns?: number
    formula_cells: number
    merged_ranges?: number
    data_validations?: number
    defined_names?: number
    required_headers?: string[]
    profile?: { terms: string[]; grades: string[]; source_cells: { term: string; grade: string } }
  }
}

export interface ProjectTemplateSelection {
  source: 'default' | 'custom'
  confirmed_at: string
  terms: string[]
  grades: string[]
  class_names: string[]
  majors: string[]
  advisors: string[]
  profile_rules: Array<{ class_name: string; advisor: string; major: string; term: string }>
}

export interface TemplateSetInspection {
  compatible: boolean
  retention: 'deleted'
  templates: {
    table1: { sha256: string; mapping: TemplateValidationResult['mapping'] }
    table2: { sha256: string; mapping: TemplateValidationResult['mapping'] }
  }
  profile: {
    terms: string[]
    grades: string[]
    source_cells: { term: string; grade: string }
    class_names: string[]
    majors: string[]
    advisors: string[]
    profile_rules: ProjectTemplateSelection['profile_rules']
  }
}
