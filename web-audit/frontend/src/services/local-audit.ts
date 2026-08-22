import { downloadZip } from 'client-zip'

type DirectoryFile = File & { webkitRelativePath?: string }

function safeMember(path: string): string {
  return path.replace(/\\/g, '/').split('/').filter((part) => part && part !== '.' && part !== '..').join('/')
}

function shouldInclude(path: string): boolean {
  const lower = path.toLowerCase()
  if (lower.endsWith('.zip') || lower.endsWith('.bak') || lower.includes('.zc-rename-log') || lower.includes('.zc-tmp-')) return false
  if (lower.includes('综测填写进度.zc.')) return false
  return path.includes('表1：') || path.includes('表2：') || path.startsWith('证明材料/')
}

function extension(path: string): string {
  const name = path.split('/').at(-1) || ''
  const dot = name.lastIndexOf('.')
  return dot > 0 ? name.slice(dot).toLowerCase() : ''
}

function flattenLegacyProofMembers(inputs: Array<{ name: string; input: File }>): Array<{ name: string; input: File }> {
  const legacy = new Map<string, Array<{ member: { name: string; input: File }; index: number }>>()
  inputs.forEach((member, index) => {
    const parts = member.name.split('/')
    if (parts[0] !== '证明材料' || parts.length < 3 || !/^(?:B1|B2|C1|C2|C3|C4)-[1-9]\d*$/.test(parts[1])) return
    const items = legacy.get(parts[1]) || []
    items.push({ member, index })
    legacy.set(parts[1], items)
  })
  if (!legacy.size) return inputs
  const normalized = [...inputs]
  for (const [code, items] of legacy) {
    items.sort((left, right) => left.member.name.localeCompare(right.member.name, 'zh-CN'))
    items.forEach(({ member, index }, proofIndex) => {
      const suffix = items.length === 1 ? '' : `-${proofIndex + 1}`
      normalized[index] = { ...member, name: `证明材料/${code}${suffix}${extension(member.name)}` }
    })
  }
  return normalized
}

/** 把班长主动选择的目录转换为学生ZIP；进度、旧ZIP和临时文件不会进入上传。 */
export async function archivesFromDirectoryFiles(files: File[]): Promise<File[]> {
  const directZips = files.filter((file) => file.name.toLowerCase().endsWith('.zip'))
  const paths = files.map((file) => safeMember((file as DirectoryFile).webkitRelativePath || file.name))
  const relativePaths = paths.map((path) => path.split('/').slice(1).join('/'))
  const hasStudentDirectories = relativePaths.some((path) => {
    const parts = path.split('/')
    return parts.length >= 2 && parts[0] !== '证明材料' && !parts[0].includes('表1：') && !parts[0].includes('表2：')
  })
  if (!hasStudentDirectories && directZips.length) return directZips

  const groups = new Map<string, Array<{ name: string; input: File }>>()
  files.forEach((file, index) => {
    const fullPath = paths[index]
    const parts = fullPath.split('/')
    const root = parts.shift() || '班级材料'
    const relative = parts.join('/') || file.name
    if (file.name.toLowerCase().endsWith('.zip')) return
    const relativeParts = relative.split('/')
    const group = hasStudentDirectories ? relativeParts.shift() || root : root
    const member = relativeParts.join('/') || file.name
    if (!shouldInclude(member)) return
    const list = groups.get(group) || []
    list.push({ name: member, input: file })
    groups.set(group, list)
  })

  const archives: File[] = []
  for (const [group, inputs] of groups) {
    if (!inputs.length) continue
    const response = downloadZip(flattenLegacyProofMembers(inputs))
    archives.push(new File([await response.arrayBuffer()], `${group}.zip`, { type: 'application/zip' }))
  }
  if (!archives.length && directZips.length) return directZips
  return archives
}
