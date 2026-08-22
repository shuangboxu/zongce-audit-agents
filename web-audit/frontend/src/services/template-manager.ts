import type { FillProject, TemplateSetInspection } from '../types/assistant'
import { ensureWritePermission, sha256File } from './local-project'

export const LOCAL_TEMPLATE_DIRECTORY = '填写助手模板'

async function writeTemplate(directory: FileSystemDirectoryHandle, name: string, file: File): Promise<File> {
  const handle = await directory.getFileHandle(name, { create: true })
  const writable = await handle.createWritable()
  try {
    await writable.write(file)
    await writable.close()
  } catch (error) {
    try { await writable.abort() } catch { /* createWritable uses an atomic temporary file */ }
    throw error
  }
  return handle.getFile()
}

export async function saveCustomTemplateSet(
  projectDirectory: FileSystemDirectoryHandle,
  files: { table1: File; table2: File },
  inspection: TemplateSetInspection,
): Promise<NonNullable<FillProject['custom_templates']>> {
  if (!await ensureWritePermission(projectDirectory)) throw new Error('本地文件夹写入权限已失效，请重新授权。')
  const directory = await projectDirectory.getDirectoryHandle(LOCAL_TEMPLATE_DIRECTORY, { create: true })
  const savedTable1 = await writeTemplate(directory, 'table1.xlsx', files.table1)
  const savedTable2 = await writeTemplate(directory, 'table2.xlsx', files.table2)
  const [table1Hash, table2Hash] = await Promise.all([sha256File(savedTable1), sha256File(savedTable2)])
  if (table1Hash !== inspection.templates.table1.sha256 || table2Hash !== inspection.templates.table2.sha256) {
    throw new Error('自定义模板写入本地后校验失败，请重新选择。')
  }
  const selectedAt = new Date().toISOString()
  return {
    table1: { name: files.table1.name, local_name: 'table1.xlsx', sha256: table1Hash, selected_at: selectedAt },
    table2: { name: files.table2.name, local_name: 'table2.xlsx', sha256: table2Hash, selected_at: selectedAt },
  }
}

export async function loadCustomTemplateSet(
  projectDirectory: FileSystemDirectoryHandle,
  project: FillProject,
): Promise<{ table1?: File; table2?: File }> {
  const metadata = project.custom_templates
  if (!metadata || (!metadata.table1 && !metadata.table2)) return {}
  let directory: FileSystemDirectoryHandle
  try {
    directory = await projectDirectory.getDirectoryHandle(LOCAL_TEMPLATE_DIRECTORY)
  } catch {
    throw new Error(`本地缺少“${LOCAL_TEMPLATE_DIRECTORY}”文件夹，请重新选择项目模板。`)
  }
  const result: { table1?: File; table2?: File } = {}
  for (const kind of ['table1', 'table2'] as const) {
    const item = metadata[kind]
    if (!item) continue
    if (!item.local_name) throw new Error('该项目的旧版自定义模板未保存到本地，请重新选择模板。')
    let file: File
    try {
      file = await (await directory.getFileHandle(item.local_name)).getFile()
    } catch {
      throw new Error(`本地缺少${kind === 'table1' ? '表1' : '表2'}模板，请重新选择项目模板。`)
    }
    if (await sha256File(file) !== item.sha256) {
      throw new Error(`本地${kind === 'table1' ? '表1' : '表2'}模板已被修改，请重新校验并选择。`)
    }
    result[kind] = file
  }
  return result
}
