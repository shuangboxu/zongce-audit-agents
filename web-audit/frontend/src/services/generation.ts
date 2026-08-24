import { downloadZip } from 'client-zip'
import { unzipSync } from 'fflate'
import type { FillProject } from '../types/assistant'
import { proofFile } from './proof-manager'
import { sha256File } from './local-project'

function cleanPart(value: string): string {
  return value.replace(/[<>:"/\\|?*\u0000-\u001f]/g, '').replace(/\s+/g, ' ').trim().slice(0, 80)
}

export function outputNames(project: FillProject): { table1: string; table2: string; archive: string } {
  const name = cleanPart(project.student.name) || '学生'
  const gradeMatch = cleanPart(project.student.grade).match(/20\d{2}\s*级/)
  const grade = gradeMatch ? gradeMatch[0].replace(/\s+/g, '') : cleanPart(project.student.grade)
  const id = cleanPart(project.student.student_id)
  return {
    table1: `${name}${grade}表1：北京理工大学睿信书院综合测评表.xlsx`,
    table2: `${name}${grade}表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx`,
    archive: `${name}${id ? `+${id}` : ''}.zip`,
  }
}

function abortError(): DOMException {
  return new DOMException('操作已取消。', 'AbortError')
}

function ensureActive(signal?: AbortSignal): void {
  if (signal?.aborted) throw abortError()
}

async function writeBlob(directory: FileSystemDirectoryHandle, name: string, blob: Blob, signal?: AbortSignal): Promise<void> {
  ensureActive(signal)
  const handle = await directory.getFileHandle(name, { create: true })
  const writable = await handle.createWritable()
  try {
    await writable.write(blob)
    ensureActive(signal)
    await writable.close()
  } catch (error) {
    try { await writable.abort() } catch { /* createWritable uses an atomic temporary file */ }
    throw error
  }
}

async function exists(directory: FileSystemDirectoryHandle, name: string): Promise<boolean> {
  try { await directory.getFileHandle(name); return true } catch { return false }
}

export async function generatedOutputsExist(directory: FileSystemDirectoryHandle, project: FillProject): Promise<boolean> {
  const names = outputNames(project)
  return await exists(directory, names.table1) || await exists(directory, names.table2) || await exists(directory, names.archive)
}

export async function saveServerWorkbooks(
  directory: FileSystemDirectoryHandle,
  project: FillProject,
  response: Response,
  signal?: AbortSignal,
  onProgress?: (percent: number) => void,
): Promise<{ table1: File; table2: File }> {
  ensureActive(signal)
  const names = outputNames(project)
  const members = unzipSync(new Uint8Array(await response.arrayBuffer()))
  const table1Key = Object.keys(members).find((name) => name.includes('表1：') && name.endsWith('.xlsx'))
  const table2Key = Object.keys(members).find((name) => name.includes('表2：') && name.endsWith('.xlsx'))
  if (!table1Key || !table2Key) throw new Error('服务器返回文件缺少表1或表2。')
  onProgress?.(45)
  await writeBlob(directory, names.table1, new Blob([members[table1Key]], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' }), signal)
  onProgress?.(55)
  await writeBlob(directory, names.table2, new Blob([members[table2Key]], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' }), signal)
  onProgress?.(65)
  return {
    table1: await (await directory.getFileHandle(names.table1)).getFile(),
    table2: await (await directory.getFileHandle(names.table2)).getFile(),
  }
}

export async function buildLocalArchive(
  directory: FileSystemDirectoryHandle,
  project: FillProject,
  workbooks: { table1: File; table2: File },
  allowOverwrite: boolean,
  signal?: AbortSignal,
  onProgress?: (percent: number) => void,
): Promise<{ archive: File; table1Hash: string; table2Hash: string; archiveHash: string; fileCount: number; totalBytes: number }> {
  ensureActive(signal)
  const names = outputNames(project)
  if (!allowOverwrite && await exists(directory, names.archive)) throw new Error('正式ZIP已存在，需要确认覆盖。')
  const inputs: Array<File | { name: string; input?: File }> = [
    { name: names.table1, input: workbooks.table1 },
    { name: names.table2, input: workbooks.table2 },
  ]
  if (project.appeal) {
    inputs.push({
      name: '申诉提交.zc.json',
      input: new File([JSON.stringify({
        schema_version: 1,
        package_kind: 'counselor_appeal_submission',
        appeal_id: project.appeal.appeal_id,
        source_revision_id: project.appeal.source_revision_id,
        student_key: project.appeal.student_key,
        target_record_ids: project.appeal.target_record_ids,
        student_id: project.student.student_id,
        term: project.student.term,
        submitted_at: new Date().toISOString(),
      }, null, 2)], '申诉提交.zc.json', { type: 'application/json' }),
    })
  }
  const seen = new Set<string>()
  let totalBytes = workbooks.table1.size + workbooks.table2.size
  const expectedProofs = Object.values(project.entries).flat().reduce((sum, entry) => sum + entry.proofs.length, 0)
  let collectedProofs = 0
  for (const category of Object.values(project.entries)) {
    for (const entry of category) {
      if (entry.excluded_from_scoring) continue
      for (const proof of entry.proofs) {
        if (seen.has(proof.name)) continue
        seen.add(proof.name)
        const file = await proofFile(directory, proof.name)
        ensureActive(signal)
        inputs.push({ name: `证明材料/${proof.name}`, input: file })
        totalBytes += file.size
        collectedProofs += 1
        onProgress?.(65 + Math.round((collectedProofs / Math.max(1, expectedProofs)) * 15))
      }
    }
  }
  if (!seen.size) inputs.push({ name: '证明材料/' })
  const archiveResponse = downloadZip(inputs)
  if (!archiveResponse.body) throw new Error('浏览器无法创建ZIP流。')
  const handle = await directory.getFileHandle(names.archive, { create: true })
  const writable = await handle.createWritable()
  await archiveResponse.body.pipeTo(writable, signal ? { signal } : undefined)
  onProgress?.(90)
  const archive = await handle.getFile()
  ensureActive(signal)
  const table1Hash = await sha256File(workbooks.table1)
  ensureActive(signal)
  const table2Hash = await sha256File(workbooks.table2)
  ensureActive(signal)
  const archiveHash = await sha256File(archive)
  onProgress?.(100)
  return {
    archive,
    table1Hash,
    table2Hash,
    archiveHash,
    fileCount: inputs.length,
    totalBytes,
  }
}

export async function downloadServerBundle(project: FillProject, response: Response): Promise<void> {
  const blob = await response.blob()
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = outputNames(project).archive
  link.click()
  URL.revokeObjectURL(link.href)
}
