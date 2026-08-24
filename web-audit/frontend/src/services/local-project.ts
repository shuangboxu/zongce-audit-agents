import type { AssistantManifest, AssistantSchema, FillProject, ProjectTemplateSelection, WorkspaceMode } from '../types/assistant'

const DATABASE_NAME = 'zongce-fill-assistant'
const STORE_NAME = 'handles'
const LAST_HANDLE_KEY = 'last-project-directory'
const BACKUP_SUFFIX = '.bak'
const CURRENT_SCHEMA_VERSION = 1
const CATEGORY_KEYS = ['b1', 'b2', 'academic', 'c1', 'c2', 'c3', 'c4'] as const

type PermissionDirectoryHandle = FileSystemDirectoryHandle & {
  queryPermission(options: { mode: 'readwrite' }): Promise<PermissionState>
  requestPermission(options: { mode: 'readwrite' }): Promise<PermissionState>
}

function cloneJson<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

export function parseStudentDirectoryName(directoryName: string): { name: string; student_id: string } | null {
  const matched = directoryName.trim().match(/^(.+?)\s*[+＋_\-—]\s*(\d{6,20})$/)
  const name = matched?.[1]?.trim()
  return name && matched ? { name, student_id: matched[2] } : null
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

export async function rememberDirectory(handle: FileSystemDirectoryHandle): Promise<void> {
  const database = await openDatabase()
  await new Promise<void>((resolve, reject) => {
    const transaction = database.transaction(STORE_NAME, 'readwrite')
    transaction.objectStore(STORE_NAME).put(handle, LAST_HANDLE_KEY)
    transaction.oncomplete = () => resolve()
    transaction.onerror = () => reject(transaction.error)
  })
  database.close()
}

export async function rememberedDirectory(): Promise<FileSystemDirectoryHandle | null> {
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

export async function forgetRememberedDirectory(): Promise<void> {
  const database = await openDatabase()
  await new Promise<void>((resolve, reject) => {
    const transaction = database.transaction(STORE_NAME, 'readwrite')
    transaction.objectStore(STORE_NAME).delete(LAST_HANDLE_KEY)
    transaction.oncomplete = () => resolve()
    transaction.onerror = () => reject(transaction.error)
  })
  database.close()
}

export function supportsFolderWorkspace(): boolean {
  return typeof window.showDirectoryPicker === 'function' && typeof indexedDB !== 'undefined'
}

export async function chooseProjectDirectory(): Promise<FileSystemDirectoryHandle> {
  if (!window.showDirectoryPicker) throw new Error('当前浏览器不支持持续写入本地文件夹。')
  const handle = await window.showDirectoryPicker({ id: 'zongce-fill-project', mode: 'readwrite' })
  await ensureWritePermission(handle, true)
  await rememberDirectory(handle)
  return handle
}

export async function ensureWritePermission(handle: FileSystemDirectoryHandle, request = false): Promise<boolean> {
  const permissionHandle = handle as PermissionDirectoryHandle
  if (typeof permissionHandle.queryPermission !== 'function') return true
  if (await permissionHandle.queryPermission({ mode: 'readwrite' }) === 'granted') return true
  if (!request) return false
  return await permissionHandle.requestPermission({ mode: 'readwrite' }) === 'granted'
}

async function sha256Text(value: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(value))
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

export async function sha256File(file: Blob): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

async function projectChecksum(project: object): Promise<string> {
  const copy = cloneJson(project)
  delete (copy as { checksum?: string }).checksum
  return sha256Text(JSON.stringify(copy))
}

async function writeText(directory: FileSystemDirectoryHandle, name: string, value: string): Promise<void> {
  const handle = await directory.getFileHandle(name, { create: true })
  const writable = await handle.createWritable()
  await writable.write(value)
  await writable.close()
}

async function readText(directory: FileSystemDirectoryHandle, name: string): Promise<string | null> {
  try {
    const handle = await directory.getFileHandle(name)
    return await (await handle.getFile()).text()
  } catch (error) {
    if (error instanceof DOMException && error.name === 'NotFoundError') return null
    throw error
  }
}

export function migrateProjectPayload(raw: unknown): FillProject | null {
  if (!raw || typeof raw !== 'object') return null
  const source = raw as Record<string, unknown>
  const version = Number(source.schema_version ?? 0)
  if (![0, CURRENT_SCHEMA_VERSION].includes(version)) return null
  const sourceStudent = source.student && typeof source.student === 'object' ? source.student as Record<string, unknown> : {}
  const sourceEntries = source.entries && typeof source.entries === 'object' ? source.entries as Record<string, unknown> : {}
  const entries = Object.fromEntries(CATEGORY_KEYS.map((key) => {
    const category = Array.isArray(sourceEntries[key]) ? sourceEntries[key] as Array<Record<string, unknown>> : []
    return [key, category.filter((item) => item && typeof item === 'object').map((item) => ({
      id: typeof item.id === 'string' && item.id ? item.id : crypto.randomUUID(),
      values: item.values && typeof item.values === 'object' ? cloneJson(item.values) as FillProject['entries']['b1'][number]['values'] : {},
      proofs: Array.isArray(item.proofs) ? item.proofs.filter((proof) => proof && typeof proof === 'object').map((proof) => {
        const value = proof as Record<string, unknown>
        return {
          name: String(value.name || ''),
          type: String(value.type || 'application/octet-stream'),
          size: Number(value.size || 0),
          sha256: String(value.sha256 || ''),
          ...(value.original_name ? { original_name: String(value.original_name) } : {}),
        }
      }) : [],
      catalog_event_id: String(item.catalog_event_id || ''),
      ...(item.catalog_event_name ? { catalog_event_name: String(item.catalog_event_name) } : {}),
      ...(item.event_match_status === 'matched' || item.event_match_status === 'unlisted'
        ? { event_match_status: item.event_match_status } : {}),
      ...(item.unlisted_event_acknowledged ? { unlisted_event_acknowledged: true } : {}),
      ...(item.b1_resolution ? { b1_resolution: item.b1_resolution as FillProject['entries']['b1'][number]['b1_resolution'] } : {}),
      ...(item.linked_b1_id ? { linked_b1_id: String(item.linked_b1_id) } : {}),
      ...(typeof item.reuse_linked_b1_proofs === 'boolean'
        ? { reuse_linked_b1_proofs: item.reuse_linked_b1_proofs }
        : item.linked_b1_id ? { reuse_linked_b1_proofs: true } : {}),
      ...(typeof item.linked_proofs_initialized === 'boolean'
        ? { linked_proofs_initialized: item.linked_proofs_initialized } : {}),
      ...(item.excluded_from_scoring ? { excluded_from_scoring: true } : {}),
      ...(item.validation_status ? { validation_status: item.validation_status as FillProject['entries']['b1'][number]['validation_status'] } : {}),
      ...(item.catalog_review && typeof item.catalog_review === 'object'
        ? { catalog_review: cloneJson(item.catalog_review) as NonNullable<FillProject['entries']['b1'][number]['catalog_review']> }
        : {}),
    }))]
  })) as FillProject['entries']
  const now = new Date().toISOString()
  return {
    schema_version: CURRENT_SCHEMA_VERSION,
    app_version: String(source.app_version || '0.2.0'),
    project_id: String(source.project_id || crypto.randomUUID()),
    created_at: String(source.created_at || now),
    updated_at: String(source.updated_at || now),
    template_version: String(source.template_version || '2025-v1'),
    template_hashes: source.template_hashes && typeof source.template_hashes === 'object'
      ? cloneJson(source.template_hashes) as Record<string, string> : {},
    rule_version: String(source.rule_version || ''),
    catalog_version: String(source.catalog_version || ''),
    student: {
      term: String(sourceStudent.term || ''), name: String(sourceStudent.name || ''),
      student_id: String(sourceStudent.student_id || ''), grade: String(sourceStudent.grade || ''),
      class_name: String(sourceStudent.class_name || ''), major: String(sourceStudent.major || ''),
      advisor: String(sourceStudent.advisor || ''),
    },
    entries,
    ...(source.template_selection && typeof source.template_selection === 'object'
      ? { template_selection: cloneJson(source.template_selection) as FillProject['template_selection'] } : {}),
    ...(source.custom_templates && typeof source.custom_templates === 'object'
      ? { custom_templates: cloneJson(source.custom_templates) as FillProject['custom_templates'] } : {}),
    ...(source.generation && typeof source.generation === 'object'
      ? { generation: cloneJson(source.generation) as FillProject['generation'] } : {}),
    ...(source.appeal && typeof source.appeal === 'object'
      ? { appeal: cloneJson(source.appeal) as FillProject['appeal'] } : {}),
  }
}

async function validProjectText(text: string | null): Promise<FillProject | null> {
  if (!text) return null
  try {
    const raw = JSON.parse(text) as Record<string, unknown>
    if (!raw || typeof raw !== 'object') return null
    if (raw.checksum && await projectChecksum(raw) !== raw.checksum) return null
    const project = migrateProjectPayload(raw)
    if (!project) return null
    project.checksum = await projectChecksum(project)
    return project
  } catch {
    return null
  }
}

export async function saveProject(directory: FileSystemDirectoryHandle, project: FillProject, filename: string): Promise<FillProject> {
  if (!await ensureWritePermission(directory)) throw new Error('本地文件夹写入权限已失效，请重新授权。')
  const previous = await readText(directory, filename)
  if (previous && await validProjectText(previous)) await writeText(directory, filename + BACKUP_SUFFIX, previous)
  const saved = cloneJson(project)
  saved.updated_at = new Date().toISOString()
  saved.checksum = await projectChecksum(saved)
  await writeText(directory, filename, JSON.stringify(saved, null, 2))
  return saved
}

export async function saveProjectRecoveryPoint(
  directory: FileSystemDirectoryHandle,
  project: FillProject,
  filename: string,
): Promise<string> {
  if (!await ensureWritePermission(directory)) throw new Error('本地文件夹写入权限已失效，请重新授权。')
  const timestamp = new Date().toISOString().replace(/[:.]/g, '-').replace('T', '_').replace('Z', '')
  const recoveryName = `${filename}.restore-${timestamp}.json`
  const snapshot = cloneJson(project)
  snapshot.checksum = await projectChecksum(snapshot)
  await writeText(directory, recoveryName, JSON.stringify(snapshot, null, 2))
  return recoveryName
}

export async function loadProject(directory: FileSystemDirectoryHandle, filename: string): Promise<{ project: FillProject; recovered: boolean }> {
  const primary = await validProjectText(await readText(directory, filename))
  if (primary) return { project: primary, recovered: false }
  const backup = await validProjectText(await readText(directory, filename + BACKUP_SUFFIX))
  if (backup) return { project: backup, recovered: true }
  throw new Error(`文件夹内没有可恢复的 ${filename}。`)
}

export function createProject(schema: AssistantSchema, manifest: AssistantManifest, catalogVersion: string): FillProject {
  const now = new Date().toISOString()
  const onlyOption = (key: 'term' | 'grade') => schema.profile_fields?.[key]?.options?.length === 1
    ? schema.profile_fields[key].options![0]
    : ''
  return {
    schema_version: schema.schema_version,
    app_version: '0.2.0',
    project_id: crypto.randomUUID(),
    created_at: now,
    updated_at: now,
    template_version: schema.template_version,
    template_hashes: {
      table1: manifest.files.table1.sha256,
      table2: manifest.files.table2.sha256,
      schema: manifest.files.schema.sha256,
    },
    rule_version: schema.rule_version,
    catalog_version: catalogVersion,
    template_selection: templateSelectionFromSchema(schema, 'default'),
    student: { term: onlyOption('term'), name: '', student_id: '', grade: onlyOption('grade'), class_name: '', major: '', advisor: '' },
    entries: { b1: [], b2: [], academic: [], c1: [], c2: [], c3: [], c4: [] },
  }
}

export function templateSelectionFromSchema(
  schema: AssistantSchema,
  source: ProjectTemplateSelection['source'],
): ProjectTemplateSelection {
  return {
    source,
    confirmed_at: new Date().toISOString(),
    terms: [...(schema.profile_fields?.term?.options || [])],
    grades: [...(schema.profile_fields?.grade?.options || [])],
    class_names: [...(schema.profile_fields?.class_name?.options || [])],
    majors: [...(schema.profile_fields?.major?.options || [])],
    advisors: [...(schema.profile_fields?.advisor?.options || [])],
    profile_rules: cloneJson(schema.profile_rules?.items || []),
  }
}

export function schemaForProject(schema: AssistantSchema, project: FillProject | null): AssistantSchema {
  if (project?.appeal) {
    const effective = cloneJson(schema)
    for (const key of ['term', 'grade', 'class_name', 'major', 'advisor'] as const) {
      const field = effective.profile_fields?.[key]
      const value = project.student[key]
      if (field && value && !field.options?.includes(value)) field.options = [...(field.options || []), value]
    }
    if (effective.profile_rules && !effective.profile_rules.items.some((item) => item.class_name === project.student.class_name)) {
      effective.profile_rules.items.push({
        class_name: project.student.class_name, advisor: project.student.advisor, major: project.student.major, term: project.student.term,
      })
      effective.profile_rules.class_names.push(project.student.class_name)
      effective.profile_rules.advisors.push(project.student.advisor)
      effective.profile_rules.majors = [...(effective.profile_rules.majors || []), project.student.major]
    }
    return effective
  }
  const selection = project?.template_selection
  if (!selection) return schema
  const effective = cloneJson(schema)
  if (effective.profile_fields) {
    effective.profile_fields.term.options = [...selection.terms]
    effective.profile_fields.grade.options = [...selection.grades]
    effective.profile_fields.class_name.options = [...selection.class_names]
    effective.profile_fields.major.options = [...selection.majors]
    effective.profile_fields.advisor.options = [...selection.advisors]
  }
  effective.profile_rules = {
    source: selection.source === 'custom' ? '本地自定义表2' : (schema.profile_rules?.source || '默认表2'),
    items: cloneJson(selection.profile_rules),
    class_names: [...selection.class_names],
    advisors: [...selection.advisors],
    majors: [...selection.majors],
  }
  return effective
}

export function migrateProjectTemplateSelection(schema: AssistantSchema, project: FillProject): boolean {
  if (project.appeal) return false
  let changed = false
  if (!project.template_selection && !project.custom_templates) {
    project.template_selection = templateSelectionFromSchema(schema, 'default')
    changed = true
  } else if (project.template_selection?.source === 'default') {
    const current = project.template_selection
    const next = templateSelectionFromSchema(schema, 'default')
    const scope = (selection: ProjectTemplateSelection) => ({
      terms: selection.terms,
      grades: selection.grades,
      class_names: selection.class_names,
      majors: selection.majors,
      advisors: selection.advisors,
      profile_rules: selection.profile_rules,
    })
    if (JSON.stringify(scope(current)) !== JSON.stringify(scope(next))) {
      project.template_selection = next
      changed = true
    }
  }
  const selection = project.template_selection
  if (!selection) return changed

  for (const key of ['term', 'grade'] as const) {
    const options = selection[key === 'term' ? 'terms' : 'grades']
    if (options.length === 1 && project.student[key] !== options[0]) {
      project.student[key] = options[0]
      changed = true
    }
  }
  return changed
}

export function downloadJson(project: FillProject, filename = '综测填写进度.zc.json'): void {
  const url = URL.createObjectURL(new Blob([JSON.stringify(project, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}

export async function importProjectFile(file: File): Promise<FillProject> {
  const parsed = await validProjectText(await file.text())
  if (!parsed) throw new Error('项目JSON损坏、校验失败或版本不受支持。')
  return parsed
}

export function workspaceLabel(mode: WorkspaceMode): string {
  return mode === 'folder' ? '已保存到本地文件夹' : '浏览器临时模式，请定期导出项目JSON'
}
