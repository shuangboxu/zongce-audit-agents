import type { CategoryKey, FillProject, ProjectEntry, ProofReference } from '../types/assistant'
import { sha256File } from './local-project'

const ALLOWED_EXTENSIONS = new Set(['.pdf', '.jpg', '.jpeg', '.png', '.webp', '.doc', '.docx', '.xls', '.xlsx'])
const IMAGE_EXTENSIONS = new Set(['.jpg', '.jpeg', '.png', '.webp'])
const MAX_PROOF_BYTES = 30 * 1024 * 1024
const LOG_NAME = '.zc-rename-log.json'

type IterableDirectory = FileSystemDirectoryHandle & {
  values(): AsyncIterableIterator<FileSystemHandle>
}

function extension(name: string): string {
  const index = name.lastIndexOf('.')
  return index >= 0 ? name.slice(index).toLowerCase() : ''
}

function safeExtension(file: File): string {
  const suffix = extension(file.name)
  if (!ALLOWED_EXTENSIONS.has(suffix)) throw new Error(`不支持 ${suffix || '无扩展名'} 材料。`)
  if (!file.size) throw new Error('证明材料不能为空。')
  if (file.size > MAX_PROOF_BYTES) throw new Error('单份证明材料不能超过 30 MB。')
  return suffix
}

async function copyBlob(directory: FileSystemDirectoryHandle, name: string, blob: Blob): Promise<void> {
  const target = await directory.getFileHandle(name, { create: true })
  const writable = await target.createWritable()
  await writable.write(blob)
  await writable.close()
}

async function readFile(directory: FileSystemDirectoryHandle, name: string): Promise<File> {
  return (await directory.getFileHandle(name)).getFile()
}

async function hasFile(directory: FileSystemDirectoryHandle, name: string): Promise<boolean> {
  try { await directory.getFileHandle(name); return true } catch { return false }
}

async function existingNames(directory: FileSystemDirectoryHandle): Promise<Set<string>> {
  const result = new Set<string>()
  const iterable = directory as IterableDirectory
  if (typeof iterable.values !== 'function') return result
  for await (const handle of iterable.values()) if (handle.kind === 'file') result.add(handle.name)
  return result
}

function entriesInProofOrder(project: FillProject): Array<{ category: CategoryKey; entry: ProjectEntry; index: number }> {
  const result: Array<{ category: CategoryKey; entry: ProjectEntry; index: number }> = []
  const simple: CategoryKey[] = ['b1', 'c1', 'c2', 'c3', 'c4']
  simple.forEach((category) => project.entries[category].filter((entry) => !entry.excluded_from_scoring).forEach((entry, index) => result.push({ category, entry, index: index + 1 })))
  let b2Index = 0
  for (const category of ['b2', 'academic'] as CategoryKey[]) {
    project.entries[category].filter((entry) => !entry.excluded_from_scoring).forEach((entry) => result.push({ category, entry, index: ++b2Index }))
  }
  return result
}

function proofPrefix(category: CategoryKey): string {
  return category === 'academic' ? 'B2' : category.toUpperCase()
}

export function desiredProofNames(project: FillProject): Map<ProofReference, string> {
  const result = new Map<ProofReference, string>()
  for (const { category, entry, index } of entriesInProofOrder(project)) {
    const prefix = `${proofPrefix(category)}-${index}`
    entry.proofs.forEach((proof, proofIndex) => {
      const suffix = extension(proof.name || proof.original_name || '')
      result.set(proof, entry.proofs.length === 1 ? `${prefix}${suffix}` : `${prefix}-${proofIndex + 1}${suffix}`)
    })
  }
  for (const entries of Object.values(project.entries)) {
    for (const entry of entries.filter((item) => item.excluded_from_scoring)) {
      entry.proofs.forEach((proof, proofIndex) => {
        const suffix = extension(proof.name || proof.original_name || '')
        result.set(proof, `.zc-draft-${entry.id}-${proofIndex + 1}${suffix}`)
      })
    }
  }
  return result
}

