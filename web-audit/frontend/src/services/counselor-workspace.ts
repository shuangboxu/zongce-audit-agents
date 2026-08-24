import { downloadZip } from 'client-zip'
import { CURRENT_AUDIT_PARSER_VERSION, type AuditResult } from '../types/assistant'
import type {
  CounselorAdjudication, CounselorAuditEvent, CounselorClassState, CounselorDiscoveredClass, CounselorLoadedStudent,
  CounselorPackageRevision, CounselorPublicationSnapshot, CounselorPublicationSort, CounselorStudentRevision, CounselorStudentState, CounselorStudentSubmission, CounselorWorkspaceState,
} from '../types/counselor-audit'
import { parseAuditDirectoryName, readAuditArchive } from './audit-workspace'
import { COUNSELOR_PROFILE_RECORD_ID, counselorProfileHash, counselorRecordStatus, counselorSourceRecordHash } from './counselor-adjudication'

const DATABASE_NAME = 'zongce-counselor-audit'
const STORE_NAME = 'handles'
const LAST_HANDLE_KEY = 'last-counselor-workspace'
const META_DIRECTORY = '.zc-counselor-audit'
const WORKSPACE_FILE = 'workspace.json'
const BACKUP_SUFFIX = '.bak'

type PermissionDirectoryHandle = FileSystemDirectoryHandle & {
  queryPermission(options: { mode: 'readwrite' }): Promise<PermissionState>
  requestPermission(options: { mode: 'readwrite' }): Promise<PermissionState>
}

type IterableDirectory = FileSystemDirectoryHandle & { values(): AsyncIterableIterator<FileSystemHandle> }

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

async function sha256Bytes(value: BufferSource): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', value)
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

async function sha256File(value: Blob): Promise<string> {
  return sha256Bytes(await value.arrayBuffer())
}

