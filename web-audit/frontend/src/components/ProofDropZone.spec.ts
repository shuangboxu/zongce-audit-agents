import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { FillProject, ProjectEntry } from '../types/assistant'
import {
  analyzeProofDocument,
  cancelProofDocumentOcr,
  enqueueProofDocumentOcr,
  getProofDocumentOcr,
  locateProofImage,
} from '../api/assistant-api'
import ProofDropZone from './ProofDropZone.vue'

vi.mock('../api/assistant-api', () => ({
  analyzeProofDocument: vi.fn(),
  cancelProofDocumentOcr: vi.fn(),
  enqueueProofDocumentOcr: vi.fn(),
  getProofDocumentOcr: vi.fn(),
  locateProofImage: vi.fn(),
}))
vi.mock('../services/proof-manager', () => ({
  addProofFiles: vi.fn(), moveProof: vi.fn(), overwriteProofImage: vi.fn(),
  proofFile: vi.fn(async (_directory, name: string) => new File(['proof'], name)),
  removeProof: vi.fn(), replaceProofFile: vi.fn(), reuseProofFiles: vi.fn(async () => 1),
}))

function project(entry: ProjectEntry): FillProject {
  return {
    schema_version: 1, app_version: '1', project_id: 'p', created_at: '', updated_at: '',
    template_version: '2025-v1', template_hashes: {}, rule_version: '1', catalog_version: '1',
    student: { term: '', name: '测试同学', student_id: '1120240001', grade: '', class_name: '', major: '', advisor: '' },
    entries: { b1: [entry], b2: [], academic: [], c1: [], c2: [], c3: [], c4: [] },
  }
}

function entry(name: string, type: string): ProjectEntry {
  return {
    id: 'entry', catalog_event_id: '', values: {},
    proofs: [{ name, original_name: name, type, size: 5, sha256: 'a'.repeat(64) }],
  }
}