async function writeLog(directory: FileSystemDirectoryHandle, payload: unknown): Promise<void> {
  await copyBlob(directory, LOG_NAME, new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }))
}

export async function synchronizeProofNames(directory: FileSystemDirectoryHandle, project: FillProject): Promise<void> {
  const desired = desiredProofNames(project)
  const moves = [...desired.entries()]
    .filter(([proof, target]) => proof.name !== target)
    .map(([proof, target], index) => ({
      proof,
      source: proof.name,
      target,
      temporary: `.zc-tmp-${project.project_id}-${index}` + extension(target),
      sha256: proof.sha256,
    }))
  if (!moves.length) return
  const existing = await existingNames(directory)
  const sources = new Set(moves.map((move) => move.source))
  for (const move of moves) {
    if (existing.has(move.target) && !sources.has(move.target)) {
      throw new Error(`材料文件 ${move.target} 已存在且来源不明，已停止重命名。`)
    }
  }
  await writeLog(directory, {
    created_at: new Date().toISOString(),
    moves: moves.map(({ source, target, temporary, sha256 }) => ({ source, target, temporary, sha256 })),
  })
  for (const move of moves) await copyBlob(directory, move.temporary, await readFile(directory, move.source))
  for (const move of moves) await directory.removeEntry(move.source)
  for (const move of moves) {
    await copyBlob(directory, move.target, await readFile(directory, move.temporary))
    await directory.removeEntry(move.temporary)
    move.proof.name = move.target
  }
  await directory.removeEntry(LOG_NAME)
}

export interface ProofRenameRecovery {
  recovered: number
  cleaned: number
  unresolved: string[]
  changed: boolean
}

function projectProofs(project: FillProject): ProofReference[] {
  return Object.values(project.entries).flatMap((entries) => entries.flatMap((entry) => entry.proofs))
}

export async function recoverProofRename(directory: FileSystemDirectoryHandle, project: FillProject): Promise<ProofRenameRecovery> {
  const report: ProofRenameRecovery = { recovered: 0, cleaned: 0, unresolved: [], changed: false }
  const hasLog = await hasFile(directory, LOG_NAME)
  let moves: Array<{ source: string; target: string; temporary: string; sha256?: string }> = []
  if (hasLog) {
    try {
      const log = JSON.parse(await (await readFile(directory, LOG_NAME)).text()) as { moves?: typeof moves }
      if (Array.isArray(log.moves)) moves = log.moves.filter((move) => move?.source && move?.target && move?.temporary)
    } catch {
      // An unreadable transaction log is metadata only. Keep user files and let the workspace scan classify them.
    }
  }

  const proofs = projectProofs(project)
  const currentDesiredNames = desiredProofNames(project)
  for (const move of moves) {
    const sourceReferences = proofs.filter((proof) => proof.name === move.source)
    const targetReferences = proofs.filter((proof) => proof.name === move.target)
    if (!sourceReferences.length && !targetReferences.length) {
      if (!await hasFile(directory, move.target)) {
        for (const candidate of [move.temporary, move.source]) {
          if (!await hasFile(directory, candidate)) continue
          const file = await readFile(directory, candidate)
          if (move.sha256 && await sha256File(file) !== move.sha256) continue
          await copyBlob(directory, move.target, file)
          report.recovered += 1
          report.changed = true
          break
        }
      }
      if (await hasFile(directory, move.temporary)) {
        await directory.removeEntry(move.temporary)
        report.cleaned += 1
      }
      continue
    }

    if (sourceReferences.length && !targetReferences.length
      && sourceReferences.every((proof) => currentDesiredNames.get(proof) === proof.name)) {
      if (await hasFile(directory, move.temporary)) {
        await directory.removeEntry(move.temporary)
        report.cleaned += 1
      }
      continue
    }

    if (targetReferences.length && await hasFile(directory, move.target)) {
      if (await hasFile(directory, move.temporary)) {
        await directory.removeEntry(move.temporary)
        report.cleaned += 1
      }
      continue
    }

    const expectedHash = move.sha256 || sourceReferences[0]?.sha256 || targetReferences[0]?.sha256 || ''
    const candidates = [move.temporary, move.source]
    let candidate = ''
    for (const name of candidates) {
      if (!await hasFile(directory, name)) continue
      const file = await readFile(directory, name)
      if (!expectedHash || await sha256File(file) === expectedHash) {
        candidate = name
        break
      }
    }
    if (!candidate) {
      report.unresolved.push(move.target)
      continue
    }
    await copyBlob(directory, move.target, await readFile(directory, candidate))
    sourceReferences.forEach((proof) => { proof.name = move.target })
    if (move.temporary !== move.target && await hasFile(directory, move.temporary)) await directory.removeEntry(move.temporary)
    if (candidate === move.source && move.source !== move.target && !projectProofs(project).some((proof) => proof.name === move.source)
      && await hasFile(directory, move.source)) await directory.removeEntry(move.source)
    report.recovered += 1
    report.changed = true
  }
  if (hasLog && await hasFile(directory, LOG_NAME)) {
    await directory.removeEntry(LOG_NAME)
    report.cleaned += 1
  }
  const referenced = new Set(projectProofs(project).map((proof) => proof.name))
  for (const name of await existingNames(directory)) {
    if ((name.startsWith('.zc-tmp-') || name.startsWith('.zc-incoming-')) && !referenced.has(name)) {
      await directory.removeEntry(name)
      report.cleaned += 1
    }
  }
  report.changed = report.changed || report.cleaned > 0
  return report
}

