import { describe, expect, it } from 'vitest'
import { zipSync } from 'fflate'
import { CURRENT_AUDIT_PARSER_VERSION, type AuditResult } from '../types/assistant'
import {
  applyStudentDecision, auditResultHasStableIndexes, commitAuditSubmission, deleteAuditStudent, importAuditArchive, loadAuditWorkspace, loadWorkspaceStudents,
  parseAuditDirectoryName, readAuditArchive, replaceAuditArchive, restoreRevisionDirectory, revisionObjectHash, saveStudentProofLinks,
} from './audit-workspace'

class MemoryDirectoryHandle {
  readonly kind = 'directory' as const
  readonly files = new Map<string, File>()
  readonly directories = new Map<string, MemoryDirectoryHandle>()
  failFor = ''

  constructor(readonly name: string) {}
  async queryPermission() { return 'granted' as PermissionState }
  async requestPermission() { return 'granted' as PermissionState }

  async getDirectoryHandle(name: string, options?: { create?: boolean }) {
    const existing = this.directories.get(name)
    if (existing) return existing as unknown as FileSystemDirectoryHandle
    if (!options?.create) throw new DOMException('missing', 'NotFoundError')
    const created = new MemoryDirectoryHandle(name)
    this.directories.set(name, created)
    return created as unknown as FileSystemDirectoryHandle
  }

  async getFileHandle(name: string, options?: { create?: boolean }) {
    if (!this.files.has(name) && !options?.create) throw new DOMException('missing', 'NotFoundError')
    const files = this.files
    const shouldFail = () => {
      if (this.failFor !== name) return false
      this.failFor = ''
      return true
    }
    return {
      kind: 'file' as const, name,
      async getFile() {
        const file = files.get(name)
        if (!file) throw new DOMException('missing', 'NotFoundError')
        return file
      },
      async createWritable() {
        const chunks: BlobPart[] = []
        const write = async (chunk: BlobPart) => { chunks.push(chunk) }
        const close = async () => {
          if (shouldFail()) throw new Error('simulated write failure')
          const blob = new Blob(chunks)
          files.set(name, new File([blob], name, { type: blob.type }))
        }
        const abort = async () => { chunks.length = 0 }
        return { write, close, abort } as unknown as FileSystemWritableFileStream
      },
    } as unknown as FileSystemFileHandle
  }

  async removeEntry(name: string) {
    if (!this.files.delete(name) && !this.directories.delete(name)) throw new DOMException('missing', 'NotFoundError')
  }

  async *values() {
    for (const name of this.files.keys()) yield { kind: 'file' as const, name, getFile: async () => this.files.get(name) as File }
    for (const directory of this.directories.values()) yield directory
  }
}

function auditResult(): AuditResult {
  return {
    index: 1, status: 'ok', issues: [], source_kind: 'assistant_standard', source_version: '1',
    student: { name: '测试同学', student_id: '1120240001', class_name: '1班' },
    file_fingerprints: { '证明材料/B1-1.pdf': 'a'.repeat(64) },
    items: [{
      record_id: 'record-1', source_confidence: 'standard', category: 'B1', category_key: 'b1', category_label: 'B1',
      index: 1, proof_prefix: 'B1-1', proof_status: '有电子证明', proof_files: ['证明材料/B1-1.pdf'],
      fields: [{ key: 'name', label: '赛事', value: '测试赛事' }],
    }],
  }
}

