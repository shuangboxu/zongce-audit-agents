import { downloadZip } from 'client-zip'
import type { AssistantSchema, AuditItem, FillProject, ProjectEntry } from '../types/assistant'
import type { CounselorLoadedStudent } from '../types/counselor-audit'
import { COUNSELOR_PROFILE_RECORD_ID } from './counselor-adjudication'

export interface CounselorAppealSubmissionManifest {
  schema_version: 1
  package_kind: 'counselor_appeal_submission'
  appeal_id: string
  source_revision_id: string
  student_key: string
  target_record_ids: string[]
  student_id: string
  term: string
  submitted_at: string
}

function download(blob: Blob, name: string) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = name
  link.click()
  URL.revokeObjectURL(link.href)
}

function projectEntry(student: CounselorLoadedStudent, item: AuditItem): ProjectEntry {
  const manifest = new Map(student.revision.file_manifest.map((file) => [file.path, file]))
  const reference = item.event_reference
  return {
    id: item.record_id,
    values: Object.fromEntries(item.fields.map((field) => [field.key, field.value])),
    proofs: item.proof_files.map((path) => {
      const file = manifest.get(path)
      return {
        name: path.replace(/^证明材料\//, ''), type: '', size: file?.size || 0,
        sha256: file?.sha256 || student.revision.result.file_fingerprints?.[path] || '',
      }
    }),
    catalog_event_id: reference?.catalog_event_id || '',
    catalog_event_name: reference?.catalog_event_name || '',
    event_match_status: reference?.status || '',
    unlisted_event_acknowledged: reference?.status !== 'matched',
  }
}

export async function exportCounselorAppealFeedback(
  student: CounselorLoadedStudent,
  schema: AssistantSchema,
  resolveProof: (student: CounselorLoadedStudent, path: string) => Promise<File>,
): Promise<void> {
  const targetRecordIds = (student.revision.result.items || [])
    .filter((item) => student.adjudications.some((decision) => decision.source_record_id === item.record_id && decision.status === 'awaiting_appeal'))
    .map((item) => item.record_id)
  if (student.adjudications.some((decision) => decision.source_record_id === COUNSELOR_PROFILE_RECORD_ID && decision.status === 'awaiting_appeal')) {
    targetRecordIds.unshift(COUNSELOR_PROFILE_RECORD_ID)
  }
  if (!targetRecordIds.length) throw new Error('该学生当前没有允许申诉的裁决。')
  const appealId = crypto.randomUUID()
  const entries = Object.fromEntries(schema.categories.map((category) => [
    category.key,
    (student.revision.result.items || []).filter((item) => item.category_key === category.key).map((item) => projectEntry(student, item)),
  ])) as FillProject['entries']
  const now = new Date().toISOString()
  const project: FillProject = {
    schema_version: schema.schema_version, app_version: '0.2.0', project_id: crypto.randomUUID(), created_at: now, updated_at: now,
    template_version: schema.template_version, template_hashes: {}, rule_version: schema.rule_version, catalog_version: '',
    student: {
      term: student.revision.result.student?.term || '', name: student.revision.result.student?.name || '',
      student_id: student.revision.result.student?.student_id || '', grade: student.revision.result.student?.grade || '',
      class_name: student.revision.result.student?.class_name || '', major: student.revision.result.student?.major || '',
      advisor: student.revision.result.student?.advisor || '',
    },
    entries,
    appeal: { schema_version: 1, appeal_id: appealId, source_revision_id: student.revision.revision_id, student_key: student.state.student_key, target_record_ids: targetRecordIds, issued_at: now },
  }
  const feedback = {
    schema_version: 1, package_kind: 'counselor_appeal_feedback', appeal_id: appealId,
    source_revision_id: student.revision.revision_id, student_key: student.state.student_key,
    target_record_ids: targetRecordIds, issued_at: now,
    decisions: student.adjudications.filter((decision) => targetRecordIds.includes(decision.source_record_id) && decision.status === 'awaiting_appeal'),
  }
  const inputs: Array<{ name: string; input: Blob }> = [
    { name: schema.project_filename, input: new Blob([JSON.stringify(project, null, 2)], { type: 'application/json' }) },
    { name: '申诉反馈.zc.json', input: new Blob([JSON.stringify(feedback, null, 2)], { type: 'application/json' }) },
  ]
  const seen = new Set<string>()
  for (const item of student.revision.result.items || []) {
    for (const path of item.proof_files || []) {
      if (seen.has(path)) continue
      seen.add(path)
      inputs.push({ name: path, input: await resolveProof(student, path) })
    }
  }
  if (!seen.size) inputs.push({ name: '证明材料/', input: new Blob([]) })
  const archive = downloadZip(inputs)
  const name = student.revision.result.student?.name || '学生'
  const id = student.revision.result.student?.student_id || ''
  download(new Blob([await archive.arrayBuffer()], { type: 'application/zip' }), `${name}+${id}+申诉修改项目.zip`)
}

export function parseCounselorAppealManifest(members: Record<string, Uint8Array>): CounselorAppealSubmissionManifest {
  const key = Object.keys(members).find((name) => name === '申诉提交.zc.json' || name.endsWith('/申诉提交.zc.json'))
  if (!key) throw new Error('所选 ZIP 不是填写助手生成的申诉提交包。')
  try {
    const value = JSON.parse(new TextDecoder().decode(members[key])) as CounselorAppealSubmissionManifest
    if (value.schema_version !== 1 || value.package_kind !== 'counselor_appeal_submission' || !value.appeal_id || !value.student_key) throw new Error()
    return value
  } catch {
    throw new Error('申诉提交标识损坏或版本不受支持。')
  }
}