export async function addProofFiles(
  projectDirectory: FileSystemDirectoryHandle,
  project: FillProject,
  entry: ProjectEntry,
  files: File[],
): Promise<void> {
  if (!files.length) return
  const proofDirectory = await projectDirectory.getDirectoryHandle('证明材料', { create: true })
  const prepared = await Promise.all(files.map(async (file) => ({ file, suffix: safeExtension(file), sha256: await sha256File(file) })))
  const added: ProofReference[] = []
  for (const { file, suffix, sha256 } of prepared) {
    const temporaryName = `.zc-incoming-${crypto.randomUUID()}${suffix}`
    await copyBlob(proofDirectory, temporaryName, file)
    const proof = {
      name: temporaryName,
      original_name: file.name,
      type: file.type || 'application/octet-stream',
      size: file.size,
      sha256,
    }
    entry.proofs.push(proof)
    added.push(proof)
  }
  try {
    await synchronizeProofNames(proofDirectory, project)
  } catch (error) {
    if (error instanceof Error && error.message.includes('来源不明')) {
      for (const proof of added) if (await hasFile(proofDirectory, proof.name)) await proofDirectory.removeEntry(proof.name)
      entry.proofs.splice(entry.proofs.length - added.length, added.length)
    }
    throw error
  }
}

export async function removeProof(
  projectDirectory: FileSystemDirectoryHandle,
  project: FillProject,
  entry: ProjectEntry,
  proof: ProofReference,
): Promise<void> {
  const proofDirectory = await projectDirectory.getDirectoryHandle('证明材料', { create: true })
  const index = entry.proofs.indexOf(proof)
  if (index < 0) return
  const removedName = proof.name
  entry.proofs.splice(index, 1)
  await synchronizeProofNames(proofDirectory, project)
  try { await proofDirectory.removeEntry(removedName) } catch (error) {
    if (!(error instanceof DOMException && error.name === 'NotFoundError')) throw error
  }
}

