import { downloadZip } from 'client-zip'
import { unzipSync } from 'fflate'
import type { AuditResult } from '../types/assistant'
import type {
  AuditDirectorySubmission, AuditStudentState, AuditSubmissionRevision, AuditWorkspaceDiscovery,
  AuditWorkspaceConflict, AuditWorkspaceState, AuditWorkspaceStudent, RecordAuditDecision,
} from '../types/audit-workspace'
import { ambiguousAuditMatches, diffAuditResults, inheritAuditDecisions, reviewTargets, studentAuditStatus } from './audit-diff'

const DATABASE_NAME = 'zongce-leader-audit'
const STORE_NAME = 'handles'
const LAST_HANDLE_KEY = 'last-audit-workspace'
const META_DIRECTORY = '.zc-audit'
const WORKSPACE_FILE = 'workspace.json'
const BACKUP_SUFFIX = '.bak'
const MAX_ZIP_BYTES = 80 * 1024 * 1024
const MAX_EXPANDED_BYTES = 640 * 1024 * 1024
const MAX_SINGLE_FILE_BYTES = 120 * 1024 * 1024
const MAX_FILES = 3000
const MAX_PATH_DEPTH = 12

type PermissionDirectoryHandle = FileSystemDirectoryHandle & {
  queryPermission(options: { mode: 'readwrite' }): Promise<PermissionState>
  requestPermission(options: { mode: 'readwrite' }): Promise<PermissionState>
}

type IterableDirectory = FileSystemDirectoryHandle & {
  values(): AsyncIterableIterator<FileSystemHandle>
}

function cloneJson<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DATABASE_NAME, 1)
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains(STORE_NAME)) request.result.createObjectStore(STORE_NAME)
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

export function supportsAuditWorkspace(): boolean {
  return typeof window.showDirectoryPicker === 'function' && typeof indexedDB !== 'undefined'
}

export async function rememberAuditWorkspace(handle: FileSystemDirectoryHandle): Promise<void> {
  const database = await openDatabase()
  await new Promise<void>((resolve, reject) => {
    const transaction = database.transaction(STORE_NAME, 'readwrite')
    transaction.objectStore(STORE_NAME).put(handle, LAST_HANDLE_KEY)
    transaction.oncomplete = () => resolve()
    transaction.onerror = () => reject(transaction.error)
  })
  database.close()
}

export async function rememberedAuditWorkspace(): Promise<FileSystemDirectoryHandle | null> {
  try {
    const database = await openDatabase()
    const result = await new Promise<FileSystemDirectoryHandle | null>((resolve, reject) => {
      const request = database.transaction(STORE_NAME).objectStore(STORE_NAME).get(LAST_HANDLE_KEY)
      request.onsuccess = () => resolve((request.result as FileSystemDirectoryHandle | undefined) || null)
      request.onerror = () => reject(request.error)
    })
    database.close()
    return result
  } catch {
    return null
  }
}

export async function forgetAuditWorkspace(): Promise<void> {
  const database = await openDatabase()
  await new Promise<void>((resolve, reject) => {
    const transaction = database.transaction(STORE_NAME, 'readwrite')
    transaction.objectStore(STORE_NAME).delete(LAST_HANDLE_KEY)
    transaction.oncomplete = () => resolve()
    transaction.onerror = () => reject(transaction.error)
  })
  database.close()
}

export async function ensureAuditWorkspacePermission(handle: FileSystemDirectoryHandle, request = false): Promise<boolean> {
  const permissionHandle = handle as PermissionDirectoryHandle
  if (typeof permissionHandle.queryPermission !== 'function') return true
  if (await permissionHandle.queryPermission({ mode: 'readwrite' }) === 'granted') return true
  if (!request) return false
  return await permissionHandle.requestPermission({ mode: 'readwrite' }) === 'granted'
}

export async function chooseAuditWorkspace(): Promise<FileSystemDirectoryHandle> {
  if (!window.showDirectoryPicker) throw new Error('当前浏览器不支持持续使用本地审核工作区。')
  const handle = await window.showDirectoryPicker({ id: 'zongce-leader-audit', mode: 'readwrite' })
  if (!await ensureAuditWorkspacePermission(handle, true)) throw new Error('未获得审核工作区写入权限。')
  await rememberAuditWorkspace(handle)
  return handle
}

export function parseAuditDirectoryName(value: string): { name: string; student_id: string } | null {
  const normalized = value.trim().replace(/[（(]\s*(\d{6,20})\s*[)）]$/, '+$1')
  const match = normalized.match(/^(.+?)\s*(?:[+＋_\-—]|\s)\s*(\d{6,20})$/)
  const name = match?.[1]?.trim()
  return name && match ? { name, student_id: match[2] } : null
}

