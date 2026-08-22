import { describe, expect, it } from 'vitest'
import { unzipSync } from 'fflate'
import { reactive } from 'vue'
import type { AssistantSchema, FillProject, ProjectEntry, TemplateSetInspection } from '../types/assistant'
import { buildLocalArchive } from './generation'
import { archivesFromDirectoryFiles } from './local-audit'
import { loadProject, migrateProjectPayload, migrateProjectTemplateSelection, parseStudentDirectoryName, saveProject } from './local-project'
import {
  acceptModifiedProof, addProofFiles, adoptUntrackedProof, inspectProofWorkspace, moveProof,
  overwriteProofImage, recoverProofRename, removeMissingProofReference, removeProof, replaceProofFile,
  restoreMissingProofFile, reuseProofFiles, synchronizeProofNames,
} from './proof-manager'
import { loadCustomTemplateSet, saveCustomTemplateSet } from './template-manager'

class MemoryDirectoryHandle {
  readonly kind = 'directory' as const
  readonly files = new Map<string, File>()
  readonly directories = new Map<string, MemoryDirectoryHandle>()
  failNextCloseFor = ''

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
    const fail = () => {
      if (this.failNextCloseFor !== name) return false
      this.failNextCloseFor = ''
      return true
    }
    const handle = {
      kind: 'file' as const,
      name,
      async getFile() {
        const file = files.get(name)
        if (!file) throw new DOMException('missing', 'NotFoundError')
        return file
      },
      async createWritable() {
        const chunks: BlobPart[] = []
        const write = async (chunk: BlobPart) => { chunks.push(chunk) }
        const close = async () => {
          if (fail()) throw new Error('simulated atomic write failure')
          const blob = new Blob(chunks)
          files.set(name, new File([blob], name, { type: blob.type }))
        }
        const abort = async () => { chunks.length = 0 }
        const stream = new WritableStream<BlobPart>({ write, close, abort }) as WritableStream<BlobPart> & {
          write(chunk: BlobPart): Promise<void>
          close(): Promise<void>
          abort(): Promise<void>
        }
        stream.write = write
        stream.close = close
        stream.abort = abort
        return stream as unknown as FileSystemWritableFileStream
      },
    }
    return handle as unknown as FileSystemFileHandle
  }

  async removeEntry(name: string) {
    if (!this.files.delete(name) && !this.directories.delete(name)) throw new DOMException('missing', 'NotFoundError')
  }

  async *values() {
    for (const name of this.files.keys()) yield { kind: 'file' as const, name }
    for (const directory of this.directories.values()) yield directory
  }
}

function emptyProject(): FillProject {
  return {
    schema_version: 1,
    app_version: '1',
    project_id: 'local-test',
    created_at: '2026-08-21T00:00:00.000Z',
    updated_at: '2026-08-21T00:00:00.000Z',
    template_version: '2025-v1',
    template_hashes: {},
    rule_version: '1',
    catalog_version: '1',
    student: { term: '2025-2026(1)', name: '测试', student_id: '1120240001', grade: '2024级', class_name: '1班', major: '专业', advisor: '' },
    entries: { b1: [], b2: [], academic: [], c1: [], c2: [], c3: [], c4: [] },
  }
}

function b1Entry(id: string = crypto.randomUUID()): ProjectEntry {
  return { id, catalog_event_id: '', values: { name: '测试赛事', date: '2025-05' }, proofs: [] }
}

function directoryFile(name: string, path: string, content = name): File {
  const file = new File([content], name)
  Object.defineProperty(file, 'webkitRelativePath', { value: path })
  return file
}