export async function replaceProofFile(
  projectDirectory: FileSystemDirectoryHandle,
  project: FillProject,
  entry: ProjectEntry,
  proof: ProofReference,
  file: File,
): Promise<void> {
  const suffix = safeExtension(file)
  const proofDirectory = await projectDirectory.getDirectoryHandle('证明材料', { create: true })
  const oldName = proof.name
  const next = {
    original_name: file.name,
    type: file.type || 'application/octet-stream',
    size: file.size,
    sha256: await sha256File(file),
  }
  if (extension(oldName) === suffix) {
    await copyBlob(proofDirectory, oldName, file)
    Object.assign(proof, next)
    return
  }
  const temporaryName = `.zc-incoming-${crypto.randomUUID()}${suffix}`
  await copyBlob(proofDirectory, temporaryName, file)
  proof.name = temporaryName
  Object.assign(proof, next)
  try {
    await synchronizeProofNames(proofDirectory, project)
    if (oldName !== proof.name && await hasFile(proofDirectory, oldName)) await proofDirectory.removeEntry(oldName)
  } catch (error) {
    proof.name = oldName
    if (await hasFile(proofDirectory, temporaryName)) await proofDirectory.removeEntry(temporaryName)
    throw error
  }
}

export async function overwriteProofImage(
  projectDirectory: FileSystemDirectoryHandle,
  proof: ProofReference,
  file: File,
  marking: NonNullable<ProofReference['marking']>,
): Promise<void> {
  const suffix = safeExtension(file)
  if (!IMAGE_EXTENSIONS.has(suffix) || extension(proof.name) !== suffix) throw new Error('标记后的图片格式与原图不一致。')
  const proofDirectory = await projectDirectory.getDirectoryHandle('证明材料', { create: true })
  const original = await readFile(proofDirectory, proof.name)
  const next = {
    type: file.type || proof.type,
    size: file.size,
    sha256: await sha256File(file),
    marking,
  }
  try {
    await copyBlob(proofDirectory, proof.name, file)
    Object.assign(proof, next)
  } catch (error) {
    await copyBlob(proofDirectory, proof.name, original)
    throw error
  }
}

export async function moveProof(
  projectDirectory: FileSystemDirectoryHandle,
  project: FillProject,
  entry: ProjectEntry,
  proof: ProofReference,
  direction: -1 | 1,
): Promise<void> {
  const index = entry.proofs.indexOf(proof)
  const target = index + direction
  if (index < 0 || target < 0 || target >= entry.proofs.length) return
  entry.proofs.splice(target, 0, entry.proofs.splice(index, 1)[0])
  const proofDirectory = await projectDirectory.getDirectoryHandle('证明材料', { create: true })
  try {
    await synchronizeProofNames(proofDirectory, project)
  } catch (error) {
    entry.proofs.splice(index, 0, entry.proofs.splice(target, 1)[0])
    throw error
  }
}

export async function removeEntryProofs(projectDirectory: FileSystemDirectoryHandle, entry: ProjectEntry): Promise<void> {
  const proofDirectory = await projectDirectory.getDirectoryHandle('证明材料', { create: true })
  const names = entry.proofs.map((proof) => proof.name)
  entry.proofs = []
  for (const name of names) {
    try { await proofDirectory.removeEntry(name) } catch (error) {
      if (!(error instanceof DOMException && error.name === 'NotFoundError')) throw error
    }
  }
}

export interface ProofWorkspaceIssue {
  id: string
  kind: 'missing' | 'modified' | 'untracked'
  name: string
  message: string
  entryId?: string
  proofName?: string
  expectedSha256?: string
  recoverySourceName?: string
  targetEntryId?: string
  targetLabel?: string
}

function proofTarget(project: FillProject, name: string): { entry: ProjectEntry; label: string } | null {
  const match = /^(B1|B2|C1|C2|C3|C4)-(\d+)(?:-\d+)?\.[^.]+$/i.exec(name)
  if (!match) return null
  const prefix = match[1].toUpperCase()
  const index = Number(match[2])
  const target = entriesInProofOrder(project).find((item) => proofPrefix(item.category) === prefix && item.index === index)
  return target ? { entry: target.entry, label: `${prefix}-${index}` } : null
}

function entryProof(project: FillProject, entryId?: string, proofName?: string): { entry: ProjectEntry; proof: ProofReference } | null {
  for (const entries of Object.values(project.entries)) {
    const entry = entries.find((item) => item.id === entryId)
    const proof = entry?.proofs.find((item) => item.name === proofName)
    if (entry && proof) return { entry, proof }
  }
  return null
}

