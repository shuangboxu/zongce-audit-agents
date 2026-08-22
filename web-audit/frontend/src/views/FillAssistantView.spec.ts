import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AssistantCategory, AssistantManifest, AssistantSchema, FillProject } from '../types/assistant'

const mocks = vi.hoisted(() => ({
  ensureWritePermission: vi.fn(),
  forgetRememberedDirectory: vi.fn(),
  loadProject: vi.fn(),
  migrateProjectTemplateSelection: vi.fn(),
  rememberDirectory: vi.fn(),
  rememberedDirectory: vi.fn(),
  saveProject: vi.fn(),
  inspectProofWorkspace: vi.fn(),
  recoverProofRename: vi.fn(),
  acceptModifiedProof: vi.fn(),
  chooseProjectDirectory: vi.fn(),
  createProject: vi.fn(),
  inspectTemplateSet: vi.fn(),
  saveCustomTemplateSet: vi.fn(),
}))

function category(key: AssistantCategory['key']): AssistantCategory {
  return { key, label: key.toUpperCase(), short_label: key.toUpperCase(), start_row: 1, capacity: 10, score_cap: 100, fields: [] }
}

const schema: AssistantSchema = {
  schema_version: 1,
  template_version: '2025-v1',
  rule_version: '1',
  project_filename: '综测填写进度.zc.json',
  proof_directory: '证明材料',
  supported_browsers: [],
  profile_fields: {
    term: { label: '统计学期', type: 'select', options: ['2024-2025(2)'] },
    grade: { label: '年级', type: 'select', options: ['2024级'] },
    class_name: { label: '行政班级', type: 'select', options: ['睿信2401'] },
    major: { label: '专业', type: 'select', options: ['人工智能'] },
    advisor: { label: '辅导员', type: 'select', options: ['赵宏亚'] },
    name: { label: '姓名', type: 'text' },
    student_id: { label: '学号', type: 'text' },
  },
  profile_rules: { source: 'table2', items: [], class_names: ['睿信2401'], advisors: ['赵宏亚'] },
  categories: [category('b1'), category('b2'), category('academic'), category('c1'), category('c2'), category('c3'), category('c4')],
}

const manifest: AssistantManifest = {
  template_version: '2025-v1',
  schema_version: 1,
  rule_version: '1',
  files: {
    table1: { name: 'table1.xlsx', sha256: 'a' },
    table2: { name: 'table2.xlsx', sha256: 'b' },
    schema: { name: 'schema.json', sha256: 'c' },
  },
  processing: { storage: 'local', server: 'temporary', retention: 'none', third_party_transfer: false },
}

function project(): FillProject {
  return {
    schema_version: 1,
    app_version: '1',
    project_id: 'remembered-project',
    created_at: '2026-08-21T00:00:00.000Z',
    updated_at: '2026-08-21T00:00:00.000Z',
    template_version: '2025-v1',
    template_hashes: {},
    rule_version: '1',
    catalog_version: '1',
    student: { term: '2024-2025(2)', name: '测试同学', student_id: '1120240001', grade: '2024级', class_name: '睿信2401', major: '人工智能', advisor: '赵宏亚' },
    entries: { b1: [], b2: [], academic: [], c1: [], c2: [], c3: [], c4: [] },
  }
}

const proofDirectory = {} as FileSystemDirectoryHandle
const rememberedHandle = {
  kind: 'directory',
  name: '测试同学+1120240001',
  getDirectoryHandle: vi.fn().mockResolvedValue(proofDirectory),
} as unknown as FileSystemDirectoryHandle

vi.mock('../api/assistant-api', () => ({
  loadAssistantBootstrap: vi.fn(async () => ({ schema, manifest, events: [], catalogVersion: '1' })),
  generateAssistantFiles: vi.fn(),
  inspectTemplateSet: mocks.inspectTemplateSet,
  validateTemplate: vi.fn(),
}))

vi.mock('../services/local-project', () => ({
  chooseProjectDirectory: mocks.chooseProjectDirectory,
  createProject: mocks.createProject,
  downloadJson: vi.fn(),
  ensureWritePermission: mocks.ensureWritePermission,
  forgetRememberedDirectory: mocks.forgetRememberedDirectory,
  loadProject: mocks.loadProject,
  migrateProjectTemplateSelection: mocks.migrateProjectTemplateSelection,
  parseStudentDirectoryName: vi.fn().mockReturnValue(null),
  rememberedDirectory: mocks.rememberedDirectory,
  rememberDirectory: mocks.rememberDirectory,
  saveProject: mocks.saveProject,
  schemaForProject: vi.fn((value: AssistantSchema) => value),
  supportsFolderWorkspace: vi.fn().mockReturnValue(true),
  workspaceLabel: vi.fn().mockReturnValue('已保存到本地文件夹'),
}))

vi.mock('../services/template-manager', () => ({
  saveCustomTemplateSet: mocks.saveCustomTemplateSet,
}))

