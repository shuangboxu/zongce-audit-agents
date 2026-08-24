import { describe, expect, it } from 'vitest'
import { zipSync } from 'fflate'
import { CURRENT_AUDIT_PARSER_VERSION, type AuditResult } from '../types/assistant'
import type { CounselorAdjudication } from '../types/counselor-audit'
import {
  commitCounselorClass, counselorClassIsCurrent, counselorProofFile, deriveCounselorStudentStatus,
  discoverCounselorClassArchive, loadCounselorStudents, loadCounselorWorkspace, materializeCounselorClassArchive,
} from './counselor-workspace'

class MemoryDirectoryHandle {
  readonly kind = 'directory' as const
  readonly files = new Map<string, File>()
  readonly directories = new Map<string, MemoryDirectoryHandle>()

  constructor(readonly name: string) {}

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
    return {
      kind: 'file' as const, name,
      getFile: async () => {
        const file = files.get(name)
        if (!file) throw new DOMException('missing', 'NotFoundError')
        return file
      },
      createWritable: async () => {
        const chunks: BlobPart[] = []
        return {
          write: async (chunk: BlobPart) => { chunks.push(chunk) },
          close: async () => {
            const blob = new Blob(chunks)
            files.set(name, new File([blob], name, { type: blob.type }))
          },
          abort: async () => { chunks.length = 0 },
        } as unknown as FileSystemWritableFileStream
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

function decision(recordId: string): CounselorAdjudication {
  return {
    schema_version: 1, adjudication_id: `a-${recordId}`, command_id: `c-${recordId}`, student_key: 'term::1', source_revision_id: 'revision',
    source_record_id: recordId, source_record_hash: 'hash', action: 'accept', field_patches: [], reason: '', status: 'final',
    created_at: '', updated_at: '', actor_id: 'local-counselor', actor_role: 'counselor', visibility: 'student',
  }
}

describe('counselor class package discovery', () => {
  it('restores the PDF media type for hash-named history objects', () => {
    const source = new File([new Uint8Array([0x25, 0x50, 0x44, 0x46])], 'hash-object')
    const proof = counselorProofFile(source, '证明材料/B1-3.pdf')
    expect(proof.name).toBe('B1-3.pdf')
    expect(proof.type).toBe('application/pdf')
  })

  it('requires basic information and all records to be reviewed before closing a student', () => {
    const result: AuditResult = {
      index: 1, status: 'ok', issues: [], student: { name: '测试学生', student_id: '1120240001' },
      items: [{ record_id: 'c1-1', source_confidence: 'standard', category: 'C1', category_key: 'c1', category_label: '学生工作', index: 1, proof_prefix: '', proof_status: '', proof_files: [], fields: [] }],
    }
    expect(deriveCounselorStudentStatus(result, [])).toBe('pending')
    expect(deriveCounselorStudentStatus(result, [decision('c1-1')])).toBe('in_progress')
    expect(deriveCounselorStudentStatus(result, [decision('profile'), decision('c1-1')])).toBe('closed')
  })

  it('reads a standard wrapped class package and separates student submissions', async () => {
    const files = {
      '2424班+2024级表2：测试.xlsx': new Uint8Array([1, 2]),
      '2424班-表1汇总/测试甲+1120240001/测试甲2024级表1：测试.xlsx': new Uint8Array([3]),
      '2424班-表1汇总/测试甲+1120240001/证明材料/B1-1.pdf': new Uint8Array([4]),
      '2424班-表1汇总/测试乙+1120240002/测试乙2024级表1：测试.xlsx': new Uint8Array([5]),
    }
    const hash = async (bytes: Uint8Array) => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), (byte) => byte.toString(16).padStart(2, '0')).join('')
    const listed = async (path: keyof typeof files) => ({ path, size: files[path].byteLength, sha256: await hash(files[path]) })
    const manifest = JSON.stringify({
      schema_version: 1, package_id: 'package-1', class_submission_id: 'term::class', status: 'final', class_name: '睿信2424', grade: '2024级', term: '2025-2026(1)', advisor: '测试辅导员',
      table2: await listed('2424班+2024级表2：测试.xlsx'),
      students: [
        { leader_status: 'approved', files: [await listed('2424班-表1汇总/测试甲+1120240001/测试甲2024级表1：测试.xlsx'), await listed('2424班-表1汇总/测试甲+1120240001/证明材料/B1-1.pdf')] },
        { leader_status: 'approved', files: [await listed('2424班-表1汇总/测试乙+1120240002/测试乙2024级表1：测试.xlsx')] },
      ],
    })
    const archive = new File([zipSync(Object.fromEntries([
      ['2424班综合测评材料/班级提交.zc.json', new TextEncoder().encode(manifest)],
      ...Object.entries(files).map(([path, bytes]) => [`2424班综合测评材料/${path}`, bytes]),
    ]))], '2424班综合测评材料.zip')

    const discovered = await discoverCounselorClassArchive(archive)

    expect(discovered.package_id).toBe('package-1')
    expect(discovered.class_name).toBe('睿信2424')
    expect(discovered.source_kind).toBe('standard')
    expect(discovered.students.map((student) => student.directory_name)).toEqual(['测试甲+1120240001', '测试乙+1120240002'])
    expect(discovered.students[0].members).toHaveProperty('证明材料/B1-1.pdf')
    expect(discovered.table2?.name).toContain('表2：')
  })

  it('marks a folder without a manifest as a legacy inferred package', async () => {
    const archive = new File([zipSync({
      '旧班级/表1汇总/测试甲+1120240001/测试甲表1：测试.xlsx': new Uint8Array([1]),
    })], '旧班级.zip')
    const discovered = await discoverCounselorClassArchive(archive)
    expect(discovered.source_kind).toBe('legacy_inferred')
    expect(discovered.students).toHaveLength(1)
  })

  it('automatically extracts a replacement class archive and removes the source zip', async () => {
    const root = new MemoryDirectoryHandle('辅导员审核')
    const target = await root.getDirectoryHandle('2424班综合测评材料', { create: true }) as unknown as MemoryDirectoryHandle
    target.files.set('旧文件.txt', new File(['old'], '旧文件.txt'))
    const archive = new File([zipSync({
      '2424班综合测评材料/班级提交.zc.json': new TextEncoder().encode('{"schema_version":1}'),
      '2424班综合测评材料/2424班-表1汇总/测试甲+1120240001/测试甲表1：测试.xlsx': new Uint8Array([1, 2, 3]),
    })], '2424班综合测评材料.zip')
    root.files.set(archive.name, archive)

    await materializeCounselorClassArchive(
      root as unknown as FileSystemDirectoryHandle,
      archive,
      '2424班综合测评材料',
    )

    expect(root.files.has(archive.name)).toBe(false)
    const extracted = root.directories.get('2424班综合测评材料')
    expect(extracted?.files.has('班级提交.zc.json')).toBe(true)
    expect(extracted?.files.has('旧文件.txt')).toBe(false)
    const summary = extracted?.directories.get('2424班-表1汇总')
    expect(summary?.directories.get('测试甲+1120240001')?.files.has('测试甲表1：测试.xlsx')).toBe(true)
  })

  it('rebuilds an unchanged class package when the audit parser can now recover advisor data', async () => {
    const root = new MemoryDirectoryHandle('辅导员审核')
    const handle = root as unknown as FileSystemDirectoryHandle
    const workspace = await loadCounselorWorkspace(handle)
    const archive = new File(['table1'], '测试甲+1120240001.zip')
    const discovered = {
      directory_name: '2424班综合测评材料', package_id: 'package-1', class_name: '睿信2424', grade: '睿信2024级',
      term: '2024-2025(2)', advisor: '', source_kind: 'standard' as const, tree_fingerprint: 'same-tree',
      students: [{ directory_name: '测试甲+1120240001', archive, members: { '测试甲表1：测试.xlsx': new Uint8Array([1]) }, tree_fingerprint: 'same-student-tree' }],
    }
    const oldResult: AuditResult = {
      index: 1, status: 'ok', issues: [], audit_parser_version: CURRENT_AUDIT_PARSER_VERSION - 1,
      student: { term: '2024-2025(2)', name: '测试甲', student_id: '1120240001', class_name: '睿信2424', advisor: '' }, items: [],
    }
    await commitCounselorClass(handle, workspace, discovered, [oldResult])
    expect(await counselorClassIsCurrent(handle, workspace, discovered)).toBe(false)

    const currentResult: AuditResult = {
      ...oldResult, audit_parser_version: CURRENT_AUDIT_PARSER_VERSION,
      student: { ...oldResult.student, advisor: '测试辅导员' },
    }
    await commitCounselorClass(handle, workspace, discovered, [currentResult])

    expect(await counselorClassIsCurrent(handle, workspace, discovered)).toBe(true)
    const students = await loadCounselorStudents(handle, workspace)
    expect(students[0].revision.result.student?.advisor).toBe('测试辅导员')
  })
})