async function synchronizeWhenComplete(
  projectDirectory: FileSystemDirectoryHandle,
  project: FillProject,
): Promise<void> {
  const directory = await projectDirectory.getDirectoryHandle('证明材料', { create: true })
  for (const proof of projectProofs(project)) if (!await hasFile(directory, proof.name)) return
  await synchronizeProofNames(directory, project)
}

export async function inspectProofWorkspace(
  projectDirectory: FileSystemDirectoryHandle,
  project: FillProject,
): Promise<ProofWorkspaceIssue[]> {
  const issues: ProofWorkspaceIssue[] = []
  const directory = await projectDirectory.getDirectoryHandle('证明材料', { create: true })
  const trackedNames = new Set<string>()
  for (const { category, entry, index } of entriesInProofOrder(project)) {
    for (const proof of entry.proofs) {
      trackedNames.add(proof.name)
      try {
        const file = await readFile(directory, proof.name)
        const changed = file.size !== proof.size || await sha256File(file) !== proof.sha256
        if (changed) issues.push({
          id: `modified:${entry.id}:${proof.name}`,
          kind: 'modified', name: proof.name, entryId: entry.id, proofName: proof.name,
          message: `${proofPrefix(category)}-${index} 的材料内容与项目记录不同。`,
        })
      } catch {
        issues.push({
          id: `missing:${entry.id}:${proof.name}`,
          kind: 'missing', name: proof.name, entryId: entry.id, proofName: proof.name,
          expectedSha256: proof.sha256,
          message: `${proofPrefix(category)}-${index} 找不到这份材料。`,
        })
      }
    }
  }
  for (const entry of Object.values(project.entries).flat().filter((item) => item.excluded_from_scoring)) {
    for (const proof of entry.proofs) {
      trackedNames.add(proof.name)
      try {
        const file = await readFile(directory, proof.name)
        if (file.size !== proof.size || await sha256File(file) !== proof.sha256) issues.push({
          id: `modified:${entry.id}:${proof.name}`, kind: 'modified', name: proof.name,
          entryId: entry.id, proofName: proof.name, message: '草稿材料内容与项目记录不同。',
        })
      } catch {
        issues.push({
          id: `missing:${entry.id}:${proof.name}`, kind: 'missing', name: proof.name,
          entryId: entry.id, proofName: proof.name, expectedSha256: proof.sha256,
          message: '草稿记录中的材料文件不存在。',
        })
      }
    }
  }
  for (const name of await existingNames(directory)) {
    if (trackedNames.has(name) || name === LOG_NAME || name.startsWith('.zc-')) continue
    const file = await readFile(directory, name)
    const hash = file.size ? await sha256File(file) : ''
    const renamedMissing = issues.find((issue) => issue.kind === 'missing' && issue.expectedSha256
      && issue.expectedSha256 === hash && !issue.recoverySourceName)
    if (renamedMissing) {
      renamedMissing.recoverySourceName = name
      renamedMissing.message = `原文件名不存在，但找到了内容相同的 ${name}。`
      continue
    }
    const target = proofTarget(project, name)
    issues.push({
      id: `untracked:${name}`, kind: 'untracked', name,
      targetEntryId: target?.entry.id, targetLabel: target?.label,
      message: target ? `文件未记录在项目中，可以恢复关联到 ${target.label}。` : '文件未关联到任何项目，不会进入最终压缩包。',
    })
  }
  return issues
}

export async function restoreMissingProofFile(
  projectDirectory: FileSystemDirectoryHandle,
  project: FillProject,
  issue: ProofWorkspaceIssue,
): Promise<void> {
  const found = entryProof(project, issue.entryId, issue.proofName)
  if (!found || !issue.recoverySourceName) throw new Error('没有找到可用于恢复的同内容文件。')
  const directory = await projectDirectory.getDirectoryHandle('证明材料', { create: true })
  const source = await readFile(directory, issue.recoverySourceName)
  if (issue.expectedSha256 && await sha256File(source) !== issue.expectedSha256) throw new Error('候选文件内容已经变化，请重新检查材料。')
  await copyBlob(directory, found.proof.name, source)
  if (issue.recoverySourceName !== found.proof.name) await directory.removeEntry(issue.recoverySourceName)
  await synchronizeWhenComplete(projectDirectory, project)
}

