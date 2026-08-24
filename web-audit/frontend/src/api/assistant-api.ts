import type { AssistantManifest, AssistantSchema, AuditResult, CatalogEvent, FillProject, ProofLocationResult, ProofOcrJob, TemplateSetInspection, TemplateValidationResult } from '../types/assistant'

const API_ROOT = '/api/v1/assistant'

async function apiJson<T>(response: Response): Promise<T> {
  const payload = await response.json().catch(() => null) as { message?: string } | null
  if (!response.ok) throw new Error(payload?.message || `请求失败（${response.status}）`)
  return payload as T
}

export async function loadAssistantBootstrap(): Promise<{
  manifest: AssistantManifest
  schema: AssistantSchema
  events: CatalogEvent[]
  catalogVersion: string
}> {
  const [manifestResponse, schemaResponse, eventsResponse] = await Promise.all([
    fetch(`${API_ROOT}/manifest`),
    fetch(`${API_ROOT}/schema`),
    fetch(`${API_ROOT}/events?limit=5000`),
  ])
  const manifest = await apiJson<AssistantManifest>(manifestResponse)
  const schema = await apiJson<AssistantSchema>(schemaResponse)
  const events = await apiJson<{ version: string; events: CatalogEvent[] }>(eventsResponse)
  return { manifest, schema, events: events.events, catalogVersion: events.version }
}

export async function generateAssistantFiles(
  project: FillProject,
  templates: { table1?: File | null; table2?: File | null },
  previewScores: Record<string, number>,
  signal?: AbortSignal,
): Promise<Response> {
  const form = new FormData()
  form.append('project', JSON.stringify({ ...project, preview_scores: previewScores }))
  if (templates.table1) form.append('table1_template', templates.table1)
  if (templates.table2) form.append('table2_template', templates.table2)
  const response = await fetch(`${API_ROOT}/generate`, { method: 'POST', body: form, signal })
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { message?: string; details?: { issues?: Array<{ message: string }> } } | null
    const detail = payload?.details?.issues?.map((item) => item.message).join('；')
    throw new Error(detail || payload?.message || `生成失败（${response.status}）`)
  }
  return response
}

export async function validateTemplate(kind: 'table1' | 'table2', file: File): Promise<TemplateValidationResult> {
  const form = new FormData()
  form.append('kind', kind)
  form.append('template_file', file)
  return apiJson(await fetch(`${API_ROOT}/templates/validate`, { method: 'POST', body: form }))
}

export async function inspectTemplateSet(table1: File, table2: File): Promise<TemplateSetInspection> {
  const form = new FormData()
  form.append('table1_template', table1)
  form.append('table2_template', table2)
  return apiJson(await fetch(`${API_ROOT}/templates/inspect-set`, { method: 'POST', body: form }))
}

export async function auditArchives(
  files: File[], signal?: AbortSignal, scope: 'student' | 'counselor' = 'student', classTable2?: File,
): Promise<{
  contract_version: number
  results: AuditResult[]
  summary: { total: number; ok: number; needs_review: number; invalid: number }
  retention: string
}> {
  const form = new FormData()
  files.forEach((file) => form.append('archives', file))
  form.append('scope', scope)
  if (classTable2) form.append('class_table2', classTable2)
  const payload = await apiJson<{
    contract_version: number
    results: AuditResult[]
    summary: { total: number; ok: number; needs_review: number; invalid: number }
    retention: string
  }>(await fetch(`${API_ROOT}/audit`, { method: 'POST', body: form, signal }))
  if (payload.contract_version !== 2) {
    throw new Error('审核服务版本与前端不一致，请重启本地后端后刷新工作区。现有学生文件不会被修改。')
  }
  return payload
}

function proofLocationForm(file: File, name: string, studentId: string): FormData {
  const form = new FormData()
  form.append('proof_file', file)
  form.append('name', name)
  form.append('student_id', studentId)
  return form
}

export async function locateProofImage(file: File, name: string, studentId: string): Promise<ProofLocationResult> {
  return apiJson(await fetch(`${API_ROOT}/proofs/locate-image`, {
    method: 'POST', body: proofLocationForm(file, name, studentId),
  }))
}

export async function analyzeProofDocument(file: File, name: string, studentId: string): Promise<ProofLocationResult> {
  return apiJson(await fetch(`${API_ROOT}/proofs/analyze-document`, {
    method: 'POST', body: proofLocationForm(file, name, studentId),
  }))
}

export async function enqueueProofDocumentOcr(
  file: File,
  name: string,
  studentId: string,
  startPage: number,
  pageCount: number,
): Promise<ProofOcrJob> {
  const form = proofLocationForm(file, name, studentId)
  form.append('start_page', String(startPage))
  form.append('page_count', String(pageCount))
  return apiJson(await fetch(`${API_ROOT}/proofs/ocr-document`, { method: 'POST', body: form }))
}

export async function getProofDocumentOcr(jobId: string): Promise<ProofOcrJob> {
  return apiJson(await fetch(`${API_ROOT}/proofs/ocr-jobs/${jobId}`))
}

export async function cancelProofDocumentOcr(jobId: string): Promise<ProofOcrJob> {
  return apiJson(await fetch(`${API_ROOT}/proofs/ocr-jobs/${jobId}`, { method: 'DELETE' }))
}