describe('leader audit local workspace', () => {
  it('accepts common nonstandard student directory separators', () => {
    expect(parseAuditDirectoryName('测试同学 1120240001')).toEqual({ name: '测试同学', student_id: '1120240001' })
    expect(parseAuditDirectoryName('测试同学（1120240001）')).toEqual({ name: '测试同学', student_id: '1120240001' })
    expect(parseAuditDirectoryName('测试同学_1120240001')).toEqual({ name: '测试同学', student_id: '1120240001' })
  })

  it('persists a revision and restores it without browser database state', async () => {
    const root = new MemoryDirectoryHandle('班级审核')
    const workspace = await loadAuditWorkspace(root as unknown as FileSystemDirectoryHandle)
    const archive = new File([zipSync({ '证明材料/B1-1.pdf': new Uint8Array([1]) })], '测试同学+1120240001.zip')
    const student = await commitAuditSubmission(root as unknown as FileSystemDirectoryHandle, workspace, {
      directory_name: '测试同学+1120240001', archive, members: { '证明材料/B1-1.pdf': new Uint8Array([1]) }, tree_fingerprint: 'tree-1',
    }, auditResult())
    expect(student.state.status).toBe('pending')
    const reloadedWorkspace = await loadAuditWorkspace(root as unknown as FileSystemDirectoryHandle)
    const reloaded = await loadWorkspaceStudents(root as unknown as FileSystemDirectoryHandle, reloadedWorkspace)
    expect(reloaded[0].revision.result.source_kind).toBe('assistant_standard')
    expect(reloaded[0].state.decisions['record:record-1'].status).toBe('pending')
  })

  it('rebuilds an old incomplete snapshot instead of keeping undefined record indexes', async () => {
    const root = new MemoryDirectoryHandle('班级审核')
    const workspace = await loadAuditWorkspace(root as unknown as FileSystemDirectoryHandle)
    const archive = new File([zipSync({ '证明材料/B1-1.pdf': new Uint8Array([1]) })], '测试.zip')
    const submission = {
      directory_name: '测试同学+1120240001', archive,
      members: { '证明材料/B1-1.pdf': new Uint8Array([1]) }, tree_fingerprint: 'same-tree',
    }
    const oldResult = structuredClone(auditResult())
    delete oldResult.file_fingerprints
    delete oldResult.submission_fingerprint
    oldResult.items?.forEach((item) => { item.record_id = undefined as unknown as string })
    const oldStudent = await commitAuditSubmission(root as unknown as FileSystemDirectoryHandle, workspace, submission, oldResult)
    expect(auditResultHasStableIndexes(oldStudent.revision.result)).toBe(false)

    const currentResult = auditResult()
    currentResult.submission_fingerprint = 'b'.repeat(64)
    const rebuilt = await commitAuditSubmission(root as unknown as FileSystemDirectoryHandle, workspace, submission, currentResult)
    expect(rebuilt.revision.revision_id).not.toBe(oldStudent.revision.revision_id)
    expect(rebuilt.revision.parent_revision_id).toBeUndefined()
    expect(rebuilt.revision.changes).toEqual([])
    expect(rebuilt.state.decisions['record:record-1']).toBeDefined()
    expect(rebuilt.state.decisions['record:undefined']).toBeUndefined()
  })

  it('rebuilds the same files when the audit parser adds newly readable profile fields', async () => {
    const root = new MemoryDirectoryHandle('班级审核')
    const workspace = await loadAuditWorkspace(root as unknown as FileSystemDirectoryHandle)
    const archive = new File([zipSync({ '证明材料/B1-1.pdf': new Uint8Array([1]) })], '测试.zip')
    const submission = {
      directory_name: '测试同学+1120240001', archive,
      members: { '证明材料/B1-1.pdf': new Uint8Array([1]) }, tree_fingerprint: 'same-parser-tree',
    }
    const oldResult = auditResult()
    oldResult.submission_fingerprint = 'a'.repeat(64)
    oldResult.audit_parser_version = 1
    oldResult.student = { ...oldResult.student, advisor: '' }
    const oldStudent = await commitAuditSubmission(root as unknown as FileSystemDirectoryHandle, workspace, submission, oldResult)

    const currentResult = structuredClone(oldResult)
    currentResult.audit_parser_version = CURRENT_AUDIT_PARSER_VERSION
    currentResult.student = { ...currentResult.student, advisor: '测试辅导员' }
    const rebuilt = await commitAuditSubmission(root as unknown as FileSystemDirectoryHandle, workspace, submission, currentResult)

    expect(rebuilt.revision.revision_id).not.toBe(oldStudent.revision.revision_id)
    expect(rebuilt.revision.parent_revision_id).toBe(oldStudent.revision.revision_id)
    expect(rebuilt.revision.result.student?.advisor).toBe('测试辅导员')
    expect(rebuilt.revision.changes).toContainEqual(expect.objectContaining({ kind: 'profile_changed' }))

    const unchanged = await commitAuditSubmission(root as unknown as FileSystemDirectoryHandle, workspace, submission, structuredClone(currentResult))
    expect(unchanged.revision.revision_id).toBe(rebuilt.revision.revision_id)
    expect(unchanged.revision.result.student?.advisor).toBe('测试辅导员')
  })

  it('falls back to the version file manifest when an old response omitted proof hashes', () => {
    const hash = 'c'.repeat(64)
    const revision = {
      schema_version: 1 as const, revision_id: 'r1', created_at: '', directory_name: '', archive_name: '',
      tree_fingerprint: '', result: auditResult(), changes: [], match_conflicts: [],
      file_manifest: [{ path: '证明材料/B1-1.pdf', sha256: hash, size: 1 }],
    }
    delete revision.result.file_fingerprints
    expect(revisionObjectHash(revision, '证明材料/B1-1.pdf')).toBe(hash)
  })

  it('rejects an unsafe archive path', async () => {
    const file = new File([zipSync({ '../outside.txt': new Uint8Array([1]) })], 'unsafe.zip')
    await expect(readAuditArchive(file)).rejects.toThrow('不安全')
  })

  it('deletes an imported zip only after the verified revision and workspace index are committed', async () => {
    const root = new MemoryDirectoryHandle('班级审核')
    const workspace = await loadAuditWorkspace(root as unknown as FileSystemDirectoryHandle)
    const bytes = zipSync({
      '测试同学2024级表1：北京理工大学睿信书院综合测评表.xlsx': new Uint8Array([1]),
      '测试同学2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx': new Uint8Array([2]),
      '证明材料/B1-1.pdf': new Uint8Array([3]),
    })
    const source = new File([bytes], '待导入.zip')
    root.files.set(source.name, source)
    const imported = await importAuditArchive(root as unknown as FileSystemDirectoryHandle, source, auditResult(), true)
    expect(imported.directory_name).toBe('测试同学+1120240001')
    expect(root.files.has(source.name)).toBe(true)
    expect(root.directories.has('测试同学+1120240001')).toBe(true)
    await commitAuditSubmission(root as unknown as FileSystemDirectoryHandle, workspace, imported, auditResult())
    expect(root.files.has(source.name)).toBe(false)
    expect(root.directories.get('.zc-audit')?.directories.get('transactions')?.directories.size).toBe(0)

    const duplicate = new File([bytes], '重复.zip')
    root.files.set(duplicate.name, duplicate)
    await expect(importAuditArchive(root as unknown as FileSystemDirectoryHandle, duplicate, auditResult(), true)).rejects.toThrow('请先确认')
    expect(root.files.has(duplicate.name)).toBe(true)
  })

  it('persists manual proof associations and resets that record for review', async () => {
    const root = new MemoryDirectoryHandle('班级审核')
    const workspace = await loadAuditWorkspace(root as unknown as FileSystemDirectoryHandle)
    const archive = new File([zipSync({ '证明材料/B1-1.pdf': new Uint8Array([1]), '证明材料/C1-1.png': new Uint8Array([2]) })], '测试.zip')
    const student = await commitAuditSubmission(root as unknown as FileSystemDirectoryHandle, workspace, {
      directory_name: '测试同学+1120240001', archive,
      members: { '证明材料/B1-1.pdf': new Uint8Array([1]), '证明材料/C1-1.png': new Uint8Array([2]) },
      tree_fingerprint: 'tree-proof-links',
    }, auditResult())
    student.state.decisions['record:record-1'] = { status: 'approved', note: '', revision_id: student.revision.revision_id }
    await saveStudentProofLinks(root as unknown as FileSystemDirectoryHandle, workspace, student, 'record:record-1', ['证明材料/C1-1.png'])
    expect(student.state.proof_links['record:record-1']).toEqual(['证明材料/C1-1.png'])
    expect(student.state.decisions['record:record-1'].status).toBe('pending')
  })

  it('applies an audit decision synchronously before local persistence', async () => {
    const root = new MemoryDirectoryHandle('班级审核')
    const workspace = await loadAuditWorkspace(root as unknown as FileSystemDirectoryHandle)
    const archive = new File([zipSync({ '证明材料/B1-1.pdf': new Uint8Array([1]) })], '测试.zip')
    const student = await commitAuditSubmission(root as unknown as FileSystemDirectoryHandle, workspace, {
      directory_name: '测试同学+1120240001', archive,
      members: { '证明材料/B1-1.pdf': new Uint8Array([1]) }, tree_fingerprint: 'tree-optimistic-decision',
    }, auditResult())
    const decision = { status: 'approved' as const, note: '', revision_id: student.revision.revision_id }

    applyStudentDecision(workspace, student, 'record:record-1', decision)

    expect(student.state.decisions['record:record-1']).toBe(decision)
    expect(workspace.students[student.state.student_key]).toBe(student.state)
  })

  it('restores a deleted student directory from checksum-verified local objects', async () => {
    const root = new MemoryDirectoryHandle('班级审核')
    const workspace = await loadAuditWorkspace(root as unknown as FileSystemDirectoryHandle)
    const members = {
      '测试同学2024级表1：北京理工大学睿信书院综合测评表.xlsx': new Uint8Array([1, 2]),
      '证明材料/B1-1.pdf': new Uint8Array([3, 4]),
    }
    const archive = new File([zipSync(members)], '测试.zip')
    const student = await commitAuditSubmission(root as unknown as FileSystemDirectoryHandle, workspace, {
      directory_name: '测试同学+1120240001', archive, members, tree_fingerprint: 'tree-restore',
    }, auditResult())
    await restoreRevisionDirectory(root as unknown as FileSystemDirectoryHandle, student.revision)
    const restored = root.directories.get('测试同学+1120240001')
    expect(restored?.files.has('测试同学2024级表1：北京理工大学睿信书院综合测评表.xlsx')).toBe(true)
    expect(restored?.directories.get('证明材料')?.files.has('B1-1.pdf')).toBe(true)
  })

  it('rejects absolute paths and Windows reserved device names in archives', async () => {
    await expect(readAuditArchive(new File([zipSync({ '/absolute.txt': new Uint8Array([1]) })], 'absolute.zip'))).rejects.toThrow('绝对')
    await expect(readAuditArchive(new File([zipSync({ '证明材料/CON.txt': new Uint8Array([1]) })], 'reserved.zip'))).rejects.toThrow('不安全')
  })

  it('replaces one student submission and inherits decisions for unchanged records', async () => {
    const root = new MemoryDirectoryHandle('班级审核')
    const workspace = await loadAuditWorkspace(root as unknown as FileSystemDirectoryHandle)
    const firstBytes = zipSync({
      '测试同学2024级表1：北京理工大学睿信书院综合测评表.xlsx': new Uint8Array([1]),
      '证明材料/B1-1.pdf': new Uint8Array([2]),
    })
    const firstResult = auditResult()
    firstResult.submission_fingerprint = '1'.repeat(64)
    const imported = await importAuditArchive(
      root as unknown as FileSystemDirectoryHandle,
      new File([firstBytes], '首次.zip'), firstResult, false,
    )
    const student = await commitAuditSubmission(root as unknown as FileSystemDirectoryHandle, workspace, imported, firstResult)
    student.state.decisions['record:record-1'] = { status: 'approved', note: '', revision_id: student.revision.revision_id }

    const replacementBytes = zipSync({
      '测试同学2024级表1：北京理工大学睿信书院综合测评表.xlsx': new Uint8Array([3]),
      '证明材料/B1-1.pdf': new Uint8Array([2]),
    })
    const replacement = await replaceAuditArchive(
      root as unknown as FileSystemDirectoryHandle,
      student,
      new File([replacementBytes], '修改后.zip'),
    )
    const nextResult = structuredClone(firstResult)
    nextResult.submission_fingerprint = '2'.repeat(64)
    const updated = await commitAuditSubmission(root as unknown as FileSystemDirectoryHandle, workspace, replacement, nextResult)

    expect(updated.revision.parent_revision_id).toBe(student.revision.revision_id)
    expect(updated.state.decisions['record:record-1'].status).toBe('approved')
    expect(root.directories.get('.zc-audit')?.directories.get('transactions')?.directories.size).toBe(0)
  })

  it('permanently removes a student directory, audit history, and unshared objects', async () => {
    const root = new MemoryDirectoryHandle('班级审核')
    const workspace = await loadAuditWorkspace(root as unknown as FileSystemDirectoryHandle)
    const bytes = zipSync({
      '测试同学2024级表1：北京理工大学睿信书院综合测评表.xlsx': new Uint8Array([1]),
      '证明材料/B1-1.pdf': new Uint8Array([2]),
    })
    const result = auditResult()
    result.submission_fingerprint = '3'.repeat(64)
    result.student = { ...result.student, term: '2024-2025(1)', class_name: '测试班' }
    const imported = await importAuditArchive(
      root as unknown as FileSystemDirectoryHandle,
      new File([bytes], '待删除.zip'), result, false,
    )
    const student = await commitAuditSubmission(root as unknown as FileSystemDirectoryHandle, workspace, imported, result)
    const objectHashes = student.revision.file_manifest.map((entry) => entry.sha256)

    await deleteAuditStudent(root as unknown as FileSystemDirectoryHandle, workspace, student)

    expect(root.directories.has(student.state.directory_name)).toBe(false)
    expect(workspace.students[student.state.student_key]).toBeUndefined()
    expect(workspace.expected_term).toBe('')
    expect(workspace.expected_class_name).toBe('')
    const meta = root.directories.get('.zc-audit')!
    expect(meta.directories.get('students')?.files.has(`${student.state.student_key}.json`)).toBe(false)
    expect(meta.directories.get('revisions')?.files.has(`${student.revision.revision_id}.json`)).toBe(false)
    expect(objectHashes.every((hash) => !meta.directories.get('objects')?.files.has(hash))).toBe(true)
  })
})