describe('ProofDropZone marking workflow', () => {
  beforeEach(() => {
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: vi.fn(() => 'blob:proof'),
      revokeObjectURL: vi.fn(),
    })
    vi.mocked(locateProofImage).mockReset()
    vi.mocked(analyzeProofDocument).mockReset()
    vi.mocked(enqueueProofDocumentOcr).mockReset()
    vi.mocked(getProofDocumentOcr).mockReset()
    vi.mocked(cancelProofDocumentOcr).mockReset()
  })

  it('reuses one uploaded proof across multiple selected projects in one action', async () => {
    const proofManager = await import('../services/proof-manager')
    const current = entry('C4-1.jpg', 'image/jpeg')
    current.id = 'c4-1'
    current.values = { name: '活动一' }
    const second: ProjectEntry = { id: 'c4-2', catalog_event_id: '', values: { name: '活动二' }, proofs: [] }
    const third: ProjectEntry = { id: 'c4-3', catalog_event_id: '', values: { name: '活动三' }, proofs: [] }
    const value = project(current)
    value.entries.b1 = []
    value.entries.c4 = [current, second, third]
    const directory = {} as FileSystemDirectoryHandle
    const wrapper = mount(ProofDropZone, {
      props: { project: value, entry: current, directory },
      global: { stubs: { ProofMarker: true } },
    })
    await flushPromises()

    const targets = wrapper.findAll('.proof-reuse-targets input')
    expect(targets).toHaveLength(2)
    await targets[0].setValue(true)
    await targets[1].setValue(true)
    await wrapper.findAll('button').find((button) => button.text() === '复用到所选项目')!.trigger('click')
    await flushPromises()

    expect(proofManager.reuseProofFiles).toHaveBeenCalledTimes(2)
    expect(proofManager.reuseProofFiles).toHaveBeenCalledWith(directory, value, current, second, current.proofs)
    expect(proofManager.reuseProofFiles).toHaveBeenCalledWith(directory, value, current, third, current.proofs)
    expect(wrapper.get('.proof-reuse-message').text()).toContain('2 份材料复用到 2 个项目')
  })

  it('shows independent name and exact student-id candidates for an image', async () => {
    const current = entry('B1-1.png', 'image/png')
    vi.mocked(locateProofImage).mockResolvedValue({
      method: 'ocr', retention: 'deleted',
      candidates: [
        { target: 'name', confidence: 96, box: [0.1, 0.1, 0.2, 0.1] },
        { target: 'student_id', confidence: 99, box: [0.2, 0.4, 0.3, 0.1] },
      ],
    })
    const wrapper = mount(ProofDropZone, {
      props: { project: project(current), entry: current, directory: {} as FileSystemDirectoryHandle },
      global: { stubs: { ProofMarker: true } },
    })
    await flushPromises()
    await wrapper.findAll('button').find((button) => button.text() === '自动查找')!.trigger('click')
    await flushPromises()

    expect(locateProofImage).toHaveBeenCalledWith(expect.any(File), '测试同学', '1120240001')
    expect(wrapper.findAll('.proof-candidates button').map((button) => button.text())).toEqual(['姓名 · 96%', '学号 · 99%'])
  })

  it('explains that a scanned PDF has no searchable text and leaves it unchanged', async () => {
    const current = entry('B1-1.pdf', 'application/pdf')
    vi.mocked(analyzeProofDocument).mockResolvedValue({
      method: 'document_text', retention: 'deleted', text_layer: false, candidates: [],
    })
    const wrapper = mount(ProofDropZone, {
      props: { project: project(current), entry: current, directory: {} as FileSystemDirectoryHandle },
      global: { stubs: { ProofMarker: true } },
    })
    await flushPromises()
    await wrapper.findAll('button').find((button) => button.text() === '生成标记截图')!.trigger('click')
    await flushPromises()

    expect(analyzeProofDocument).toHaveBeenCalled()
    expect(wrapper.get('.proof-marking-message').text()).toContain('属于纯图片或扫描型 PDF')
    expect(wrapper.get('.proof-marking-message').text()).toContain('服务器当前无法对该PDF执行OCR')
    expect(wrapper.get('.proof-marking-message').text()).toContain('请自行查找姓名或学号所在位置')
    expect(wrapper.text()).not.toContain('上传截图')
  })

  it('reports when a text document does not contain the current identity', async () => {
    const current = entry('B1-1.pdf', 'application/pdf')
    vi.mocked(analyzeProofDocument).mockResolvedValue({
      method: 'document_text', retention: 'deleted', text_layer: true, candidates: [],
    })
    const wrapper = mount(ProofDropZone, {
      props: { project: project(current), entry: current, directory: {} as FileSystemDirectoryHandle },
      global: { stubs: { ProofMarker: true } },
    })
    await flushPromises()
    await wrapper.findAll('button').find((button) => button.text() === '生成标记截图')!.trigger('click')
    await flushPromises()

    expect(wrapper.get('.proof-marking-message').text()).toBe('未在 B1-1.pdf 的文字层中找到姓名或学号，请自行查找并核对。')
    expect(wrapper.findComponent({ name: 'ProofMarker' }).exists()).toBe(false)
  })

  it('queues OCR for selected scanned-PDF pages and opens the returned match', async () => {
    const current = entry('B1-1.pdf', 'application/pdf')
    vi.mocked(analyzeProofDocument).mockResolvedValue({
      method: 'document_text', retention: 'deleted', text_layer: false, candidates: [],
      page_count: 8, ocr_available: true, ocr_max_pages: 3,
    })
    vi.mocked(enqueueProofDocumentOcr).mockResolvedValue({
      job_id: 'job-1', status: 'queued', created_at: '', retention: 'temporary',
      processed_pages: 0, total_pages: 3, queue_position: 1,
    })
    vi.mocked(getProofDocumentOcr).mockResolvedValue({
      job_id: 'job-1', status: 'completed', created_at: '', retention: 'temporary',
      processed_pages: 2, total_pages: 3,
      candidates: [{ target: 'name', page: 2, box: [0.1, 0.2, 0.3, 0.1], image_data_url: 'data:image/png;base64,bWF0Y2g=' }],
    })
    const wrapper = mount(ProofDropZone, {
      props: { project: project(current), entry: current, directory: {} as FileSystemDirectoryHandle },
      global: { stubs: { ProofMarker: true } },
    })
    await flushPromises()
    await wrapper.findAll('button').find((button) => button.text() === '生成标记截图')!.trigger('click')
    await flushPromises()

    expect(wrapper.get('.proof-ocr-controls').text()).toContain('共 8 页，单次最多 3 页')
    await wrapper.get('.proof-ocr-controls button').trigger('click')
    await flushPromises()

    expect(enqueueProofDocumentOcr).toHaveBeenCalledWith(expect.any(File), '测试同学', '1120240001', 1, 3)
    expect(getProofDocumentOcr).toHaveBeenCalledWith('job-1')
    expect(wrapper.get('.proof-marking-message').text()).toContain('OCR已找到姓名或学号')
    expect(wrapper.find('proof-marker-stub').exists()).toBe(true)
    expect(wrapper.find('.proof-ocr-controls').exists()).toBe(false)
  })
})