async function sha256Text(value: string): Promise<string> {
  return sha256Bytes(new TextEncoder().encode(value))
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

export function supportsCounselorWorkspace(): boolean {
  return typeof window.showDirectoryPicker === 'function' && typeof indexedDB !== 'undefined'
}

export async function rememberCounselorWorkspace(handle: FileSystemDirectoryHandle): Promise<void> {
  const database = await openDatabase()
  await new Promise<void>((resolve, reject) => {
    const transaction = database.transaction(STORE_NAME, 'readwrite')
    transaction.objectStore(STORE_NAME).put(handle, LAST_HANDLE_KEY)
    transaction.oncomplete = () => resolve()
    transaction.onerror = () => reject(transaction.error)
  })
  database.close()
}

export async function rememberedCounselorWorkspace(): Promise<FileSystemDirectoryHandle | null> {
  try {
    const database = await openDatabase()
    const handle = await new Promise<FileSystemDirectoryHandle | null>((resolve, reject) => {
      const request = database.transaction(STORE_NAME).objectStore(STORE_NAME).get(LAST_HANDLE_KEY)
      request.onsuccess = () => resolve((request.result as FileSystemDirectoryHandle | undefined) || null)
      request.onerror = () => reject(request.error)
    })
    database.close()
    return handle
  } catch {
    return null
  }
}

export async function forgetCounselorWorkspace(): Promise<void> {
  const database = await openDatabase()
  await new Promise<void>((resolve, reject) => {
    const transaction = database.transaction(STORE_NAME, 'readwrite')
    transaction.objectStore(STORE_NAME).delete(LAST_HANDLE_KEY)
    transaction.oncomplete = () => resolve()
    transaction.onerror = () => reject(transaction.error)
  })
  database.close()
}

export async function ensureCounselorWorkspacePermission(handle: FileSystemDirectoryHandle, request = false): Promise<boolean> {
  const permissionHandle = handle as PermissionDirectoryHandle
  if (typeof permissionHandle.queryPermission !== 'function') return true
  if (await permissionHandle.queryPermission({ mode: 'readwrite' }) === 'granted') return true
  if (!request) return false
  return await permissionHandle.requestPermission({ mode: 'readwrite' }) === 'granted'
}

export async function chooseCounselorWorkspace(): Promise<FileSystemDirectoryHandle> {
  if (!window.showDirectoryPicker) throw new Error('当前浏览器不支持持续使用本地辅导员审核工作区。')
  const handle = await window.showDirectoryPicker({ id: 'zongce-counselor-audit', mode: 'readwrite' })
  if (!await ensureCounselorWorkspacePermission(handle, true)) throw new Error('未获得辅导员审核工作区写入权限。')
  await rememberCounselorWorkspace(handle)
  return handle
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

async function checksum(value: object): Promise<string> {
  const copy = clone(value) as { checksum?: string }
  delete copy.checksum
  return sha256Text(JSON.stringify(copy))
}

async function parseCheckedJson<T extends object>(text: string | null): Promise<T | null> {
  if (!text) return null
  try {
    const value = JSON.parse(text) as T & { checksum?: string }
    if (!value || typeof value !== 'object') return null
    if (value.checksum && value.checksum !== await checksum(value)) return null
    return value
  } catch {
    return null
  }
}

async function writeJsonAtomic(directory: FileSystemDirectoryHandle, name: string, payload: object): Promise<void> {
  const previous = await readText(directory, name)
  const value = clone(payload) as { checksum?: string }
  value.checksum = await checksum(value)
  const text = JSON.stringify(value, null, 2)
  const temporary = `${name}.tmp`
  await writeBlob(directory, temporary, text)
  if (!await parseCheckedJson(await readText(directory, temporary))) throw new Error('辅导员审核记录临时文件校验失败。')
  if (previous && await parseCheckedJson(previous)) await writeBlob(directory, name + BACKUP_SUFFIX, previous)
  await writeBlob(directory, name, text)
  await directory.removeEntry(temporary).catch(() => undefined)
}

async function ensureMetaDirectories(root: FileSystemDirectoryHandle) {
  const meta = await root.getDirectoryHandle(META_DIRECTORY, { create: true })
  const classes = await meta.getDirectoryHandle('classes', { create: true })
  const students = await meta.getDirectoryHandle('students', { create: true })
  const packageRevisions = await meta.getDirectoryHandle('package-revisions', { create: true })
  const studentRevisions = await meta.getDirectoryHandle('student-revisions', { create: true })
  const adjudications = await meta.getDirectoryHandle('adjudications', { create: true })
  const events = await meta.getDirectoryHandle('events', { create: true })
  const appeals = await meta.getDirectoryHandle('appeals', { create: true })
  const publications = await meta.getDirectoryHandle('publications', { create: true })
  const objects = await meta.getDirectoryHandle('objects', { create: true })
  const transactions = await meta.getDirectoryHandle('transactions', { create: true })
  return { meta, classes, students, packageRevisions, studentRevisions, adjudications, appeals, publications, events, objects, transactions }
}

function emptyWorkspace(): CounselorWorkspaceState {
  const now = new Date().toISOString()
  return {
    schema_version: 1, workspace_id: crypto.randomUUID(), counselor_name: '', revision: 0,
    created_at: now, updated_at: now, classes: {}, students: {}, adjudications: {}, command_ids: [],
  }
}

export async function loadCounselorWorkspace(root: FileSystemDirectoryHandle): Promise<CounselorWorkspaceState> {
  const { meta } = await ensureMetaDirectories(root)
  const primary = await parseCheckedJson<CounselorWorkspaceState>(await readText(meta, WORKSPACE_FILE))
  if (primary?.schema_version === 1) return primary
  const backup = await parseCheckedJson<CounselorWorkspaceState>(await readText(meta, WORKSPACE_FILE + BACKUP_SUFFIX))
  if (backup?.schema_version === 1) return backup
  const workspace = emptyWorkspace()
  await saveCounselorWorkspace(root, workspace)
  return workspace
}

export async function saveCounselorWorkspace(root: FileSystemDirectoryHandle, workspace: CounselorWorkspaceState): Promise<void> {
  const { meta } = await ensureMetaDirectories(root)
  workspace.updated_at = new Date().toISOString()
  await writeJsonAtomic(meta, WORKSPACE_FILE, workspace)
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

function relevantStudentFile(path: string): boolean {
  const lower = path.toLowerCase()
  return (path.includes('表1：') && lower.endsWith('.xlsx')) || path.startsWith('证明材料/')
}

async function submissionFromFiles(directoryName: string, files: Array<{ path: string; file: File }>): Promise<CounselorStudentSubmission | null> {
  const relevant = files.filter((item) => relevantStudentFile(item.path))
  if (!relevant.some((item) => item.path.includes('表1：'))) return null
  const hashes = await Promise.all(relevant.map(async (item) => `${item.path}\0${await sha256File(item.file)}`))
  const archiveResponse = downloadZip(relevant.map((item) => ({ name: item.path, input: item.file })))
  const archive = new File([await archiveResponse.arrayBuffer()], `${directoryName}.zip`, { type: 'application/zip' })
  return { directory_name: directoryName, archive, members: await readAuditArchive(archive), tree_fingerprint: await sha256Text(hashes.sort().join('\n')) }
}

async function classManifestFromFiles(files: Array<{ path: string; file: File }>): Promise<Record<string, unknown> | null> {
  const manifest = files.find((item) => item.path === '班级提交.zc.json' || item.path.endsWith('/班级提交.zc.json'))
  if (!manifest) return null
  try {
    const value = JSON.parse(await manifest.file.text()) as Record<string, unknown>
    return value.schema_version === 1 ? value : null
  } catch {
    return null
  }
}

async function validateStandardClassManifest(files: Array<{ path: string; file: File }>, manifest: Record<string, unknown>): Promise<void> {
  if (manifest.status !== 'final' || !profileText(manifest.package_id) || !profileText(manifest.class_submission_id)) {
    throw new Error('标准班级包清单缺少正式状态或稳定提交标识。')
  }
  const expected: Array<{ path: string; size: number; sha256: string }> = []
  const table2 = manifest.table2
  if (table2 && typeof table2 === 'object') {
    const value = table2 as Record<string, unknown>
    expected.push({ path: profileText(value.path), size: Number(value.size), sha256: profileText(value.sha256) })
  }
  const students = Array.isArray(manifest.students) ? manifest.students : []
  if (!students.length) throw new Error('标准班级包清单没有学生提交。')
  for (const raw of students) {
    if (!raw || typeof raw !== 'object') throw new Error('标准班级包学生清单格式无效。')
    const student = raw as Record<string, unknown>
    if (student.leader_status !== 'approved') throw new Error('标准班级包包含尚未由班长审核通过的学生。')
    if (!Array.isArray(student.files)) throw new Error('标准班级包学生文件清单缺失。')
    for (const rawFile of student.files) {
      if (!rawFile || typeof rawFile !== 'object') throw new Error('标准班级包文件清单格式无效。')
      const file = rawFile as Record<string, unknown>
      expected.push({ path: profileText(file.path), size: Number(file.size), sha256: profileText(file.sha256) })
    }
  }
  const actual = new Map(files.map((file) => [file.path, file.file]))
  const seen = new Set<string>()
  for (const item of expected) {
    if (!item.path || seen.has(item.path) || !Number.isSafeInteger(item.size) || item.size < 0 || !/^[a-f0-9]{64}$/.test(item.sha256)) {
      throw new Error('标准班级包文件清单包含无效或重复条目。')
    }
    seen.add(item.path)
    const file = actual.get(item.path)
    if (!file || file.size !== item.size || await sha256File(file) !== item.sha256) throw new Error('标准班级包文件与清单校验值不一致，可能是不完整或被修改的包。')
  }
}

function profileText(value: unknown): string {
  return typeof value === 'string' ? value.trim() : ''
}

async function discoveredClassFromFlatFiles(directoryName: string, files: Array<{ path: string; file: File }>): Promise<CounselorDiscoveredClass> {
  const manifest = await classManifestFromFiles(files)
  if (manifest) await validateStandardClassManifest(files, manifest)
  const students = new Map<string, Array<{ path: string; file: File }>>()
  for (const item of files) {
    const parts = item.path.replace(/\\/g, '/').split('/')
    const studentIndex = parts.findIndex((part) => Boolean(parseAuditDirectoryName(part)))
    if (studentIndex < 0) continue
    const directory = parts[studentIndex]
    const relative = parts.slice(studentIndex + 1).join('/')
    const bucket = students.get(directory) || []
    bucket.push({ path: relative, file: item.file })
    students.set(directory, bucket)
  }
  const submissions = (await Promise.all([...students.entries()].map(([name, members]) => submissionFromFiles(name, members))))
    .filter((item): item is CounselorStudentSubmission => Boolean(item))
  if (manifest && submissions.length !== (Array.isArray(manifest.students) ? manifest.students.length : 0)) throw new Error('标准班级包学生数量与清单不一致。')
  const table2 = files.find((item) => item.path.includes('表2：') && item.path.toLowerCase().endsWith('.xlsx'))?.file
  const hashes = await Promise.all(files.filter((item) => !item.path.includes(META_DIRECTORY)).map(async (item) => `${item.path}\0${await sha256File(item.file)}`))
  return {
    directory_name: directoryName,
    package_id: profileText(manifest?.package_id) || `legacy:${await sha256Text(hashes.sort().join('\n'))}`,
    class_name: profileText(manifest?.class_name), grade: profileText(manifest?.grade), term: profileText(manifest?.term), advisor: profileText(manifest?.advisor),
    source_kind: manifest ? 'standard' : 'legacy_inferred', tree_fingerprint: await sha256Text(hashes.sort().join('\n')),
    students: submissions, ...(table2 ? { table2 } : {}),
  }
}

export async function discoverCounselorClassArchive(file: File): Promise<CounselorDiscoveredClass> {
  const members = await readAuditArchive(file)
  const files = Object.entries(members).map(([path, bytes]) => ({ path, file: new File([bytes], path.split('/').pop() || path) }))
  const common = files.map((item) => item.path.split('/')[0])
  const wrapper = common.length && common.every((part) => part === common[0]) && files.every((item) => item.path.includes('/')) ? common[0] : file.name.replace(/\.zip$/i, '')
  const unwrapped = common.length && common.every((part) => part === common[0]) && files.every((item) => item.path.includes('/'))
    ? files.map((item) => ({ ...item, path: item.path.slice(wrapper.length + 1) })) : files
  return { ...await discoveredClassFromFlatFiles(wrapper, unwrapped), source_archive: file }
}

async function writeCounselorMember(root: FileSystemDirectoryHandle, path: string, bytes: Uint8Array): Promise<void> {
  const parts = path.replace(/\\/g, '/').split('/').filter(Boolean)
  if (!parts.length || parts.some((part) => part === '.' || part === '..' || /[\\:*?"<>|]/.test(part))) {
    throw new Error('班级ZIP包含不安全路径。')
  }
  const name = parts.pop() as string
  let directory = root
  for (const part of parts) directory = await directory.getDirectoryHandle(part, { create: true })
  await writeBlob(directory, name, new Blob([bytes]))
}

async function removeEntryIfPresent(root: FileSystemDirectoryHandle, name: string, recursive = false): Promise<void> {
  try {
    await root.removeEntry(name, { recursive })
  } catch (problem) {
    if (!(problem instanceof DOMException && problem.name === 'NotFoundError')) throw problem
  }
}

export async function materializeCounselorClassArchive(
  root: FileSystemDirectoryHandle,
  archive: File,
  directoryName: string,
): Promise<void> {
  const targetName = directoryName.trim()
  if (!targetName || targetName === '.' || targetName === '..' || targetName === META_DIRECTORY || /[\\/:*?"<>|]/.test(targetName)) {
    throw new Error('班级目录名称异常，已停止自动解压。')
  }
  const members = await readAuditArchive(archive)
  const { transactions } = await ensureMetaDirectories(root)
  const transactionName = `class-replace-${crypto.randomUUID()}`
  const transaction = await transactions.getDirectoryHandle(transactionName, { create: true })
  const staged = await transaction.getDirectoryHandle('next', { create: true })
  const previous = await transaction.getDirectoryHandle('previous', { create: true })
  let previousFiles: Array<{ path: string; file: File }> = []
  let originalRemoved = false
  try {
    for (const [path, bytes] of Object.entries(members)) await writeCounselorMember(staged, path, bytes)
    try {
      const current = await root.getDirectoryHandle(targetName)
      previousFiles = await collectDirectoryFiles(current)
      for (const item of previousFiles) await writeCounselorMember(previous, item.path, new Uint8Array(await item.file.arrayBuffer()))
    } catch (problem) {
      if (!(problem instanceof DOMException && problem.name === 'NotFoundError')) throw problem
    }
    await removeEntryIfPresent(root, targetName, true)
    originalRemoved = true
    const target = await root.getDirectoryHandle(targetName, { create: true })
    for (const [path, bytes] of Object.entries(members)) await writeCounselorMember(target, path, bytes)
    const written = await collectDirectoryFiles(target)
    const writtenHashes = new Map(await Promise.all(written.map(async (item) => [item.path, await sha256File(item.file)] as const)))
    for (const [path, bytes] of Object.entries(members)) {
      if (writtenHashes.get(path) !== await sha256Bytes(bytes)) throw new Error('班级ZIP解压后的文件校验失败。')
    }
    await transactions.removeEntry(transactionName, { recursive: true })
    for (const name of new Set([archive.name, `${targetName}.zip`])) {
      if (name.toLowerCase().endsWith('.zip') && !/[\\/]/.test(name)) await removeEntryIfPresent(root, name)
    }
  } catch (problem) {
    if (originalRemoved) {
      await removeEntryIfPresent(root, targetName, true).catch(() => undefined)
      if (previousFiles.length) {
        const restored = await root.getDirectoryHandle(targetName, { create: true })
        for (const item of previousFiles) {
          await writeCounselorMember(restored, item.path, new Uint8Array(await item.file.arrayBuffer())).catch(() => undefined)
        }
      }
    }
    await writeBlob(transaction, 'failed.json', JSON.stringify({
      schema_version: 1, source_name: archive.name, target_name: targetName,
      error: problem instanceof Error ? problem.message : 'unknown', created_at: new Date().toISOString(),
    }, null, 2)).catch(() => undefined)
    throw problem
  }
}

export async function discoverCounselorWorkspace(root: FileSystemDirectoryHandle): Promise<{ classes: CounselorDiscoveredClass[]; empty: string[]; archives: File[] }> {
  const classes: CounselorDiscoveredClass[] = []
  const empty: string[] = []
  const archives: File[] = []
  for await (const entry of (root as IterableDirectory).values()) {
    if (entry.name === META_DIRECTORY || entry.name === '导出') continue
    if (entry.kind === 'file' && entry.name.toLowerCase().endsWith('.zip')) {
      archives.push(await (entry as FileSystemFileHandle).getFile())
      continue
    }
    if (entry.kind !== 'directory') continue
    const files = await collectDirectoryFiles(entry as FileSystemDirectoryHandle)
    const discovered = await discoveredClassFromFlatFiles(entry.name, files)
    if (discovered.students.length) classes.push(discovered)
    else empty.push(entry.name)
  }
  for (const archive of archives) classes.push(await discoverCounselorClassArchive(archive))
  return { classes, empty, archives }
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

async function fileManifest(members: Record<string, Uint8Array>): Promise<Array<{ path: string; sha256: string; size: number }>> {
  return Promise.all(Object.entries(members).map(async ([path, bytes]) => ({ path, sha256: await sha256Bytes(bytes), size: bytes.byteLength })))
}

function studentKey(result: AuditResult): string {
  const id = result.student?.student_id?.trim()
  if (!id) throw new Error('班级包中存在无法识别学号的学生。')
  return `${result.student?.term?.trim() || 'unknown-term'}::${id}`
}

function classKey(discovered: CounselorDiscoveredClass, results: AuditResult[]): string {
  const term = discovered.term || results.find((result) => result.student?.term)?.student?.term || 'unknown-term'
  const name = discovered.class_name || results.find((result) => result.student?.class_name)?.student?.class_name || discovered.directory_name
  return `${term}::${name}`
}

export function deriveCounselorStudentStatus(result: AuditResult, adjudications: CounselorAdjudication[]) {
  if (result.status === 'invalid') return 'invalid' as const
  const statuses = [
    counselorRecordStatus(COUNSELOR_PROFILE_RECORD_ID, adjudications),
    ...(result.items || []).map((item) => counselorRecordStatus(item.record_id, adjudications)),
  ]
  if (statuses.includes('awaiting_appeal')) return 'awaiting_appeal' as const
  if (statuses.length && statuses.every((status) => status !== 'pending')) return 'closed' as const
  if (statuses.some((status) => status !== 'pending')) return 'in_progress' as const
  return 'pending' as const
}

function deriveClassStatus(states: CounselorStudentState[]) {
  if (states.some((state) => state.status === 'invalid')) return 'invalid' as const
  if (states.some((state) => state.status === 'awaiting_appeal')) return 'awaiting_appeal' as const
  if (states.length && states.every((state) => state.status === 'closed')) return 'publishable' as const
  if (states.some((state) => state.status !== 'pending')) return 'in_progress' as const
  return 'pending' as const
}

export async function commitCounselorClass(
  root: FileSystemDirectoryHandle,
  workspace: CounselorWorkspaceState,
  discovered: CounselorDiscoveredClass,
  results: AuditResult[],
): Promise<CounselorClassState> {
  if (results.length !== discovered.students.length) throw new Error('班级包解析结果数量不一致。')
  const key = classKey(discovered, results)
  const previousClass = workspace.classes[key]
  if (previousClass) {
    const { packageRevisions } = await ensureMetaDirectories(root)
    const previous = await parseCheckedJson<CounselorPackageRevision>(await readText(packageRevisions, `${previousClass.current_package_revision_id}.json`))
    if (previous?.tree_fingerprint === discovered.tree_fingerprint
      && previous.audit_parser_version === CURRENT_AUDIT_PARSER_VERSION
      && results.every((result) => result.audit_parser_version === CURRENT_AUDIT_PARSER_VERSION)) return previousClass
  }
  const studentRevisionIds: Record<string, string> = {}
  const classStudentKeys: string[] = []
  const { studentRevisions, students, packageRevisions, classes, objects, adjudications } = await ensureMetaDirectories(root)
  for (let index = 0; index < discovered.students.length; index += 1) {
    const submission = discovered.students[index]
    const result = results[index]
    const keyForStudent = studentKey(result)
    classStudentKeys.push(keyForStudent)
    await storeObjects(root, submission.members)
    const previousState = workspace.students[keyForStudent]
    let revisionId = previousState?.current_revision_id || ''
    let unchanged = false
    if (previousState) {
      const previous = await parseCheckedJson<CounselorStudentRevision>(await readText(studentRevisions, `${previousState.current_revision_id}.json`))
      unchanged = previous?.tree_fingerprint === submission.tree_fingerprint
        && previous.result.audit_parser_version === result.audit_parser_version
    }
    if (!unchanged) {
      revisionId = crypto.randomUUID()
      const revision: CounselorStudentRevision = {
        schema_version: 1, revision_id: revisionId,
        ...(previousState ? { parent_revision_id: previousState.current_revision_id } : {}),
        class_key: key, student_key: keyForStudent, tree_fingerprint: submission.tree_fingerprint,
        created_at: new Date().toISOString(), result, file_manifest: await fileManifest(submission.members),
      }
      await writeJsonAtomic(studentRevisions, `${revisionId}.json`, revision)
    }
    const adjudicationIds = previousState?.adjudication_ids || []
    if (!unchanged && previousState) {
      const currentHashes = new Map([
        [COUNSELOR_PROFILE_RECORD_ID, await counselorProfileHash(result)] as const,
        ...await Promise.all((result.items || []).map(async (item) => [item.record_id, await counselorSourceRecordHash(item, result)] as const)),
      ])
      for (const adjudicationId of adjudicationIds) {
        const decision = workspace.adjudications[adjudicationId]
        if (!decision || ['superseded', 'conflicted'].includes(decision.status)) continue
        if (currentHashes.get(decision.source_record_id) === decision.source_record_hash) continue
        decision.status = 'conflicted'
        decision.updated_at = new Date().toISOString()
        workspace.adjudications[adjudicationId] = decision
        await writeJsonAtomic(adjudications, `${adjudicationId}.json`, decision)
      }
    }
    const related = adjudicationIds.map((id) => workspace.adjudications[id]).filter(Boolean)
    const state: CounselorStudentState = {
      schema_version: 1, student_key: keyForStudent, class_key: key, current_revision_id: revisionId,
      revision_ids: unchanged ? previousState!.revision_ids : [...(previousState?.revision_ids || []), revisionId],
      adjudication_ids: adjudicationIds, status: deriveCounselorStudentStatus(result, related), updated_at: new Date().toISOString(),
    }
    await writeJsonAtomic(students, `${encodeURIComponent(keyForStudent)}.json`, state)
    workspace.students[keyForStudent] = state
    studentRevisionIds[keyForStudent] = revisionId
  }
  let table2Object: CounselorPackageRevision['table2_object']
  if (discovered.table2) {
    const sha256 = await sha256File(discovered.table2)
    try { await objects.getFileHandle(sha256) } catch { await writeBlob(objects, sha256, discovered.table2) }
    table2Object = { sha256, size: discovered.table2.size, name: discovered.table2.name }
  }
  const packageRevisionId = crypto.randomUUID()
  const packageRevision: CounselorPackageRevision = {
    schema_version: 1, revision_id: packageRevisionId,
    ...(previousClass ? { parent_revision_id: previousClass.current_package_revision_id } : {}),
    package_id: discovered.package_id, class_key: key, directory_name: discovered.directory_name,
    tree_fingerprint: discovered.tree_fingerprint, created_at: new Date().toISOString(), student_revision_ids: studentRevisionIds,
    ...(table2Object ? { table2_object: table2Object } : {}),
    ...(results.every((result) => result.audit_parser_version === CURRENT_AUDIT_PARSER_VERSION)
      ? { audit_parser_version: CURRENT_AUDIT_PARSER_VERSION } : {}),
    source_kind: discovered.source_kind,
  }
  await writeJsonAtomic(packageRevisions, `${packageRevisionId}.json`, packageRevision)
  const classStates = classStudentKeys.map((studentKeyValue) => workspace.students[studentKeyValue])
  const firstProfile = results.find((result) => result.student)?.student
  const classState: CounselorClassState = {
    schema_version: 1, class_key: key, directory_name: discovered.directory_name,
    class_name: discovered.class_name || firstProfile?.class_name || discovered.directory_name,
    grade: discovered.grade || firstProfile?.grade || '', term: discovered.term || firstProfile?.term || '', advisor: discovered.advisor || firstProfile?.advisor || '',
    current_package_revision_id: packageRevisionId,
    package_revision_ids: [...(previousClass?.package_revision_ids || []), packageRevisionId], student_keys: classStudentKeys,
    status: deriveClassStatus(classStates), source_kind: discovered.source_kind, updated_at: new Date().toISOString(),
  }
  await writeJsonAtomic(classes, `${encodeURIComponent(key)}.json`, classState)
  workspace.classes[key] = classState
  workspace.revision += 1
  await saveCounselorWorkspace(root, workspace)
  return classState
}

export async function loadCounselorStudent(root: FileSystemDirectoryHandle, workspace: CounselorWorkspaceState, key: string): Promise<CounselorLoadedStudent> {
  const state = workspace.students[key]
  if (!state) throw new Error('学生审核记录不存在。')
  const { studentRevisions } = await ensureMetaDirectories(root)
  const revision = await parseCheckedJson<CounselorStudentRevision>(await readText(studentRevisions, `${state.current_revision_id}.json`))
  if (!revision) throw new Error('学生版本记录损坏。')
  return { state, revision, adjudications: state.adjudication_ids.map((id) => workspace.adjudications[id]).filter(Boolean) }
}

export async function loadCounselorStudents(root: FileSystemDirectoryHandle, workspace: CounselorWorkspaceState): Promise<CounselorLoadedStudent[]> {
  const result: CounselorLoadedStudent[] = []
  for (const key of Object.keys(workspace.students)) {
    try {
      const student = await loadCounselorStudent(root, workspace, key)
      student.state.status = deriveCounselorStudentStatus(student.revision.result, student.adjudications)
      result.push(student)
    } catch { workspace.students[key].status = 'invalid' }
  }
  for (const classState of Object.values(workspace.classes)) {
    classState.status = deriveClassStatus(classState.student_keys.map((key) => workspace.students[key]).filter(Boolean))
  }
  return result
}

export async function readCounselorObject(root: FileSystemDirectoryHandle, sha256: string): Promise<File> {
  if (!/^[a-f0-9]{64}$/.test(sha256)) throw new Error('历史对象标识无效。')
  const { objects } = await ensureMetaDirectories(root)
  return (await objects.getFileHandle(sha256)).getFile()
}

export async function saveCounselorAdjudication(
  root: FileSystemDirectoryHandle,
  workspace: CounselorWorkspaceState,
  student: CounselorLoadedStudent,
  adjudication: CounselorAdjudication,
  expectedRevision: number,
): Promise<void> {
  if (workspace.revision !== expectedRevision) throw new Error('工作区已在其他页面更新，请刷新后重试。')
  if (workspace.command_ids.includes(adjudication.command_id)) return
  const { adjudications, students, events } = await ensureMetaDirectories(root)
  for (const existing of student.adjudications) {
    if (existing.source_record_id !== adjudication.source_record_id || existing.status === 'superseded') continue
    existing.status = 'superseded'
    existing.updated_at = adjudication.created_at
    workspace.adjudications[existing.adjudication_id] = existing
    await writeJsonAtomic(adjudications, `${existing.adjudication_id}.json`, existing)
  }
  workspace.adjudications[adjudication.adjudication_id] = adjudication
  workspace.command_ids.push(adjudication.command_id)
  if (workspace.command_ids.length > 2000) workspace.command_ids.splice(0, workspace.command_ids.length - 2000)
  student.state.adjudication_ids.push(adjudication.adjudication_id)
  student.adjudications.push(adjudication)
  student.state.status = deriveCounselorStudentStatus(student.revision.result, student.adjudications)
  student.state.updated_at = new Date().toISOString()
  workspace.students[student.state.student_key] = student.state
  const classState = workspace.classes[student.state.class_key]
  classState.status = deriveClassStatus(classState.student_keys.map((key) => workspace.students[key]))
  classState.updated_at = new Date().toISOString()
  workspace.revision += 1
  const event: CounselorAuditEvent = {
    schema_version: 1, event_id: crypto.randomUUID(), subject_type: 'record', subject_id: adjudication.source_record_id,
    action: adjudication.action, actor_id: adjudication.actor_id, actor_role: 'counselor', reason: adjudication.reason,
    source_revision_id: adjudication.source_revision_id, created_at: adjudication.created_at,
  }
  await writeJsonAtomic(adjudications, `${adjudication.adjudication_id}.json`, adjudication)
  await writeJsonAtomic(students, `${encodeURIComponent(student.state.student_key)}.json`, student.state)
  await writeJsonAtomic(events, `${event.event_id}.json`, event)
  await saveCounselorWorkspace(root, workspace)
}

export async function revokeCounselorAdjudication(
  root: FileSystemDirectoryHandle,
  workspace: CounselorWorkspaceState,
  student: CounselorLoadedStudent,
  recordId: string,
  expectedRevision: number,
): Promise<void> {
  if (workspace.revision !== expectedRevision) throw new Error('工作区已在其他页面更新，请刷新后重试。')
  const active = [...student.adjudications].reverse().find((decision) => decision.source_record_id === recordId && !['superseded', 'conflicted'].includes(decision.status))
  if (!active) return
  const previousStatus = active.status
  active.status = 'superseded'
  active.updated_at = new Date().toISOString()
  workspace.adjudications[active.adjudication_id] = active
  student.state.status = deriveCounselorStudentStatus(student.revision.result, student.adjudications)
  student.state.updated_at = active.updated_at
  workspace.students[student.state.student_key] = student.state
  const classState = workspace.classes[student.state.class_key]
  classState.status = deriveClassStatus(classState.student_keys.map((key) => workspace.students[key]))
  classState.updated_at = active.updated_at
  workspace.revision += 1
  const { adjudications, students, events } = await ensureMetaDirectories(root)
  const event: CounselorAuditEvent = {
    schema_version: 1, event_id: crypto.randomUUID(), subject_type: 'record', subject_id: recordId,
    action: 'adjudication_revoked', previous_status: previousStatus, next_status: 'pending',
    actor_id: 'local-counselor', actor_role: 'counselor', source_revision_id: student.revision.revision_id, created_at: active.updated_at,
  }
  await writeJsonAtomic(adjudications, `${active.adjudication_id}.json`, active)
  await writeJsonAtomic(students, `${encodeURIComponent(student.state.student_key)}.json`, student.state)
  await writeJsonAtomic(events, `${event.event_id}.json`, event)
  await saveCounselorWorkspace(root, workspace)
}

export function counselorProofHash(student: CounselorLoadedStudent, path: string): string {
  return student.revision.result.file_fingerprints?.[path]
    || student.revision.file_manifest.find((item) => item.path === path)?.sha256
    || ''
}

export function counselorProofFile(source: File, path: string): File {
  const name = path.split('/').pop() || path
  const extension = name.toLowerCase().split('.').pop() || ''
  const type = ({
    pdf: 'application/pdf',
    png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp', gif: 'image/gif', bmp: 'image/bmp',
    xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', xls: 'application/vnd.ms-excel',
    docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', doc: 'application/msword',
  } as Record<string, string>)[extension] || source.type || 'application/octet-stream'
  return new File([source], name, { type, lastModified: source.lastModified })
}

export async function counselorClassIsCurrent(
  root: FileSystemDirectoryHandle,
  workspace: CounselorWorkspaceState,
  discovered: CounselorDiscoveredClass,
): Promise<boolean> {
  const state = Object.values(workspace.classes).find((item) => item.directory_name === discovered.directory_name)
  if (!state) return false
  const { packageRevisions } = await ensureMetaDirectories(root)
  const revision = await parseCheckedJson<CounselorPackageRevision>(await readText(packageRevisions, `${state.current_package_revision_id}.json`))
  return revision?.tree_fingerprint === discovered.tree_fingerprint
    && revision.audit_parser_version === CURRENT_AUDIT_PARSER_VERSION
}

export async function commitCounselorAppealStudent(
  root: FileSystemDirectoryHandle,
  workspace: CounselorWorkspaceState,
  archive: File,
  result: AuditResult,
  manifest: { appeal_id: string; source_revision_id: string; student_key: string; student_id: string; term: string },
): Promise<CounselorLoadedStudent> {
  const state = workspace.students[manifest.student_key]
  if (!state) throw new Error('申诉包对应的学生不在当前辅导员工作区。')
  if (state.current_revision_id !== manifest.source_revision_id) throw new Error('申诉包基于旧学生版本，请先核对当前版本后重新导出反馈包。')
  if (result.student?.student_id !== manifest.student_id || result.student?.term !== manifest.term) throw new Error('申诉包中的学生身份或统计学期与反馈包不一致。')
  const members = await readAuditArchive(archive)
  await storeObjects(root, members)
  const hashes = await Promise.all(Object.entries(members).map(async ([path, bytes]) => `${path}\0${await sha256Bytes(bytes)}`))
  const revisionId = crypto.randomUUID()
  const revision: CounselorStudentRevision = {
    schema_version: 1, revision_id: revisionId, parent_revision_id: state.current_revision_id,
    class_key: state.class_key, student_key: state.student_key, tree_fingerprint: await sha256Text(hashes.sort().join('\n')),
    created_at: new Date().toISOString(), result, file_manifest: await fileManifest(members),
  }
  const { studentRevisions, students, adjudications, events } = await ensureMetaDirectories(root)
  const currentHashes = new Map([
    [COUNSELOR_PROFILE_RECORD_ID, await counselorProfileHash(result)] as const,
    ...await Promise.all((result.items || []).map(async (item) => [item.record_id, await counselorSourceRecordHash(item, result)] as const)),
  ])
  let changed = false
  for (const adjudicationId of state.adjudication_ids) {
    const decision = workspace.adjudications[adjudicationId]
    if (!decision || ['superseded', 'conflicted'].includes(decision.status)) continue
    if (currentHashes.get(decision.source_record_id) === decision.source_record_hash) continue
    decision.status = 'conflicted'
    decision.updated_at = new Date().toISOString()
    workspace.adjudications[adjudicationId] = decision
    await writeJsonAtomic(adjudications, `${adjudicationId}.json`, decision)
    changed = true
  }
  const previous = await loadCounselorStudent(root, workspace, state.student_key)
  if (!changed) changed = previous.revision.tree_fingerprint !== revision.tree_fingerprint
  await writeJsonAtomic(studentRevisions, `${revisionId}.json`, revision)
  state.current_revision_id = revisionId
  state.revision_ids.push(revisionId)
  state.status = changed ? 'appeal_resubmitted' : 'awaiting_appeal'
  state.updated_at = new Date().toISOString()
  workspace.students[state.student_key] = state
  const classState = workspace.classes[state.class_key]
  classState.status = deriveClassStatus(classState.student_keys.map((key) => workspace.students[key]))
  classState.updated_at = new Date().toISOString()
  workspace.revision += 1
  const event: CounselorAuditEvent = {
    schema_version: 1, event_id: crypto.randomUUID(), subject_type: 'appeal', subject_id: manifest.appeal_id,
    action: 'appeal_resubmitted', previous_status: 'awaiting_appeal', next_status: state.status,
    actor_id: 'local-student', actor_role: 'student', source_revision_id: revisionId, created_at: new Date().toISOString(),
  }
  await writeJsonAtomic(students, `${encodeURIComponent(state.student_key)}.json`, state)
  await writeJsonAtomic(events, `${event.event_id}.json`, event)
  await saveCounselorWorkspace(root, workspace)
  return { state, revision, adjudications: state.adjudication_ids.map((id) => workspace.adjudications[id]).filter(Boolean) }
}

export async function saveCounselorPublicationSnapshot(
  root: FileSystemDirectoryHandle,
  workspace: CounselorWorkspaceState,
  blob: Blob,
  classKeys: string[],
  selectedStudents: CounselorLoadedStudent[],
  ruleVersion: string,
  sortBy?: CounselorPublicationSort,
): Promise<CounselorPublicationSnapshot> {
  const snapshot: CounselorPublicationSnapshot = {
    schema_version: 1, snapshot_id: crypto.randomUUID(), class_keys: [...classKeys].sort(),
    student_revision_ids: selectedStudents.map((student) => student.revision.revision_id).sort(),
    adjudication_ids: selectedStudents.flatMap((student) => student.adjudications.filter((decision) => !['superseded', 'conflicted'].includes(decision.status)).map((decision) => decision.adjudication_id)).sort(),
    rule_version: ruleVersion, sort_by: sortBy, file_sha256: await sha256File(blob), file_size: blob.size, created_at: new Date().toISOString(),
  }
  const { publications, events } = await ensureMetaDirectories(root)
  await writeJsonAtomic(publications, `${snapshot.snapshot_id}.json`, snapshot)
  const event: CounselorAuditEvent = {
    schema_version: 1, event_id: crypto.randomUUID(), subject_type: 'publication', subject_id: snapshot.snapshot_id,
    action: 'publication_generated', actor_id: 'local-counselor', actor_role: 'counselor', created_at: snapshot.created_at,
  }
  await writeJsonAtomic(events, `${event.event_id}.json`, event)
  workspace.revision += 1
  await saveCounselorWorkspace(root, workspace)
  return snapshot
}