export async function acceptModifiedProof(
  projectDirectory: FileSystemDirectoryHandle,
  project: FillProject,
  issue: ProofWorkspaceIssue,
): Promise<void> {
  const found = entryProof(project, issue.entryId, issue.proofName)
  if (!found) return
  const file = await proofFile(projectDirectory, found.proof.name)
  found.proof.size = file.size
  found.proof.type = file.type || found.proof.type || 'application/octet-stream'
  found.proof.sha256 = await sha256File(file)
  found.proof.marking = undefined
}

export async function removeMissingProofReference(
  projectDirectory: FileSystemDirectoryHandle,
  project: FillProject,
  issue: ProofWorkspaceIssue,
): Promise<void> {
  const found = entryProof(project, issue.entryId, issue.proofName)
  if (!found) return
  found.entry.proofs.splice(found.entry.proofs.indexOf(found.proof), 1)
  await synchronizeWhenComplete(projectDirectory, project)
}

export async function adoptUntrackedProof(
  projectDirectory: FileSystemDirectoryHandle,
  project: FillProject,
  issue: ProofWorkspaceIssue,
): Promise<void> {
  const target = Object.values(project.entries).flat().find((entry) => entry.id === issue.targetEntryId)
  if (!target) throw new Error('无法判断新增材料对应的项目，请在对应项目中重新拖入。')
  const file = await proofFile(projectDirectory, issue.name)
  safeExtension(file)
  if (target.proofs.some((proof) => proof.name === issue.name)) return
  target.proofs.push({
    name: issue.name,
    original_name: file.name,
    type: file.type || 'application/octet-stream',
    size: file.size,
    sha256: await sha256File(file),
  })
  await synchronizeWhenComplete(projectDirectory, project)
}

export async function removeUntrackedProof(
  projectDirectory: FileSystemDirectoryHandle,
  issue: ProofWorkspaceIssue,
): Promise<void> {
  const directory = await projectDirectory.getDirectoryHandle('证明材料', { create: true })
  try { await directory.removeEntry(issue.name) } catch (error) {
    if (!(error instanceof DOMException && error.name === 'NotFoundError')) throw error
  }
}

export async function checkProofFiles(projectDirectory: FileSystemDirectoryHandle, project: FillProject): Promise<string[]> {
  return (await inspectProofWorkspace(projectDirectory, project))
    .filter((issue) => issue.kind !== 'untracked')
    .map((issue) => `${issue.message}（${issue.name}）`)
}

export async function proofFile(projectDirectory: FileSystemDirectoryHandle, name: string): Promise<File> {
  const directory = await projectDirectory.getDirectoryHandle('证明材料')
  return readFile(directory, name)
}

export async function reuseProofFiles(
  projectDirectory: FileSystemDirectoryHandle,
  project: FillProject,
  source: ProjectEntry,
  target: ProjectEntry,
  sourceProofs?: ProofReference[],
): Promise<number> {
  const projectEntries = Object.values(project.entries).flat()
  const currentSource = projectEntries.find((entry) => entry.id === source.id) || source
  const currentTarget = projectEntries.find((entry) => entry.id === target.id) || target
  const proofs = sourceProofs ?? currentSource.proofs
  if (currentSource.id === currentTarget.id || !proofs.length) return 0
  const existingHashes = new Set(currentTarget.proofs.map((proof) => proof.sha256).filter(Boolean))
  const missing = proofs.filter((proof) => !existingHashes.has(proof.sha256))
  if (!missing.length) return 0
  const files: File[] = []
  for (const proof of missing) files.push(await proofFile(projectDirectory, proof.name))
  await addProofFiles(projectDirectory, project, currentTarget, files)
  return files.length
}