export function canonicalStudentDirectory(name: string, studentId: string): string {
  return `${name.trim()}+${studentId.trim()}`.replace(/[\\/:*?"<>|]/g, '')
}

export function auditResultHasStableIndexes(result: AuditResult): boolean {
  const fingerprints = result.file_fingerprints || {}
  const recordIds = (result.items || []).map((item) => item.record_id)
  return Boolean(result.submission_fingerprint)
    && Object.keys(fingerprints).length > 0
    && recordIds.every((recordId) => typeof recordId === 'string' && recordId.trim().length > 0)
    && new Set(recordIds).size === recordIds.length
}

export function revisionObjectHash(revision: AuditSubmissionRevision | null | undefined, path: string): string {
  return revision?.result.file_fingerprints?.[path]
    || revision?.file_manifest.find((entry) => entry.path === path)?.sha256
    || ''
}

async function sha256Bytes(value: BufferSource): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', value)
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

async function sha256Text(value: string): Promise<string> {
  return sha256Bytes(new TextEncoder().encode(value))
}

async function sha256File(file: Blob): Promise<string> {
  return sha256Bytes(await file.arrayBuffer())
}

async function writeBlob(directory: FileSystemDirectoryHandle, name: string, value: Blob | string): Promise<void> {
  const handle = await directory.getFileHandle(name, { create: true })
  const writable = await handle.createWritable()
  try {
    await writable.write(value)
    await writable.close()
  } catch (error) {
    await writable.abort().catch(() => undefined)
    throw error
  }
}

async function readText(directory: FileSystemDirectoryHandle, name: string): Promise<string | null> {
  try {
    return await (await (await directory.getFileHandle(name)).getFile()).text()
  } catch (error) {
    if (error instanceof DOMException && error.name === 'NotFoundError') return null
    throw error
  }
}

async function jsonChecksum(value: object): Promise<string> {
  const copy = cloneJson(value) as { checksum?: string }
  delete copy.checksum
  return sha256Text(JSON.stringify(copy))
}

async function parseCheckedJson<T extends object>(text: string | null): Promise<T | null> {
  if (!text) return null
  try {
    const value = JSON.parse(text) as T
    if (!value || typeof value !== 'object') return null
    const checksum = (value as { checksum?: string }).checksum
    if (checksum && checksum !== await jsonChecksum(value)) return null
    return value
  } catch {
    return null
  }
}

async function writeJsonAtomic(directory: FileSystemDirectoryHandle, name: string, payload: object): Promise<void> {
  const current = await readText(directory, name)
  const value = cloneJson(payload) as { checksum?: string }
  value.checksum = await jsonChecksum(value)
  const text = JSON.stringify(value, null, 2)
  const temporary = `${name}.tmp`
  await writeBlob(directory, temporary, text)
  const verified = await parseCheckedJson(await readText(directory, temporary))
  if (!verified) throw new Error('本地审核记录临时文件校验失败。')
  if (current && await parseCheckedJson(current)) await writeBlob(directory, name + BACKUP_SUFFIX, current)
  await writeBlob(directory, name, text)
  await directory.removeEntry(temporary).catch(() => undefined)
}

async function ensureMetaDirectories(root: FileSystemDirectoryHandle) {
  const meta = await root.getDirectoryHandle(META_DIRECTORY, { create: true })
  const students = await meta.getDirectoryHandle('students', { create: true })
  const revisions = await meta.getDirectoryHandle('revisions', { create: true })
  const objects = await meta.getDirectoryHandle('objects', { create: true })
  const transactions = await meta.getDirectoryHandle('transactions', { create: true })
  return { meta, students, revisions, objects, transactions }
}

function emptyWorkspace(): AuditWorkspaceState {
  const now = new Date().toISOString()
  return {
    schema_version: 1, workspace_id: crypto.randomUUID(), created_at: now, updated_at: now,
    expected_term: '', expected_class_name: '', expected_template_version: '', summary_sort: 'student_id',
    students: {}, conflicts: [],
  }
}

function normalizeWorkspace(workspace: AuditWorkspaceState): AuditWorkspaceState {
  workspace.expected_class_name ||= ''
  workspace.expected_term ||= ''
  workspace.expected_template_version ||= ''
  workspace.summary_sort ||= 'student_id'
  workspace.conflicts ||= []
  for (const state of Object.values(workspace.students || {})) {
    state.proof_links ||= {}
  }
  return workspace
}

export async function loadAuditWorkspace(root: FileSystemDirectoryHandle): Promise<AuditWorkspaceState> {
  const { meta } = await ensureMetaDirectories(root)
  const primary = await parseCheckedJson<AuditWorkspaceState>(await readText(meta, WORKSPACE_FILE))
  if (primary?.schema_version === 1) {
    return normalizeWorkspace(primary)
  }
  const backup = await parseCheckedJson<AuditWorkspaceState>(await readText(meta, WORKSPACE_FILE + BACKUP_SUFFIX))
  if (backup?.schema_version === 1) {
    return normalizeWorkspace(backup)
  }
  const created = emptyWorkspace()
  await saveAuditWorkspace(root, created)
  return created
}

export async function saveAuditWorkspace(root: FileSystemDirectoryHandle, workspace: AuditWorkspaceState): Promise<void> {
  const { meta } = await ensureMetaDirectories(root)
  workspace.updated_at = new Date().toISOString()
  await writeJsonAtomic(meta, WORKSPACE_FILE, workspace)
}

function safeMemberName(name: string): string {
  const raw = name.replace(/\\/g, '/')
  if (raw.startsWith('/') || /^[a-z]:\//i.test(raw) || raw.startsWith('//')) throw new Error('ZIP包含绝对文件路径。')
  const normalized = raw
  const parts = normalized.split('/').filter(Boolean)
  if (parts.length > MAX_PATH_DEPTH) throw new Error('ZIP目录层级异常。')
  if (!parts.length || parts.some((part) => part === '.' || part === '..' || /[\u0000-\u001f<>:"|?*]/.test(part)
    || /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(part))) {
    throw new Error('ZIP包含不安全的文件路径。')
  }
  return parts.join('/')
}

function stripCommonWrapper(members: Record<string, Uint8Array>): Record<string, Uint8Array> {
  const entries = Object.entries(members)
    .filter(([name]) => !name.endsWith('/'))
    .map(([name, bytes]) => ({ name: safeMemberName(name), bytes }))
  const names = entries.map((entry) => entry.name)
  const firstParts = names.map((name) => name.split('/')[0])
  const wrapper = firstParts.length && firstParts.every((part) => part === firstParts[0]) && names.every((name) => name.includes('/'))
    ? firstParts[0]
    : ''
  const normalized = entries.map((entry) => ({ ...entry, name: wrapper ? entry.name.slice(wrapper.length + 1) : entry.name }))
  if (new Set(normalized.map((entry) => entry.name)).size !== normalized.length) throw new Error('ZIP中存在重复路径。')
  return Object.fromEntries(normalized.map((entry) => [entry.name, entry.bytes]))
}

export async function readAuditArchive(file: File): Promise<Record<string, Uint8Array>> {
  if (file.size > MAX_ZIP_BYTES) throw new Error('ZIP文件过大。')
  let raw: Record<string, Uint8Array>
  try {
    let count = 0
    let expanded = 0
    const names = new Set<string>()
    raw = unzipSync(new Uint8Array(await file.arrayBuffer()), { filter: (entry) => {
      count += 1
      expanded += entry.originalSize
      if (count > MAX_FILES || expanded > MAX_EXPANDED_BYTES) throw new Error('ZIP解压后的文件数量或体积异常。')
      if (entry.originalSize > MAX_SINGLE_FILE_BYTES) throw new Error('ZIP中存在过大的单个文件。')
      if (entry.size > 0 && entry.originalSize / entry.size > 120) throw new Error('ZIP中存在异常压缩比文件。')
      const safeName = safeMemberName(entry.name)
      if (names.has(safeName)) throw new Error('ZIP中存在重复路径。')
      names.add(safeName)
      return !entry.name.endsWith('/')
    } })
  } catch (problem) {
    if (problem instanceof Error && problem.message.startsWith('ZIP')) throw problem
    throw new Error('ZIP损坏或无法安全解压。')
  }
  const members = stripCommonWrapper(raw)
  const names = Object.keys(members)
  if (names.length > MAX_FILES) throw new Error('ZIP内文件数量过多。')
  const expanded = Object.values(members).reduce((total, value) => total + value.byteLength, 0)
  if (expanded > MAX_EXPANDED_BYTES || (file.size > 0 && expanded / file.size > 120)) throw new Error('ZIP解压后的体积或压缩比异常。')
  return members
}

export async function normalizedAuditArchive(file: File): Promise<File> {
  const members = await readAuditArchive(file)
  const response = downloadZip(Object.entries(members).map(([name, bytes]) => ({ name, input: new Blob([bytes]) })))
  return new File([await response.arrayBuffer()], file.name, { type: 'application/zip' })
}

function includeSubmissionPath(path: string): boolean {
  const lower = path.toLowerCase()
  if (lower.endsWith('.zip') || lower.endsWith('.bak') || lower.includes('.zc-') || lower.includes('综测填写进度')) return false
  return path.includes('表1：') || path.includes('表2：') || path.startsWith('证明材料/')
}

async function collectDirectoryFiles(directory: FileSystemDirectoryHandle, prefix = ''): Promise<Array<{ path: string; file: File }>> {
  const result: Array<{ path: string; file: File }> = []
  for await (const entry of (directory as IterableDirectory).values()) {
    const path = prefix ? `${prefix}/${entry.name}` : entry.name
    if (entry.kind === 'file') result.push({ path, file: await (entry as FileSystemFileHandle).getFile() })
    else result.push(...await collectDirectoryFiles(entry as FileSystemDirectoryHandle, path))
  }
  return result
}

function flattenedProofPaths(files: Array<{ path: string; file: File }>): Array<{ path: string; file: File }> {
  const byFolder = new Map<string, Array<{ path: string; file: File }>>()
  for (const item of files) {
    const parts = item.path.split('/')
    if (parts[0] !== '证明材料' || parts.length < 3 || !/^(?:B1|B2|C1|C2|C3|C4)-\d+$/i.test(parts[1])) continue
    const list = byFolder.get(parts[1]) || []
    list.push(item)
    byFolder.set(parts[1], list)
  }
  if (!byFolder.size) return files
  const rewritten = [...files]
  for (const [prefix, items] of byFolder) {
    items.sort((left, right) => left.path.localeCompare(right.path, 'zh-CN'))
    items.forEach((item, index) => {
      const originalIndex = rewritten.indexOf(item)
      const dot = item.file.name.lastIndexOf('.')
      const extension = dot > 0 ? item.file.name.slice(dot).toLowerCase() : ''
      rewritten[originalIndex] = { ...item, path: `证明材料/${prefix}${items.length > 1 ? `-${index + 1}` : ''}${extension}` }
    })
  }
  return rewritten
}

export async function submissionFromDirectory(directory: FileSystemDirectoryHandle): Promise<AuditDirectorySubmission | null> {
  const actualFiles = (await collectDirectoryFiles(directory)).filter((item) => includeSubmissionPath(item.path))
  if (!actualFiles.some((item) => item.path.includes('表1：')) && !actualFiles.some((item) => item.path.includes('表2：'))) return null
  const hashRows = await Promise.all(actualFiles.map(async (item) => `${item.path}\0${await sha256File(item.file)}`))
  const treeFingerprint = await sha256Text(hashRows.sort().join('\n'))
  const inputs = flattenedProofPaths(actualFiles).map((item) => ({ name: item.path, input: item.file }))
  const response = downloadZip(inputs)
  const archive = new File([await response.arrayBuffer()], `${directory.name}.zip`, { type: 'application/zip' })
  return { directory_name: directory.name, archive, members: await readAuditArchive(archive), tree_fingerprint: treeFingerprint }
}

export async function table2FromStudentDirectory(root: FileSystemDirectoryHandle, directoryName: string): Promise<File | null> {
  const directory = await root.getDirectoryHandle(directoryName)
  const item = (await collectDirectoryFiles(directory)).find((candidate) => candidate.path.includes('表2：') && candidate.path.toLowerCase().endsWith('.xlsx'))
  return item?.file || null
}

export async function discoverAuditWorkspace(root: FileSystemDirectoryHandle): Promise<AuditWorkspaceDiscovery> {
  const submissions: AuditDirectorySubmission[] = []
  const archives: File[] = []
  const ignored: string[] = []
  for await (const entry of (root as IterableDirectory).values()) {
    if (entry.name === META_DIRECTORY) continue
    if (entry.kind === 'directory') {
      const submission = await submissionFromDirectory(entry as FileSystemDirectoryHandle)
      if (submission) submissions.push(submission)
      else ignored.push(entry.name)
    } else if (entry.name.toLowerCase().endsWith('.zip')) {
      archives.push(await (entry as FileSystemFileHandle).getFile())
    } else {
      ignored.push(entry.name)
    }
  }
  return { submissions, archives, ignored }
}

async function writeMember(root: FileSystemDirectoryHandle, path: string, bytes: Uint8Array): Promise<void> {
  const parts = safeMemberName(path).split('/')
  const name = parts.pop() as string
  let directory = root
  for (const part of parts) directory = await directory.getDirectoryHandle(part, { create: true })
  await writeBlob(directory, name, new Blob([bytes]))
}

async function storeObjects(root: FileSystemDirectoryHandle, members: Record<string, Uint8Array>): Promise<void> {
  const { objects } = await ensureMetaDirectories(root)
  for (const bytes of Object.values(members)) {
    const hash = await sha256Bytes(bytes)
    try {
      await objects.getFileHandle(hash)
    } catch {
      await writeBlob(objects, hash, new Blob([bytes]))
    }
  }
}

async function memberManifest(members: Record<string, Uint8Array>): Promise<AuditSubmissionRevision['file_manifest']> {
  return Promise.all(Object.entries(members).map(async ([path, bytes]) => ({
    path, sha256: await sha256Bytes(bytes), size: bytes.byteLength,
  })))
}

export async function readAuditObject(root: FileSystemDirectoryHandle, sha256: string): Promise<File> {
  if (!/^[a-f0-9]{64}$/.test(sha256)) throw new Error('证明材料历史对象标识无效。')
  const { objects } = await ensureMetaDirectories(root)
  return (await objects.getFileHandle(sha256)).getFile()
}

export async function importAuditArchive(
  root: FileSystemDirectoryHandle,
  source: File,
  result: AuditResult,
  deleteSource = true,
): Promise<AuditDirectorySubmission> {
  const name = result.student?.name?.trim()
  const studentId = result.student?.student_id?.trim()
  if (!name || !studentId) throw new Error('ZIP内无法可靠识别姓名和学号，不能自动导入。')
  const directoryName = canonicalStudentDirectory(name, studentId)
  try {
    await root.getDirectoryHandle(directoryName)
    throw new Error(`工作区中已存在 ${directoryName}，请先确认是否作为新提交替换。`)
  } catch (error) {
    if (!(error instanceof DOMException && error.name === 'NotFoundError')) throw error
  }
  const members = await readAuditArchive(source)
  const { transactions } = await ensureMetaDirectories(root)
  const transactionName = `import-${crypto.randomUUID()}`
  const transaction = await transactions.getDirectoryHandle(transactionName, { create: true })
  try {
    await writeBlob(transaction, 'transaction.json', JSON.stringify({
      schema_version: 1, kind: 'zip_import', source_name: source.name, target_name: directoryName,
      phase: 'copying', created_at: new Date().toISOString(),
    }, null, 2))
    for (const [path, bytes] of Object.entries(members)) await writeMember(transaction, path, bytes)
    const target = await root.getDirectoryHandle(directoryName, { create: true })
    for (const [path, bytes] of Object.entries(members)) await writeMember(target, path, bytes)
    const imported = await submissionFromDirectory(target)
    if (!imported) throw new Error('解压后的学生目录缺少可识别表格。')
    await storeObjects(root, members)
    await writeBlob(transaction, 'transaction.json', JSON.stringify({
      schema_version: 1, kind: 'zip_import', source_name: source.name, target_name: directoryName,
      phase: 'ready_to_commit', created_at: new Date().toISOString(),
    }, null, 2))
    return {
      ...imported, transaction_name: transactionName, source_archive_name: source.name,
      delete_source_archive: deleteSource,
    }
  } catch (error) {
    await root.removeEntry(directoryName, { recursive: true }).catch(() => undefined)
    await writeBlob(transaction, 'transaction.json', JSON.stringify({
      schema_version: 1, kind: 'zip_import', source_name: source.name, target_name: directoryName,
      phase: 'failed', error: error instanceof Error ? error.message : 'unknown', created_at: new Date().toISOString(),
    }, null, 2)).catch(() => undefined)
    throw error
  }
}

export async function replaceAuditArchive(
  root: FileSystemDirectoryHandle,
  student: AuditWorkspaceStudent,
  source: File,
): Promise<AuditDirectorySubmission> {
  const directoryName = student.state.directory_name
  if (!directoryName || directoryName === '.' || directoryName === '..' || directoryName === META_DIRECTORY || /[\\/]/.test(directoryName)) {
    throw new Error('学生目录名称异常，已停止替换。')
  }
  await root.getDirectoryHandle(directoryName)
  const members = await readAuditArchive(source)
  const { transactions } = await ensureMetaDirectories(root)
  const transactionName = `replace-${crypto.randomUUID()}`
  const transaction = await transactions.getDirectoryHandle(transactionName, { create: true })
  let originalRemoved = false
  try {
    await writeBlob(transaction, 'transaction.json', JSON.stringify({
      schema_version: 1, kind: 'zip_replace', source_name: source.name, target_name: directoryName,
      phase: 'copying', created_at: new Date().toISOString(),
    }, null, 2))
    for (const [path, bytes] of Object.entries(members)) await writeMember(transaction, path, bytes)
    const staged = await submissionFromDirectory(transaction)
    if (!staged) throw new Error('替换ZIP中缺少可识别的表1或表2。')
    await storeObjects(root, staged.members)
    await writeBlob(transaction, 'transaction.json', JSON.stringify({
      schema_version: 1, kind: 'zip_replace', source_name: source.name, target_name: directoryName,
      phase: 'ready_to_commit', created_at: new Date().toISOString(),
    }, null, 2))
    await root.removeEntry(directoryName, { recursive: true })
    originalRemoved = true
    const target = await root.getDirectoryHandle(directoryName, { create: true })
    for (const [path, bytes] of Object.entries(members)) await writeMember(target, path, bytes)
    const replaced = await submissionFromDirectory(target)
    if (!replaced) throw new Error('替换后的学生目录缺少可识别的表1或表2。')
    return { ...replaced, transaction_name: transactionName, source_archive_name: source.name, delete_source_archive: false }
  } catch (error) {
    if (originalRemoved) {
      await root.removeEntry(directoryName, { recursive: true }).catch(() => undefined)
      await restoreRevisionDirectory(root, student.revision, directoryName).catch(() => undefined)
    }
    await writeBlob(transaction, 'transaction.json', JSON.stringify({
      schema_version: 1, kind: 'zip_replace', source_name: source.name, target_name: directoryName,
      phase: 'failed', error: error instanceof Error ? error.message : 'unknown', created_at: new Date().toISOString(),
    }, null, 2)).catch(() => undefined)
    throw error
  }
}

export async function normalizeStudentDirectory(
  root: FileSystemDirectoryHandle,
  currentName: string,
  canonicalName: string,
): Promise<void> {
  if (currentName === canonicalName) return
  const source = await root.getDirectoryHandle(currentName)
  try {
    await root.getDirectoryHandle(canonicalName)
    throw new Error(`无法规范目录名：${canonicalName} 已存在。`)
  } catch (error) {
    if (!(error instanceof DOMException && error.name === 'NotFoundError')) throw error
  }
  const files = await collectDirectoryFiles(source)
  const target = await root.getDirectoryHandle(canonicalName, { create: true })
  try {
    for (const item of files) await writeMember(target, item.path, new Uint8Array(await item.file.arrayBuffer()))
    const sourceHashes = await Promise.all(files.map((item) => sha256File(item.file)))
    const targetFiles = await collectDirectoryFiles(target)
    const targetHashes = await Promise.all(targetFiles.map((item) => sha256File(item.file)))
    if (sourceHashes.sort().join() !== targetHashes.sort().join()) throw new Error('目录规范化校验失败。')
    await root.removeEntry(currentName, { recursive: true })
  } catch (error) {
    await root.removeEntry(canonicalName, { recursive: true }).catch(() => undefined)
    throw error
  }
}

async function saveRevision(root: FileSystemDirectoryHandle, revision: AuditSubmissionRevision): Promise<void> {
  const { revisions } = await ensureMetaDirectories(root)
  await writeJsonAtomic(revisions, `${revision.revision_id}.json`, revision)
}

export async function loadAuditRevision(root: FileSystemDirectoryHandle, revisionId: string): Promise<AuditSubmissionRevision> {
  const { revisions } = await ensureMetaDirectories(root)
  const primary = await parseCheckedJson<AuditSubmissionRevision>(await readText(revisions, `${revisionId}.json`))
  if (primary?.schema_version === 1) return { ...primary, file_manifest: primary.file_manifest || [], match_conflicts: primary.match_conflicts || [] }
  const backup = await parseCheckedJson<AuditSubmissionRevision>(await readText(revisions, `${revisionId}.json${BACKUP_SUFFIX}`))
  if (backup?.schema_version === 1) return { ...backup, file_manifest: backup.file_manifest || [], match_conflicts: backup.match_conflicts || [] }
  throw new Error('学生提交版本记录损坏，当前文件仍保留，可重新建立快照。')
}

export async function commitAuditSubmission(
  root: FileSystemDirectoryHandle,
  workspace: AuditWorkspaceState,
  submission: AuditDirectorySubmission,
  result: AuditResult,
): Promise<AuditWorkspaceStudent> {
  workspace.expected_term ||= result.student?.term?.trim() || ''
  workspace.expected_class_name ||= result.student?.class_name?.trim() || ''
  workspace.expected_template_version ||= result.template_version?.trim() || ''
  const boundaryIssues: string[] = []
  if (workspace.expected_term && result.student?.term && workspace.expected_term !== result.student.term) {
    boundaryIssues.push(`工作区统计学期不一致：预期 ${workspace.expected_term}。`)
  }
  if (workspace.expected_class_name && result.student?.class_name && workspace.expected_class_name !== result.student.class_name) {
    boundaryIssues.push(`工作区班级不一致：预期 ${workspace.expected_class_name}。`)
  }
  if (workspace.expected_template_version && result.template_version
    && workspace.expected_template_version !== result.template_version) {
    boundaryIssues.push(`工作区模板版本不一致：预期 ${workspace.expected_template_version}。`)
  }
  if (boundaryIssues.length) result = { ...result, status: 'needs_review', issues: [...result.issues, ...boundaryIssues] }
  const studentId = result.student?.student_id?.trim()
  const studentName = result.student?.name?.trim()
  const studentKey = studentId || `unknown-${submission.tree_fingerprint.slice(0, 16)}`
  const currentState = workspace.students[studentKey]
  if (currentState) {
    try {
      const currentRevision = await loadAuditRevision(root, currentState.current_revision_id)
      if (currentRevision.tree_fingerprint === submission.tree_fingerprint
        && auditResultHasStableIndexes(currentRevision.result)
        && currentRevision.result.audit_parser_version === result.audit_parser_version) {
        if (submission.transaction_name) {
          const { transactions } = await ensureMetaDirectories(root)
          await transactions.removeEntry(submission.transaction_name, { recursive: true }).catch(() => undefined)
        }
        if (submission.delete_source_archive && submission.source_archive_name) {
          await root.removeEntry(submission.source_archive_name).catch(() => undefined)
        }
        return { state: currentState, revision: currentRevision }
      }
    } catch {
      // 当前目录仍是事实来源；损坏的版本索引保留在 revision_ids 中，新建待审核版本恢复工作流。
    }
  }
  let previousRevision: AuditSubmissionRevision | null = null
  if (currentState) {
    try {
      const candidate = await loadAuditRevision(root, currentState.current_revision_id)
      previousRevision = auditResultHasStableIndexes(candidate.result) ? candidate : null
    } catch { previousRevision = null }
  }
  const revisionId = crypto.randomUUID()
  const changes = previousRevision ? diffAuditResults(previousRevision.result, result) : []
  const decisions = currentState && previousRevision
    ? inheritAuditDecisions(currentState.decisions, changes, revisionId)
    : {}
  const provisionalRevision: AuditSubmissionRevision = {
    schema_version: 1, revision_id: revisionId,
    ...(previousRevision ? { parent_revision_id: previousRevision.revision_id } : {}),
    created_at: new Date().toISOString(), directory_name: submission.directory_name,
    archive_name: submission.archive.name, tree_fingerprint: submission.tree_fingerprint, result, changes,
    file_manifest: await memberManifest(submission.members),
    match_conflicts: ambiguousAuditMatches(previousRevision?.result || null, result),
  }
  const targets = reviewTargets(result, changes)
  for (const target of targets) decisions[target.id] ||= { status: 'pending', note: '', revision_id: revisionId }
  const state: AuditStudentState = {
    student_key: studentKey,
    canonical_name: studentName && studentId ? canonicalStudentDirectory(studentName, studentId) : submission.directory_name,
    directory_name: submission.directory_name,
    current_revision_id: revisionId,
    revision_ids: [...(currentState?.revision_ids || []), revisionId],
    status: studentAuditStatus(result, decisions, targets, Boolean(previousRevision)),
    decisions, proof_links: previousRevision ? { ...(currentState?.proof_links || {}) } : {},
    ...(currentState?.last_approved_revision_id ? { last_approved_revision_id: currentState.last_approved_revision_id } : {}),
    updated_at: new Date().toISOString(),
  }
  await storeObjects(root, submission.members)
  await saveRevision(root, provisionalRevision)
  const { students } = await ensureMetaDirectories(root)
  await writeJsonAtomic(students, `${studentKey}.json`, state)
  workspace.students[studentKey] = state
  await saveAuditWorkspace(root, workspace)
  if (submission.transaction_name) {
    const { transactions } = await ensureMetaDirectories(root)
    await transactions.removeEntry(submission.transaction_name, { recursive: true }).catch(() => undefined)
  }
  if (submission.delete_source_archive && submission.source_archive_name) {
    await root.removeEntry(submission.source_archive_name).catch(() => undefined)
  }
  return { state, revision: provisionalRevision }
}

export async function deleteAuditStudent(
  root: FileSystemDirectoryHandle,
  workspace: AuditWorkspaceState,
  student: AuditWorkspaceStudent,
): Promise<void> {
  const studentKey = student.state.student_key
  const state = workspace.students[studentKey]
  if (!state || state.current_revision_id !== student.state.current_revision_id) {
    throw new Error('学生审核状态已发生变化，请刷新后再删除。')
  }
  const directoryName = state.directory_name
  if (!directoryName || directoryName === '.' || directoryName === '..' || directoryName === META_DIRECTORY || /[\\/]/.test(directoryName)) {
    throw new Error('学生目录名称异常，已停止删除。')
  }
  await root.getDirectoryHandle(directoryName)

  const deletedRevisions: AuditSubmissionRevision[] = []
  for (const revisionId of state.revision_ids) {
    try { deletedRevisions.push(await loadAuditRevision(root, revisionId)) } catch { /* 损坏索引仍会被移除。 */ }
  }
  const retainedHashes = new Set<string>()
  let canCollectObjects = true
  for (const retainedState of Object.values(workspace.students)) {
    if (retainedState.student_key === studentKey) continue
    for (const revisionId of retainedState.revision_ids) {
      try {
        const revision = await loadAuditRevision(root, revisionId)
        revision.file_manifest.forEach((entry) => retainedHashes.add(entry.sha256))
        Object.values(revision.result.file_fingerprints || {}).forEach((hash) => retainedHashes.add(hash))
      } catch { canCollectObjects = false }
    }
  }

  await root.removeEntry(directoryName, { recursive: true })
  const { students, revisions, objects } = await ensureMetaDirectories(root)
  await students.removeEntry(`${studentKey}.json`).catch(() => undefined)
  await students.removeEntry(`${studentKey}.json${BACKUP_SUFFIX}`).catch(() => undefined)
  for (const revisionId of state.revision_ids) {
    await revisions.removeEntry(`${revisionId}.json`).catch(() => undefined)
    await revisions.removeEntry(`${revisionId}.json${BACKUP_SUFFIX}`).catch(() => undefined)
  }
  delete workspace.students[studentKey]
  workspace.conflicts = workspace.conflicts.filter((conflict) => (
    conflict.student_key !== studentKey && conflict.source_name !== directoryName
  ))
  if (!Object.keys(workspace.students).length) {
    workspace.expected_term = ''
    workspace.expected_class_name = ''
    workspace.expected_template_version = ''
  }
  await saveAuditWorkspace(root, workspace)
  await saveAuditWorkspace(root, workspace)

  const deletedHashes = new Set(deletedRevisions.flatMap((revision) => [
    ...revision.file_manifest.map((entry) => entry.sha256),
    ...Object.values(revision.result.file_fingerprints || {}),
  ]))
  if (canCollectObjects) {
    for (const hash of deletedHashes) {
      if (!retainedHashes.has(hash)) await objects.removeEntry(hash).catch(() => undefined)
    }
  }
}

export async function cleanupFailedAuditTransactions(root: FileSystemDirectoryHandle): Promise<number> {
  const { transactions } = await ensureMetaDirectories(root)
  let removed = 0
  for await (const entry of (transactions as IterableDirectory).values()) {
    if (entry.kind !== 'directory') continue
    const transaction = entry as FileSystemDirectoryHandle
    const raw = await readText(transaction, 'transaction.json')
    const phase = raw ? (JSON.parse(raw) as { phase?: string }).phase : ''
    if (phase !== 'failed') continue
    await transactions.removeEntry(entry.name, { recursive: true })
    removed += 1
  }
  return removed
}

export async function incompleteAuditTransactions(root: FileSystemDirectoryHandle): Promise<string[]> {
  const { transactions } = await ensureMetaDirectories(root)
  const result: string[] = []
  for await (const entry of (transactions as IterableDirectory).values()) {
    if (entry.kind !== 'directory') continue
    const raw = await readText(entry as FileSystemDirectoryHandle, 'transaction.json')
    if (!raw) {
      result.push(`${entry.name}：事务日志缺失`)
      continue
    }
    try {
      const value = JSON.parse(raw) as { source_name?: string; phase?: string }
      result.push(`${value.source_name || entry.name}：${value.phase || '状态未知'}`)
    } catch {
      result.push(`${entry.name}：事务日志损坏`)
    }
  }
  return result
}

export async function table1FromStudentDirectory(root: FileSystemDirectoryHandle, directoryName: string): Promise<File | null> {
  const directory = await root.getDirectoryHandle(directoryName)
  const item = (await collectDirectoryFiles(directory)).find((candidate) => candidate.path.includes('表1：') && candidate.path.toLowerCase().endsWith('.xlsx'))
  return item?.file || null
}

export function applyStudentDecision(
  workspace: AuditWorkspaceState,
  student: AuditWorkspaceStudent,
  targetId: string,
  decision: RecordAuditDecision,
): void {
  student.state.decisions[targetId] = decision
  const targets = reviewTargets(student.revision.result, student.revision.changes)
  student.state.status = studentAuditStatus(
    student.revision.result, student.state.decisions, targets, Boolean(student.revision.parent_revision_id),
  )
  if (student.state.status === 'approved') student.state.last_approved_revision_id = student.revision.revision_id
  student.state.updated_at = new Date().toISOString()
  workspace.students[student.state.student_key] = student.state
}

export async function persistStudentAuditState(
  root: FileSystemDirectoryHandle,
  workspace: AuditWorkspaceState,
  student: AuditWorkspaceStudent,
): Promise<void> {
  const { students } = await ensureMetaDirectories(root)
  await writeJsonAtomic(students, `${student.state.student_key}.json`, student.state)
  await saveAuditWorkspace(root, workspace)
}

export async function saveStudentDecision(
  root: FileSystemDirectoryHandle,
  workspace: AuditWorkspaceState,
  student: AuditWorkspaceStudent,
  targetId: string,
  decision: RecordAuditDecision,
): Promise<void> {
  applyStudentDecision(workspace, student, targetId, decision)
  await persistStudentAuditState(root, workspace, student)
}

export async function saveStudentProofLinks(
  root: FileSystemDirectoryHandle,
  workspace: AuditWorkspaceState,
  student: AuditWorkspaceStudent,
  targetId: string,
  proofNames: string[],
): Promise<void> {
  student.state.proof_links[targetId] = [...new Set(proofNames)].sort((left, right) => left.localeCompare(right, 'zh-CN'))
  student.state.decisions[targetId] = {
    status: 'pending', note: '', revision_id: student.revision.revision_id, revision_state: 'changed',
  }
  student.state.status = studentAuditStatus(
    student.revision.result,
    student.state.decisions,
    reviewTargets(student.revision.result, student.revision.changes),
    Boolean(student.revision.parent_revision_id),
  )
  student.state.updated_at = new Date().toISOString()
  workspace.students[student.state.student_key] = student.state
  const { students } = await ensureMetaDirectories(root)
  await writeJsonAtomic(students, `${student.state.student_key}.json`, student.state)
  await saveAuditWorkspace(root, workspace)
}

export async function resolveOrdinaryRecordMatch(
  root: FileSystemDirectoryHandle,
  workspace: AuditWorkspaceState,
  student: AuditWorkspaceStudent,
  currentRecordId: string,
  previousRecordId: string,
): Promise<void> {
  if (!student.revision.parent_revision_id) throw new Error('没有上一版本可供关联。')
  const conflict = student.revision.match_conflicts.find((item) => item.current_record_id === currentRecordId)
  if (!conflict?.candidate_record_ids.includes(previousRecordId)) throw new Error('所选上一版本记录不在候选范围内。')
  const previousRevision = await loadAuditRevision(root, student.revision.parent_revision_id)
  student.revision.changes = diffAuditResults(previousRevision.result, student.revision.result, { [currentRecordId]: previousRecordId })
  student.revision.match_conflicts = student.revision.match_conflicts.filter((item) => item !== conflict)
  const previousTargetIds = new Set((previousRevision.result.items || []).map((item) => `record:${item.record_id}`))
  const baselineDecisions = Object.fromEntries(Object.entries(student.state.decisions).filter(([key]) => (
    key === 'profile' || key === 'system' || previousTargetIds.has(key)
  )))
  student.state.decisions = inheritAuditDecisions(baselineDecisions, student.revision.changes, student.revision.revision_id)
  const targets = reviewTargets(student.revision.result, student.revision.changes)
  for (const target of targets) student.state.decisions[target.id] ||= {
    status: 'pending', note: '', revision_id: student.revision.revision_id,
  }
  student.state.status = studentAuditStatus(student.revision.result, student.state.decisions, targets, true)
  student.state.updated_at = new Date().toISOString()
  await saveRevision(root, student.revision)
  const { students } = await ensureMetaDirectories(root)
  await writeJsonAtomic(students, `${student.state.student_key}.json`, student.state)
  workspace.students[student.state.student_key] = student.state
  await saveAuditWorkspace(root, workspace)
}

export async function addAuditConflict(
  root: FileSystemDirectoryHandle,
  workspace: AuditWorkspaceState,
  conflict: Omit<AuditWorkspaceConflict, 'id' | 'status' | 'created_at'>,
): Promise<void> {
  const duplicate = workspace.conflicts.find((item) => item.status === 'open'
    && item.kind === conflict.kind && item.source_name === conflict.source_name && item.detail === conflict.detail)
  if (duplicate) return
  workspace.conflicts.push({ ...conflict, id: crypto.randomUUID(), status: 'open', created_at: new Date().toISOString() })
  await saveAuditWorkspace(root, workspace)
}

export async function resolveAuditConflict(
  root: FileSystemDirectoryHandle,
  workspace: AuditWorkspaceState,
  conflictId: string,
): Promise<void> {
  const conflict = workspace.conflicts.find((item) => item.id === conflictId)
  if (!conflict) return
  conflict.status = 'resolved'
  conflict.resolved_at = new Date().toISOString()
  await saveAuditWorkspace(root, workspace)
}

export async function reidentifyAuditStudent(
  root: FileSystemDirectoryHandle,
  workspace: AuditWorkspaceState,
  student: AuditWorkspaceStudent,
  name: string,
  studentId: string,
): Promise<void> {
  const cleanName = name.trim()
  const cleanId = studentId.trim()
  if (!cleanName || !/^\d{6,20}$/.test(cleanId)) throw new Error('请填写姓名和6至20位数字学号。')
  if (workspace.students[cleanId] && workspace.students[cleanId] !== student.state) throw new Error('该学号已经对应另一名学生。')
  const canonicalName = canonicalStudentDirectory(cleanName, cleanId)
  if (student.state.directory_name !== canonicalName) {
    await normalizeStudentDirectory(root, student.state.directory_name, canonicalName)
  }
  const previousKey = student.state.student_key
  student.revision.directory_name = canonicalName
  student.revision.result.student = { ...(student.revision.result.student || {}), name: cleanName, student_id: cleanId }
  student.state.student_key = cleanId
  student.state.canonical_name = canonicalName
  student.state.directory_name = canonicalName
  student.state.decisions.profile = {
    status: 'pending', note: '', revision_id: student.revision.revision_id, revision_state: 'changed',
  }
  student.state.updated_at = new Date().toISOString()
  await saveRevision(root, student.revision)
  const { students } = await ensureMetaDirectories(root)
  await writeJsonAtomic(students, `${cleanId}.json`, student.state)
  if (previousKey !== cleanId) await students.removeEntry(`${previousKey}.json`).catch(() => undefined)
  delete workspace.students[previousKey]
  workspace.students[cleanId] = student.state
  await saveAuditWorkspace(root, workspace)
}

export async function restoreRevisionDirectory(
  root: FileSystemDirectoryHandle,
  revision: AuditSubmissionRevision,
  directoryName = revision.directory_name,
): Promise<void> {
  if (!revision.file_manifest.length) throw new Error('该版本没有完整的文件清单，不能自动恢复。')
  const target = await root.getDirectoryHandle(directoryName, { create: true })
  for (const entry of revision.file_manifest) {
    const object = await readAuditObject(root, entry.sha256)
    if (object.size !== entry.size || await sha256File(object) !== entry.sha256) {
      throw new Error('历史对象校验失败，已停止恢复以保护当前文件。')
    }
    await writeMember(target, entry.path, new Uint8Array(await object.arrayBuffer()))
  }
}

export async function loadWorkspaceStudents(
  root: FileSystemDirectoryHandle,
  workspace: AuditWorkspaceState,
): Promise<AuditWorkspaceStudent[]> {
  const result: AuditWorkspaceStudent[] = []
  for (const state of Object.values(workspace.students)) {
    try {
      result.push({ state, revision: await loadAuditRevision(root, state.current_revision_id) })
    } catch {
      state.status = 'invalid'
    }
  }
  return result.sort((left, right) => left.state.canonical_name.localeCompare(right.state.canonical_name, 'zh-CN'))
}

export async function verifyAuditWorkspace(root: FileSystemDirectoryHandle, workspace: AuditWorkspaceState): Promise<string[]> {
  const issues: string[] = []
  for (const state of Object.values(workspace.students)) {
    try {
      const revision = await loadAuditRevision(root, state.current_revision_id)
      await root.getDirectoryHandle(state.directory_name)
      for (const entry of revision.file_manifest) {
        const object = await readAuditObject(root, entry.sha256)
        if (object.size !== entry.size) throw new Error('object size mismatch')
      }
    } catch {
      issues.push(`${state.canonical_name}的目录或版本记录缺失。`)
    }
  }
  return issues
}
