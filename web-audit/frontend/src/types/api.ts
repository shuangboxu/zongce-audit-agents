export type ApiError = { code: string; message: string; details: Record<string, unknown> & { warnings?: string[]; can_continue?: boolean }; request_id: string }
export type Role = 'student' | 'leader' | 'counselor'

export type RepairEditor = {
  type: 'text' | 'select' | 'number' | 'date' | 'readonly'
  editable: boolean
  options?: string[]
  reason?: string
  integer?: boolean
  minimum?: string | null
  maximum?: string | null
}

export type RepairPreviewColumn = {
  column: string
  header: string
  value: string
  target: boolean
  span?: number
}

export type RepairIssue = {
  issue_id: string
  code: string
  sheet: string
  cell: string | null
  row: number | null
  column: string | null
  section: string
  field_key: string
  field_label: string
  message: string
  current_value: string
  editor: RepairEditor
  preview: { kind: 'row' | 'message'; header_row?: number | null; data_row?: number | null; columns: RepairPreviewColumn[] }
  status: 'pending' | 'skipped'
}

export type EventCatalogOption = {
  event_id: string
  canonical_name: string
  display_name: string
  classification: 'b_event' | 'c3' | 'no_credit'
  allowed_b1_types: string[]
  expected_b2_level: string | null
  level_policy: 'explicit' | 'proof_required' | 'unknown'
  department: string
  note: string
  source_sheets: string[]
  conditional_type: boolean
  score?: number
  confidence?: 'high' | 'medium' | 'low' | 'none'
}

export type EventLocation = {
  section: string
  row: number
  cell: string
  original_title?: string
  suggested_name?: string
  name_qualifier?: string
  preserve_original_name?: boolean
  preview: RepairIssue['preview']
}

export type EventNormalizationItem = {
  event_item_id: string
  original_title: string
  pairing_status: 'paired' | 'possible_pair' | 'b1_only' | 'b2_only'
  pairing_id: string
  distinct_titles: string[]
  locations: EventLocation[]
  record_counts?: {
    b1: number
    b2: number
    total: number
    allows_multiple: boolean
  }
  b1_link_candidates?: Array<{
    event_item_id: string
    title: string
    locations: Array<{ section: string; row: number }>
  }>
  recommended: EventCatalogOption | null
  alternatives: EventCatalogOption[]
  catalog_version: string
}

export type C3ConversionField = {
  key: 'name' | 'date' | 'participation_score' | 'award' | 'proof'
  label: string
  cell: string
  value: string
  editor: RepairEditor
}

export type C3Conversion = {
  available: boolean
  reason?: string
  target_row?: number
  target_mode?: 'empty' | 'existing'
  fields?: C3ConversionField[]
}

export type B1ParticipationField = {
  key: 'name' | 'date' | 'contest_type' | 'completion' | 'proof'
  label: string
  cell: string
  value: string
  editor: RepairEditor
}

export type B1Participation = {
  available: boolean
  reason?: string
  target_row?: number
  fields?: B1ParticipationField[]
}

export type EventConsistencyIssue = {
  issue_id: string
  event_item_id: string
  event_id: string
  event_name: string
  section: string
  row: number
  cell: string
  field: 'b1_type' | 'b2_level'
  field_label: string
  current_value: string
  expected_values: string[]
  expected_labels: string[]
  editor: RepairEditor
  preview: RepairIssue['preview']
}

export type RepairSession = {
  session_id: string
  status: 'repair_fields' | 'normalize_event_names' | 'review_event_fields' | 'ready_to_finalize' | 'ready'
  issues: RepairIssue[]
  counts: { total: number; pending: number; skipped: number; fixed: number }
  event_workflow: {
    available: boolean
    skipped: boolean
    catalog_version: string | null
    current: EventNormalizationItem | null
    counts: { total: number; processed: number; pending: number }
  }
  consistency: {
    current: EventConsistencyIssue | null
    counts: { total: number; processed: number; pending: number }
  }
  workbook_changed: boolean
  can_undo: boolean
  expires_in_seconds: number
  downloads: { table1: string; table2: string; all: string } | null
}