describe('assistant local persistence and files', () => {
  it('reads student identity from standard plus or common hyphen folder names', () => {
    expect(parseStudentDirectoryName('测试甲+1120240001')).toEqual({ name: '测试甲', student_id: '1120240001' })
    expect(parseStudentDirectoryName('测试乙-1120240002')).toEqual({ name: '测试乙', student_id: '1120240002' })
    expect(parseStudentDirectoryName('未按规范命名')).toBeNull()
  })

  it('saves a Vue reactive project without structured-clone errors', async () => {
    const directory = new MemoryDirectoryHandle('测试同学+1120240001')
    const project = reactive(emptyProject()) as FillProject
    await expect(saveProject(directory as unknown as FileSystemDirectoryHandle, project, '综测填写进度.zc.json')).resolves.toMatchObject({
      student: { name: '测试', student_id: '1120240001' },
    })
  })

  it('migrates a version-0 project and removes non-portable unknown fields', () => {
    const migrated = migrateProjectPayload({
      schema_version: 0,
      server_path: 'C:\\private\\student',
      student: { name: '测试' },
      entries: { b1: [{
        values: { name: '旧项目' }, proofs: [], catalog_event_id: '',
        event_match_status: 'unlisted', unlisted_event_acknowledged: true,
      }] },
    })

    expect(migrated?.schema_version).toBe(1)
    expect(migrated?.entries.b1[0].id).toBeTruthy()
    expect(migrated?.entries.b1[0].event_match_status).toBe('unlisted')
    expect(migrated?.entries.b1[0].unlisted_event_acknowledged).toBe(true)
    expect(migrated).not.toHaveProperty('server_path')
  })

  it('aligns legacy projects with fixed template term and grade values', () => {
    const project = emptyProject()
    project.student.term = '旧统计学期'
    project.student.grade = '2023级'
    const schema = {
      profile_fields: {
        term: { label: '统计学期', type: 'select', options: ['2025-2026(1)'] },
        grade: { label: '年级', type: 'select', options: ['2024级'] },
      },
      profile_rules: { items: [], class_names: [], advisors: [] },
    } as unknown as AssistantSchema

    expect(migrateProjectTemplateSelection(schema, project)).toBe(true)
    expect(project.template_selection?.source).toBe('default')
    expect(project.student.term).toBe('2025-2026(1)')
    expect(project.student.grade).toBe('2024级')
  })

  it('enables linked-proof reuse for old projects while preserving explicit user choices', () => {
    const migrated = migrateProjectPayload({
      schema_version: 1,
      entries: {
        b2: [
          { id: 'old-linked', linked_b1_id: 'b1-old', values: {}, proofs: [], catalog_event_id: '' },
          { id: 'disabled', linked_b1_id: 'b1-disabled', reuse_linked_b1_proofs: false, values: {}, proofs: [], catalog_event_id: '' },
          {
            id: 'initialized', linked_b1_id: 'b1-initialized', reuse_linked_b1_proofs: true,
            linked_proofs_initialized: true, values: {}, proofs: [], catalog_event_id: '',
          },
        ],
      },
    })

    expect(migrated?.entries.b2[0].reuse_linked_b1_proofs).toBe(true)
    expect(migrated?.entries.b2[0].linked_proofs_initialized).toBeUndefined()
    expect(migrated?.entries.b2[1].reuse_linked_b1_proofs).toBe(false)
    expect(migrated?.entries.b2[2].linked_proofs_initialized).toBe(true)
  })

  it('recovers from the backup when an interrupted atomic save leaves the primary invalid', async () => {
    const directory = new MemoryDirectoryHandle('project')
    const project = emptyProject()
    await saveProject(directory as unknown as FileSystemDirectoryHandle, project, '综测填写进度.zc.json')
    project.student.name = '第二版'
    await saveProject(directory as unknown as FileSystemDirectoryHandle, project, '综测填写进度.zc.json')
    directory.files.set('综测填写进度.zc.json', new File(['{"broken":'], '综测填写进度.zc.json'))
    directory.failNextCloseFor = '综测填写进度.zc.json'

    await expect(saveProject(directory as unknown as FileSystemDirectoryHandle, project, '综测填写进度.zc.json')).rejects.toThrow('simulated')
    const loaded = await loadProject(directory as unknown as FileSystemDirectoryHandle, '综测填写进度.zc.json')
    expect(loaded.recovered).toBe(true)
    expect(loaded.project.student.name).toBe('测试')
  })

  it('renames one or many proofs, supports replacement and ordering, and stops on an unknown conflict', async () => {
    const root = new MemoryDirectoryHandle('project')
    const project = emptyProject()
    const entry = b1Entry('b1-one')
    project.entries.b1.push(entry)

    await addProofFiles(root as unknown as FileSystemDirectoryHandle, project, entry, [new File(['one'], 'one.pdf', { type: 'application/pdf' })])
    expect(entry.proofs.map((item) => item.name)).toEqual(['B1-1.pdf'])
    await addProofFiles(root as unknown as FileSystemDirectoryHandle, project, entry, [new File(['two'], 'two.jpg', { type: 'image/jpeg' })])
    expect(entry.proofs.map((item) => item.name)).toEqual(['B1-1-1.pdf', 'B1-1-2.jpg'])
    await addProofFiles(root as unknown as FileSystemDirectoryHandle, project, entry, [new File(['three'], 'three.png', { type: 'image/png' })])
    expect(entry.proofs.map((item) => item.name)).toEqual(['B1-1-1.pdf', 'B1-1-2.jpg', 'B1-1-3.png'])
    await replaceProofFile(root as unknown as FileSystemDirectoryHandle, project, entry, entry.proofs[1], new File(['doc'], 'new.docx'))
    expect(entry.proofs.map((item) => item.name)).toEqual(['B1-1-1.pdf', 'B1-1-2.docx', 'B1-1-3.png'])
    await moveProof(root as unknown as FileSystemDirectoryHandle, project, entry, entry.proofs[1], -1)
    expect(entry.proofs.map((item) => item.name)).toEqual(['B1-1-1.docx', 'B1-1-2.pdf', 'B1-1-3.png'])
    project.entries.b1.splice(0, 1)
    project.entries.c2.push(entry)
    await synchronizeProofNames(await root.getDirectoryHandle('证明材料') as unknown as FileSystemDirectoryHandle, project)
    expect(entry.proofs.map((item) => item.name)).toEqual(['C2-1-1.docx', 'C2-1-2.pdf', 'C2-1-3.png'])
    await removeProof(root as unknown as FileSystemDirectoryHandle, project, entry, entry.proofs[0])
    expect(entry.proofs.map((item) => item.name)).toEqual(['C2-1-1.pdf', 'C2-1-2.png'])
    await removeProof(root as unknown as FileSystemDirectoryHandle, project, entry, entry.proofs[0])
    expect(entry.proofs.map((item) => item.name)).toEqual(['C2-1.png'])

    const conflictRoot = new MemoryDirectoryHandle('conflict')
    const proofDirectory = await conflictRoot.getDirectoryHandle('证明材料', { create: true }) as unknown as MemoryDirectoryHandle
    proofDirectory.files.set('B1-1.pdf', new File(['keep'], 'B1-1.pdf'))
    const conflictProject = emptyProject()
    const conflictEntry = b1Entry('conflict-entry')
    conflictProject.entries.b1.push(conflictEntry)
    await expect(addProofFiles(conflictRoot as unknown as FileSystemDirectoryHandle, conflictProject, conflictEntry, [new File(['new'], 'new.pdf')])).rejects.toThrow('来源不明')
    expect(conflictEntry.proofs).toHaveLength(0)
    expect(await proofDirectory.files.get('B1-1.pdf')?.text()).toBe('keep')
  })

  it('bakes a marker into an image while preserving its original filename metadata', async () => {
    const root = new MemoryDirectoryHandle('project')
    const project = emptyProject()
    const entry = b1Entry('marked-entry')
    project.entries.b1.push(entry)
    await addProofFiles(root as unknown as FileSystemDirectoryHandle, project, entry, [new File(['original'], 'award.png', { type: 'image/png' })])
    const proof = entry.proofs[0]

    await overwriteProofImage(
      root as unknown as FileSystemDirectoryHandle,
      proof,
      new File(['marked'], proof.name, { type: 'image/png' }),
      { method: 'ocr', target: 'student_id', color: '#167C80', box: [0.1, 0.2, 0.3, 0.1] },
    )

    expect(proof.name).toBe('B1-1.png')
    expect(proof.original_name).toBe('award.png')
    expect(proof.marking).toMatchObject({ method: 'ocr', target: 'student_id', color: '#167C80' })
    const directory = await root.getDirectoryHandle('证明材料') as unknown as MemoryDirectoryHandle
    expect(await directory.files.get('B1-1.png')?.text()).toBe('marked')

    directory.failNextCloseFor = 'B1-1.png'
    await expect(overwriteProofImage(
      root as unknown as FileSystemDirectoryHandle,
      proof,
      new File(['broken'], proof.name, { type: 'image/png' }),
      { method: 'manual', target: 'manual', color: '#111827', box: [0, 0, 1, 1] },
    )).rejects.toThrow('simulated')
    expect(await directory.files.get('B1-1.png')?.text()).toBe('marked')
    expect(proof.marking?.method).toBe('ocr')
  })

  it('reuses the same local proof content for linked B1 and B2 records without another upload', async () => {
    const root = new MemoryDirectoryHandle('project')
    const project = emptyProject()
    const b1 = b1Entry('b1-linked')
    const b2: ProjectEntry = { ...b1Entry('b2-linked'), proofs: [] }
    project.entries.b1.push(b1)
    project.entries.b2.push(b2)
    await addProofFiles(root as unknown as FileSystemDirectoryHandle, project, b1, [new File(['shared'], 'award.pdf', { type: 'application/pdf' })])

    await expect(reuseProofFiles(root as unknown as FileSystemDirectoryHandle, project, b1, b2)).resolves.toBe(1)
    expect(b1.proofs[0].name).toBe('B1-1.pdf')
    expect(b2.proofs[0].name).toBe('B2-1.pdf')
    expect(b2.proofs[0].sha256).toBe(b1.proofs[0].sha256)
    await expect(reuseProofFiles(root as unknown as FileSystemDirectoryHandle, project, b1, b2)).resolves.toBe(0)
  })

  it('reuses one C4 screenshot across several activities with normalized target names', async () => {
    const root = new MemoryDirectoryHandle('project')
    const project = emptyProject()
    const entries = Array.from({ length: 4 }, (_, index): ProjectEntry => ({
      id: `c4-${index + 1}`,
      catalog_event_id: '',
      values: { name: `志愿活动${index + 1}`, date: '2025-08', hours: 3 },
      proofs: [],
    }))
    project.entries.c4.push(...entries)
    await addProofFiles(root as unknown as FileSystemDirectoryHandle, project, entries[0], [
      new File(['shared-c4'], '志愿时长截图.jpg', { type: 'image/jpeg' }),
    ])

    for (const target of entries.slice(1)) {
      await expect(reuseProofFiles(root as unknown as FileSystemDirectoryHandle, project, entries[0], target)).resolves.toBe(1)
    }

    expect(entries.map((entry) => entry.proofs[0].name)).toEqual(['C4-1.jpg', 'C4-2.jpg', 'C4-3.jpg', 'C4-4.jpg'])
    expect(new Set(entries.map((entry) => entry.proofs[0].sha256))).toHaveProperty('size', 1)
    const proofDirectory = await root.getDirectoryHandle('证明材料') as unknown as MemoryDirectoryHandle
    expect([...proofDirectory.files.keys()].sort()).toEqual(['C4-1.jpg', 'C4-2.jpg', 'C4-3.jpg', 'C4-4.jpg'])
  })

  it('resolves a newly-created linked entry from the project before copying proofs', async () => {
    const root = new MemoryDirectoryHandle('project')
    const project = emptyProject()
    const b1 = b1Entry('b1-linked')
    const projectB2: ProjectEntry = { ...b1Entry('b2-linked'), proofs: [] }
    project.entries.b1.push(b1)
    project.entries.b2.push(projectB2)
    await addProofFiles(root as unknown as FileSystemDirectoryHandle, project, b1, [new File(['shared'], 'award.pdf', { type: 'application/pdf' })])
    const detachedB2: ProjectEntry = { ...projectB2, proofs: [] }

    await expect(reuseProofFiles(root as unknown as FileSystemDirectoryHandle, project, b1, detachedB2)).resolves.toBe(1)

    expect(projectB2.proofs).toHaveLength(1)
    expect(projectB2.proofs[0].name).toBe('B2-1.pdf')
    expect(detachedB2.proofs).toHaveLength(0)
  })

  it('stores a custom template pair locally and rejects later file changes', async () => {
    const root = new MemoryDirectoryHandle('project')
    const project = emptyProject()
    const table1 = new File(['table-one'], 'custom-table1.xlsx')
    const table2 = new File(['table-two'], 'custom-table2.xlsx')
    const table1Hash = await crypto.subtle.digest('SHA-256', await table1.arrayBuffer())
    const table2Hash = await crypto.subtle.digest('SHA-256', await table2.arrayBuffer())
    const hex = (value: ArrayBuffer) => Array.from(new Uint8Array(value), (byte) => byte.toString(16).padStart(2, '0')).join('')
    const inspection: TemplateSetInspection = {
      compatible: true, retention: 'deleted',
      templates: {
        table1: { sha256: hex(table1Hash), mapping: { worksheet: 'Sheet1', formula_cells: 1 } },
        table2: { sha256: hex(table2Hash), mapping: { worksheet: 'Sheet1', formula_cells: 1 } },
      },
      profile: {
        terms: ['2025-2026(1)'], grades: ['2025级'], source_cells: { term: 'M2', grade: 'C3' },
        class_names: [], majors: [], advisors: [], profile_rules: [],
      },
    }

    project.custom_templates = await saveCustomTemplateSet(
      root as unknown as FileSystemDirectoryHandle,
      { table1, table2 },
      inspection,
    )
    const loaded = await loadCustomTemplateSet(root as unknown as FileSystemDirectoryHandle, project)
    expect(await loaded.table1?.text()).toBe('table-one')
    expect(await loaded.table2?.text()).toBe('table-two')

    const directory = root.directories.get('填写助手模板')!
    directory.files.set('table1.xlsx', new File(['changed'], 'table1.xlsx'))
    await expect(loadCustomTemplateSet(root as unknown as FileSystemDirectoryHandle, project)).rejects.toThrow('已被修改')
  })

  it('discards a stale rename log after a material was normally deleted instead of blocking recovery', async () => {
    const root = new MemoryDirectoryHandle('project')
    const project = emptyProject()
    const entry = b1Entry('marked-then-deleted')
    project.entries.b1.push(entry)
    await addProofFiles(root as unknown as FileSystemDirectoryHandle, project, entry, [
      new File(['first'], 'first.jpg', { type: 'image/jpeg' }),
      new File(['second'], 'second.jpg', { type: 'image/jpeg' }),
    ])
    const removed = entry.proofs[0]
    await overwriteProofImage(
      root as unknown as FileSystemDirectoryHandle,
      removed,
      new File(['marked-first'], removed.name, { type: 'image/jpeg' }),
      { method: 'ocr', target: 'name', color: '#0067E8', box: [0.1, 0.1, 0.2, 0.1] },
    )
    await removeProof(root as unknown as FileSystemDirectoryHandle, project, entry, removed)
    const proofDirectory = await root.getDirectoryHandle('证明材料', { create: true }) as unknown as MemoryDirectoryHandle
    proofDirectory.files.set('.zc-rename-log.json', new File([JSON.stringify({ moves: [{
      source: 'B1-1.jpg', target: 'B1-1-1.jpg', temporary: '.zc-tmp-old.jpg', sha256: 'a'.repeat(64),
    }] })], '.zc-rename-log.json'))

    const report = await recoverProofRename(proofDirectory as unknown as FileSystemDirectoryHandle, project)
    expect(report.unresolved).toEqual([])
    expect(report.cleaned).toBe(1)
    expect(proofDirectory.files.has('.zc-rename-log.json')).toBe(false)
  })

  it('repairs modified, newly added and missing local material records', async () => {
    const root = new MemoryDirectoryHandle('project')
    const project = emptyProject()
    const entry = b1Entry('b1-repair')
    project.entries.b1.push(entry)
    await addProofFiles(root as unknown as FileSystemDirectoryHandle, project, entry, [new File(['original'], 'proof.pdf', { type: 'application/pdf' })])
    const proofDirectory = await root.getDirectoryHandle('证明材料') as unknown as MemoryDirectoryHandle
    proofDirectory.files.set('B1-1.pdf', new File(['edited'], 'B1-1.pdf', { type: 'application/pdf' }))
    proofDirectory.files.set('B1-1-2.jpg', new File(['added'], 'B1-1-2.jpg', { type: 'image/jpeg' }))

    let issues = await inspectProofWorkspace(root as unknown as FileSystemDirectoryHandle, project)
    const modified = issues.find((issue) => issue.kind === 'modified')!
    const untracked = issues.find((issue) => issue.kind === 'untracked')!
    expect(untracked.targetLabel).toBe('B1-1')
    await acceptModifiedProof(root as unknown as FileSystemDirectoryHandle, project, modified)
    await adoptUntrackedProof(root as unknown as FileSystemDirectoryHandle, project, untracked)
    expect(entry.proofs).toHaveLength(2)

    const renamedProof = entry.proofs[0]
    proofDirectory.files.set('手动改名.pdf', proofDirectory.files.get(renamedProof.name)!)
    await proofDirectory.removeEntry(renamedProof.name)
    issues = await inspectProofWorkspace(root as unknown as FileSystemDirectoryHandle, project)
    let missing = issues.find((issue) => issue.kind === 'missing')!
    expect(missing.recoverySourceName).toBe('手动改名.pdf')
    await restoreMissingProofFile(root as unknown as FileSystemDirectoryHandle, project, missing)
    expect(proofDirectory.files.has(renamedProof.name)).toBe(true)

    await proofDirectory.removeEntry(renamedProof.name)
    issues = await inspectProofWorkspace(root as unknown as FileSystemDirectoryHandle, project)
    missing = issues.find((issue) => issue.kind === 'missing')!
    await removeMissingProofReference(root as unknown as FileSystemDirectoryHandle, project, missing)
    expect(entry.proofs).toHaveLength(1)
    expect((await inspectProofWorkspace(root as unknown as FileSystemDirectoryHandle, project)).some((issue) => issue.kind === 'missing')).toBe(false)
  })

  it('turns a selected class folder into flat student archives and excludes progress and old ZIP files', async () => {
    const files = [
      directoryFile('甲2024级表1：北京理工大学睿信书院综合测评表.xlsx', '班级/甲+1/甲2024级表1：北京理工大学睿信书院综合测评表.xlsx'),
      directoryFile('甲2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx', '班级/甲+1/甲2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx'),
      directoryFile('B1-1.pdf', '班级/甲+1/证明材料/B1-1.pdf'),
      directoryFile('综测填写进度.zc.json', '班级/甲+1/综测填写进度.zc.json'),
      directoryFile('旧.zip', '班级/甲+1/旧.zip'),
      directoryFile('乙2024级表1：北京理工大学睿信书院综合测评表.xlsx', '班级/乙+2/乙2024级表1：北京理工大学睿信书院综合测评表.xlsx'),
      directoryFile('乙2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx', '班级/乙+2/乙2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx'),
    ]
    const archives = await archivesFromDirectoryFiles(files)

    expect(archives.map((item) => item.name).sort()).toEqual(['乙+2.zip', '甲+1.zip'])
    const members = Object.keys(unzipSync(new Uint8Array(await archives.find((item) => item.name === '甲+1.zip')!.arrayBuffer())))
    expect(members).toContain('证明材料/B1-1.pdf')
    expect(members.some((name) => name.includes('综测填写进度') || name.endsWith('.zip'))).toBe(false)
    expect(members.some((name) => name.split('/').length > 2)).toBe(false)
  })

  it('flattens the eight legacy proof folders found in the approved reference sample', async () => {
    const student = '示例同学+1120240003'
    const files = [
      directoryFile('表1.xlsx', `班级/${student}/示例同学2024级表1：北京理工大学睿信书院综合测评表.xlsx`),
      directoryFile('表2.xlsx', `班级/${student}/示例同学2024级表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx`),
    ]
    const counts = { 'B1-1': 2, 'B1-2': 1, 'B1-3': 2, 'C2-1': 3, 'C2-2': 2, 'C4-1': 2, 'C4-2': 2, 'C4-3': 2 }
    Object.entries(counts).forEach(([code, count]) => {
      for (let index = 1; index <= count; index += 1) {
        const name = `${code}-${index}.jpg`
        files.push(directoryFile(name, `班级/${student}/证明材料/${code}/${name}`))
      }
    })

    const [archive] = await archivesFromDirectoryFiles(files)
    const members = Object.keys(unzipSync(new Uint8Array(await archive.arrayBuffer())))
    expect(members.filter((name) => name.startsWith('证明材料/'))).toHaveLength(16)
    expect(members).toContain('证明材料/B1-2.jpg')
    expect(members).toContain('证明材料/C2-1-3.jpg')
    expect(members).toContain('证明材料/C4-3-2.jpg')
    expect(members.some((name) => name.split('/').length > 2)).toBe(false)
  })

  it('streams a 100-project archive and honors cancellation before an official ZIP is committed', async () => {
    const root = new MemoryDirectoryHandle('stress')
    const proofDirectory = await root.getDirectoryHandle('证明材料', { create: true }) as unknown as MemoryDirectoryHandle
    const project = emptyProject()
    for (let index = 1; index <= 100; index += 1) {
      const name = `B1-${index}.pdf`
      proofDirectory.files.set(name, new File([new Uint8Array(32 * 1024)], name, { type: 'application/pdf' }))
      const entry = b1Entry(`stress-${index}`)
      entry.proofs.push({ name, original_name: name, type: 'application/pdf', size: 32 * 1024, sha256: 'a'.repeat(64) })
      project.entries.b1.push(entry)
    }
    const workbooks = {
      table1: new File(['table1'], 'table1.xlsx'),
      table2: new File(['table2'], 'table2.xlsx'),
    }
    const progress: number[] = []
    const result = await buildLocalArchive(root as unknown as FileSystemDirectoryHandle, project, workbooks, true, undefined, (value) => progress.push(value))
    expect(result.fileCount).toBe(102)
    expect(result.totalBytes).toBeGreaterThan(3 * 1024 * 1024)
    expect(progress.at(-1)).toBe(100)

    const cancelledRoot = new MemoryDirectoryHandle('cancelled')
    const controller = new AbortController()
    controller.abort()
    await expect(buildLocalArchive(cancelledRoot as unknown as FileSystemDirectoryHandle, emptyProject(), workbooks, true, controller.signal)).rejects.toMatchObject({ name: 'AbortError' })
    expect(cancelledRoot.files.size).toBe(0)
  }, 15_000)
})