vi.mock('../services/proof-manager', () => ({
  acceptModifiedProof: mocks.acceptModifiedProof,
  adoptUntrackedProof: vi.fn(),
  inspectProofWorkspace: mocks.inspectProofWorkspace,
  recoverProofRename: mocks.recoverProofRename,
  removeMissingProofReference: vi.fn(),
  removeUntrackedProof: vi.fn(),
  restoreMissingProofFile: vi.fn(),
}))

import FillAssistantView from './FillAssistantView.vue'

describe('fill assistant remembered project', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mocks.rememberedDirectory.mockResolvedValue(rememberedHandle)
    mocks.ensureWritePermission.mockResolvedValue(true)
    mocks.loadProject.mockResolvedValue({ project: project(), recovered: false })
    mocks.migrateProjectTemplateSelection.mockReturnValue(false)
    mocks.saveProject.mockImplementation(async (_directory, value: FillProject) => ({
      ...value,
      updated_at: '2026-08-21T01:00:00.000Z',
      checksum: 'saved',
    }))
    mocks.forgetRememberedDirectory.mockResolvedValue(undefined)
    mocks.inspectProofWorkspace.mockResolvedValue([])
    mocks.recoverProofRename.mockResolvedValue({ recovered: 0, cleaned: 0, unresolved: [], changed: false })
    mocks.acceptModifiedProof.mockResolvedValue(undefined)
    mocks.chooseProjectDirectory.mockResolvedValue(rememberedHandle)
    mocks.createProject.mockImplementation(() => project())
    mocks.saveCustomTemplateSet.mockResolvedValue({
      table1: { name: 'table1.xlsx', local_name: 'table1.xlsx', sha256: 'custom-1', selected_at: '2026-08-22T00:00:00Z' },
      table2: { name: 'table2.xlsx', local_name: 'table2.xlsx', sha256: 'custom-2', selected_at: '2026-08-22T00:00:00Z' },
    })
  })

  it('automatically resumes a permitted folder and forgets it only after explicit exit', async () => {
    const wrapper = mount(FillAssistantView)
    await flushPromises()

    expect(mocks.ensureWritePermission).toHaveBeenCalledWith(rememberedHandle, false)
    expect(mocks.loadProject).toHaveBeenCalledWith(rememberedHandle, schema.project_filename)
    expect(wrapper.text()).toContain('测试同学 · 1120240001')
    expect(wrapper.text()).not.toContain('新建填写项目')

    const exit = wrapper.findAll('button').find((button) => button.text().includes('退出当前项目'))
    expect(exit).toBeTruthy()
    await exit!.trigger('click')
    await flushPromises()

    expect(mocks.forgetRememberedDirectory).toHaveBeenCalledOnce()
    expect(wrapper.text()).toContain('新建填写项目')
    wrapper.unmount()
  })

  it('opens the project and offers a repair action when a material changed', async () => {
    mocks.inspectProofWorkspace
      .mockResolvedValueOnce([{
        id: 'modified:b1:B1-1.jpg', kind: 'modified', name: 'B1-1.jpg',
        entryId: 'b1', proofName: 'B1-1.jpg', message: 'B1-1 的材料内容与项目记录不同。',
      }])
      .mockResolvedValueOnce([])
    const wrapper = mount(FillAssistantView)
    await flushPromises()

    expect(wrapper.text()).toContain('处理本地材料变化')
    expect(wrapper.text()).toContain('采用当前文件')
    await wrapper.find('.material-recovery-list button').trigger('click')
    await flushPromises()

    expect(mocks.acceptModifiedProof).toHaveBeenCalledOnce()
    expect(wrapper.text()).toContain('证明材料记录已与本地文件同步')
    wrapper.unmount()
  })

  it('confirms the grade and term read from the default template before creating a project', async () => {
    mocks.rememberedDirectory.mockResolvedValue(null)
    const wrapper = mount(FillAssistantView)
    await flushPromises()

    await wrapper.findAll('button').find((button) => button.text().includes('新建填写项目'))!.trigger('click')
    expect(wrapper.text()).toContain('确认模板适用范围')
    expect(wrapper.text()).toContain('2024级')
    expect(wrapper.text()).toContain('2024-2025(2)')
    await wrapper.findAll('button').find((button) => button.text().includes('符合，继续新建'))!.trigger('click')
    await flushPromises()

    expect(mocks.chooseProjectDirectory).toHaveBeenCalledOnce()
    expect(mocks.createProject).toHaveBeenCalledWith(schema, manifest, '1')
    expect(wrapper.text()).toContain('测试同学 · 1120240001')
    wrapper.unmount()
  })

  it('inspects and stores a custom template pair before creating the project', async () => {
    mocks.rememberedDirectory.mockResolvedValue(null)
    mocks.inspectTemplateSet.mockResolvedValue({
      compatible: true,
      retention: 'deleted',
      templates: {
        table1: { sha256: 'custom-1', mapping: { worksheet: 'Sheet1', formula_cells: 1 } },
        table2: { sha256: 'custom-2', mapping: { worksheet: 'Sheet1', formula_cells: 1 } },
      },
      profile: {
        terms: ['2025-2026(1)'], grades: ['2025级'], source_cells: { term: 'M2', grade: 'C3' },
        class_names: ['睿信2501'], majors: ['人工智能'], advisors: ['测试辅导员'], profile_rules: [],
      },
    })
    const wrapper = mount(FillAssistantView)
    await flushPromises()
    await wrapper.findAll('button').find((button) => button.text().includes('新建填写项目'))!.trigger('click')
    await wrapper.findAll('button').find((button) => button.text().includes('更换模板'))!.trigger('click')
    const inputs = wrapper.findAll<HTMLInputElement>('.template-pair-fields input')
    const table1 = new File(['one'], '2025-table1.xlsx')
    const table2 = new File(['two'], '2025-table2.xlsx')
    Object.defineProperty(inputs[0].element, 'files', { value: [table1] })
    Object.defineProperty(inputs[1].element, 'files', { value: [table2] })
    await inputs[0].trigger('change')
    await inputs[1].trigger('change')
    await wrapper.find('.template-inspect').trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('2025级')
    expect(wrapper.text()).toContain('2025-2026(1)')
    const confirm = wrapper.findAll('button').find((button) => button.text().includes('确认这套模板并新建'))!
    expect(confirm.attributes('disabled')).toBeUndefined()
    await confirm.trigger('click')
    await flushPromises()

    expect(mocks.chooseProjectDirectory).toHaveBeenCalledOnce()
    expect(mocks.saveCustomTemplateSet).toHaveBeenCalledWith(rememberedHandle, { table1, table2 }, expect.any(Object))
    const created = mocks.createProject.mock.results.at(-1)?.value as FillProject
    expect(created.template_selection?.source).toBe('custom')
    expect(created.student.grade).toBe('2025级')
    expect(created.student.term).toBe('2025-2026(1)')
    wrapper.unmount()
  })

  it('changes templates mid-project and only updates values rejected by the new template', async () => {
    const existing = project()
    mocks.loadProject.mockResolvedValue({ project: existing, recovered: false })
    mocks.inspectTemplateSet.mockResolvedValue({
      compatible: true,
      retention: 'deleted',
      templates: {
        table1: { sha256: 'replacement-1', mapping: { worksheet: 'Sheet1', formula_cells: 1 } },
        table2: { sha256: 'replacement-2', mapping: { worksheet: 'Sheet1', formula_cells: 1 } },
      },
      profile: {
        terms: ['2025-2026(1)'], grades: ['2024级'], source_cells: { term: 'M2', grade: 'C3' },
        class_names: ['睿信2401'], majors: ['人工智能'], advisors: ['赵宏亚'], profile_rules: [],
      },
    })
    const wrapper = mount(FillAssistantView)
    await flushPromises()

    await wrapper.findAll('button').find((button) => button.text().includes('更换模板'))!.trigger('click')
    const inputs = wrapper.findAll<HTMLInputElement>('.template-change .template-pair-fields input')
    const table1 = new File(['one'], 'replacement-table1.xlsx')
    const table2 = new File(['two'], 'replacement-table2.xlsx')
    Object.defineProperty(inputs[0].element, 'files', { value: [table1] })
    Object.defineProperty(inputs[1].element, 'files', { value: [table2] })
    await inputs[0].trigger('change')
    await inputs[1].trigger('change')
    await wrapper.find('.template-change .template-inspect').trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('只需确认与当前模板不同的内容')
    expect(wrapper.text()).toContain('当前：2024-2025(2)')
    await wrapper.findAll('button').find((button) => button.text().includes('确认差异并更换模板'))!.trigger('click')
    await flushPromises()

    expect(existing.student.term).toBe('2025-2026(1)')
    expect(existing.student.name).toBe('测试同学')
    expect(existing.student.class_name).toBe('睿信2401')
    expect(existing.template_selection?.source).toBe('custom')
    expect(mocks.saveCustomTemplateSet).toHaveBeenCalledWith(rememberedHandle, { table1, table2 }, expect.any(Object))
    expect(wrapper.text()).toContain('仅更新了不再适用的统计学期')
    wrapper.unmount()
  })

  it('jumps from a generation error to the matching profile control', async () => {
    const invalid = project()
    invalid.student.name = ''
    mocks.loadProject.mockResolvedValue({ project: invalid, recovered: false })
    const wrapper = mount(FillAssistantView, { attachTo: document.body })
    await flushPromises()

    await wrapper.findAll('.task-nav button').find((button) => button.text().includes('检查与生成'))!.trigger('click')
    await wrapper.findAll('.problem-list li').find((item) => item.text().includes('请填写姓名'))!.find('button').trigger('click')
    await flushPromises()

    expect(wrapper.find('.profile-panel').exists()).toBe(true)
    expect(document.activeElement).toBe(wrapper.find('[data-problem-target="name"] input').element)
    wrapper.unmount()
  })
})
