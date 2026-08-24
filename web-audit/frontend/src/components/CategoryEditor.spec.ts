import { flushPromises, mount } from '@vue/test-utils'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { AssistantCategory, CatalogEvent, FillProject, ProjectEntry } from '../types/assistant'
import CategoryEditor from './CategoryEditor.vue'

const proofMocks = vi.hoisted(() => ({ reuseProofFiles: vi.fn() }))

vi.mock('../services/proof-manager', () => ({
  removeEntryProofs: vi.fn(),
  reuseProofFiles: proofMocks.reuseProofFiles,
  synchronizeProofNames: vi.fn(),
}))

const category: AssistantCategory = {
  key: 'b1', label: 'B1 实践创新参与', short_label: 'B1', start_row: 6, capacity: 12, score_cap: 40,
  fields: [
    { key: 'name', label: '实践创新赛事名称', type: 'text', column: 3, required: true, event_name: true },
    { key: 'date', label: '赛事开始时间 (年-月)', type: 'month', column: 5, required: true },
    { key: 'contest_type', label: '竞赛类型', type: 'select', column: 7, required: true, options: ['竞赛类（20分/次）', '科创活动（10分/次）'] },
  ],
}

const b2Category: AssistantCategory = {
  key: 'b2', label: 'B2 创新成果', short_label: 'B2赛事', start_row: 19, capacity: 11, score_cap: 100,
  fields: [
    { key: 'name', label: '实践创新赛事名称', type: 'text', column: 3, required: true, event_name: true },
    { key: 'date', label: '赛事开始时间 (年-月)', type: 'month', column: 4, required: true },
    { key: 'level', label: '级别', type: 'select', column: 5, required: true, options: ['国家级'] },
  ],
}

const event: CatalogEvent = {
  event_id: 'innovation',
  canonical_name: '中国国际大学生创新创业大赛',
  display_name: '中国国际大学生创新创业大赛',
  classification: 'b_event',
  allowed_b1_types: ['科创活动（10分/次）'],
  expected_b2_level: null,
  level_policy: '',
  department: '',
  note: '',
  source_sheets: [],
}

function project(): FillProject {
  return {
    schema_version: 1, app_version: '1', project_id: 'p', created_at: '', updated_at: '',
    template_version: '2025-v1', template_hashes: {}, rule_version: '1', catalog_version: 'catalog-1',
    student: { term: '', name: '', student_id: '', grade: '', class_name: '', major: '', advisor: '' },
    entries: {
      b1: [{
        id: 'b1-1', catalog_event_id: '', catalog_event_name: '', event_match_status: '',
        unlisted_event_acknowledged: false, values: { name: '中国国际大学生创新创业大赛省赛', date: '', contest_type: '竞赛类（20分/次）' }, proofs: [],
      }],
      b2: [], academic: [], c1: [], c2: [], c3: [], c4: [],
    },
  }
}

describe('CategoryEditor event identity', () => {
  beforeEach(() => {
    proofMocks.reuseProofFiles.mockReset().mockImplementation(async (
      _directory: FileSystemDirectoryHandle,
      _project: FillProject,
      _source: ProjectEntry,
      target: ProjectEntry,
      sourceProofs: ProjectEntry['proofs'],
    ) => {
      const targetHashes = new Set(target.proofs.map((proof) => proof.sha256))
      const missing = sourceProofs.filter((proof) => !targetHashes.has(proof.sha256))
      target.proofs.push(...missing.map((proof) => ({ ...proof, name: `copy-${target.id}-${proof.name}` })))
      return missing.length
    })
  })

  it('keeps catalog identity separate from the name written to table1', async () => {
    const value = project()
    const wrapper = mount(CategoryEditor, {
      props: { category, categories: [category], project: value, events: [event], directory: null },
      global: { stubs: { ProofDropZone: true } },
    })

    expect(wrapper.html().indexOf('class="event-identity"')).toBeLessThan(wrapper.html().indexOf('class="field-grid"'))
    expect(wrapper.text()).toContain('还差：赛事开始时间 (年-月)、对应名单赛事')
    expect(wrapper.find('.event-mapping-summary').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('B 类赛事以《睿信书院B 类综测赛事名单》为准')

    const year = wrapper.find<HTMLInputElement>('.month-input input')
    await year.setValue('20270')
    expect(year.element.value).toBe('2027')
    expect(value.entries.b1[0].values.date).toBe('2027')
    await wrapper.find<HTMLSelectElement>('.month-input select').setValue('08')
    expect(value.entries.b1[0].values.date).toBe('2027-08')

    const candidate = wrapper.findAll('.event-suggestions button').find((button) => button.text().includes(event.display_name))
    expect(candidate).toBeTruthy()
    await candidate!.trigger('click')

    expect(value.entries.b1[0].catalog_event_id).toBe(event.event_id)
    expect(value.entries.b1[0].catalog_event_name).toBe(event.canonical_name)
    expect(value.entries.b1[0].values.name).toBe('中国国际大学生创新创业大赛省赛')

    expect(wrapper.find('.field-advice').text()).toContain('名单建议：科创活动（10分/次）')
    const adopt = wrapper.find('.field-advice button')
    await adopt.trigger('click')
    expect(value.entries.b1[0].values.contest_type).toBe('科创活动（10分/次）')

    const fill = wrapper.findAll('button').find((button) => button.text().includes('使用标准名称'))
    expect(fill).toBeTruthy()
    await fill!.trigger('click')
    expect(value.entries.b1[0].values.name).toBe(event.canonical_name)

    const change = wrapper.findAll('button').find((button) => button.text() === '更换')
    await change!.trigger('click')
    expect(value.entries.b1[0].catalog_event_id).toBe(event.event_id)
    expect(wrapper.find('.catalog-search').exists()).toBe(true)

    const unlisted = wrapper.findAll('button').find((button) => button.text().includes('名单中没有'))
    await unlisted!.trigger('click')
    expect(wrapper.text()).toContain('B 类赛事以《睿信书院B 类综测赛事名单》为准')
    expect(wrapper.find('a[href="/api/v1/assistant/attachments/event-score-proof"]').exists()).toBe(true)

    const acknowledge = wrapper.findAll('button').find((button) => button.text().includes('确认暂未收录'))
    await acknowledge!.trigger('click')
    expect(value.entries.b1[0].catalog_event_id).toBe('')
    expect(value.entries.b1[0].unlisted_event_acknowledged).toBe(true)
    expect(value.entries.b1[0].event_match_status).toBe('unlisted')
  })

  it('selects the matching entry and focuses the requested invalid field', async () => {
    const value = project()
    value.entries.b1.push({
      ...structuredClone(value.entries.b1[0]),
      id: 'b1-2',
      values: { ...value.entries.b1[0].values, name: '第二项赛事' },
    })
    const wrapper = mount(CategoryEditor, {
      attachTo: document.body,
      props: { category, categories: [category], project: value, events: [event], directory: null },
      global: { stubs: { ProofDropZone: true } },
    })

    await wrapper.setProps({ focusRequest: { path: 'entries.b1.1.values.date', token: 1 } })
    await flushPromises()

    expect(wrapper.find('.entry-tools').text()).toContain('第 2 项')
    expect(document.activeElement).toBe(wrapper.find('[data-problem-target="date"] input').element)
    wrapper.unmount()
  })

  it('automatically links the only matching B1 and keeps exceptions available', async () => {
    const value = project()
    const directory = {} as FileSystemDirectoryHandle
    Object.assign(value.entries.b1[0], {
      catalog_event_id: event.event_id,
      catalog_event_name: event.canonical_name,
      event_match_status: 'matched',
    })
    const b1Proof = { name: 'B1-1.pdf', type: 'application/pdf', size: 1, sha256: 'existing-b1' }
    const b2Proof = { name: 'B2-1.jpg', type: 'image/jpeg', size: 1, sha256: 'existing-b2' }
    value.entries.b1[0].proofs.push(b1Proof)
    value.entries.b2.push({
      id: 'b2-1', catalog_event_id: event.event_id, catalog_event_name: event.canonical_name,
      event_match_status: 'matched', values: { name: '中国国际大学生创新创业大赛', date: '2025-08', level: '国家级' }, proofs: [b2Proof],
    })
    const wrapper = mount(CategoryEditor, {
      props: { category: b2Category, categories: [category, b2Category], project: value, events: [event], directory },
      global: { stubs: { ProofDropZone: true } },
    })
    await flushPromises()

    expect(value.entries.b2[0].linked_b1_id).toBe('b1-1')
    expect(value.entries.b2[0].b1_resolution).toBe('linked')
    expect(value.entries.b2[0].reuse_linked_b1_proofs).toBe(true)
    expect(value.entries.b2[0].linked_proofs_initialized).toBe(true)
    expect(value.entries.b2[0].proofs.map((proof) => proof.sha256)).toEqual(expect.arrayContaining(['existing-b1', 'existing-b2']))
    expect(value.entries.b1[0].proofs.map((proof) => proof.sha256)).toEqual(expect.arrayContaining(['existing-b1', 'existing-b2']))
    expect(wrapper.find('.b1-linked-row').text()).toContain('B1-1')
    expect(wrapper.text()).not.toContain('立即复制B1现有材料')

    const change = wrapper.findAll('.b1-linked-row button').find((button) => button.text() === '更换')
    await change!.trigger('click')
    expect(wrapper.text()).toContain('参与分已在往年计入')
    expect(wrapper.text()).toContain('同时创建 B1')
  })

  it('offers B1 records directly in the empty B2 state and creates a linked B2', async () => {
    const value = project()
    const directory = {} as FileSystemDirectoryHandle
    Object.assign(value.entries.b1[0], {
      catalog_event_id: event.event_id,
      catalog_event_name: event.canonical_name,
      event_match_status: 'matched',
    })
    value.entries.b1[0].proofs.push({ name: 'B1-1.pdf', type: 'application/pdf', size: 1, sha256: 'existing-b1' })
    const wrapper = mount(CategoryEditor, {
      props: { category: b2Category, categories: [category, b2Category], project: value, events: [event], directory },
      global: { stubs: { ProofDropZone: true } },
    })

    expect(wrapper.text()).toContain('从已有 B1 创建并关联')
    const b1Select = wrapper.find<HTMLSelectElement>('.b2-start-link select')
    const createLinkedB2 = wrapper.find<HTMLButtonElement>('.b2-start-link > button')
    expect(b1Select.element.value).toBe('')
    expect(wrapper.findAll('.b2-start-link option').map((option) => option.text())).toContain('请选择一条 B1 记录')
    expect(createLinkedB2.attributes('disabled')).toBeDefined()
    await b1Select.setValue('b1-1')
    expect(createLinkedB2.attributes('disabled')).toBeUndefined()
    await createLinkedB2.trigger('click')
    await flushPromises()

    expect(value.entries.b2).toHaveLength(1)
    expect(value.entries.b2[0].linked_b1_id).toBe('b1-1')
    expect(value.entries.b2[0].values.name).toBe(value.entries.b1[0].values.name)
    expect(value.entries.b2[0].catalog_event_id).toBe(event.event_id)
    expect(value.entries.b2[0].reuse_linked_b1_proofs).toBe(true)
    expect(value.entries.b2[0].linked_proofs_initialized).toBe(true)
    expect(value.entries.b2[0].proofs).toHaveLength(1)
    expect(value.entries.b2[0].proofs[0].sha256).toBe('existing-b1')
    expect(wrapper.find('.b1-linked-row').text()).toContain('B1-1')

    const unlink = wrapper.findAll('.b1-linked-row button').find((button) => button.text() === '解除关联')
    await unlink!.trigger('click')
    expect(value.entries.b2[0].linked_b1_id).toBeUndefined()
    expect(value.entries.b2[0].b1_resolution).toBe('keep')
    expect(value.entries.b2[0].reuse_linked_b1_proofs).toBe(false)
    expect(value.entries.b2[0].proofs).toHaveLength(1)
    expect(wrapper.text()).toContain('暂不关联B1')
  })

  it('warns before creating a standalone B2 and still allows the exception', async () => {
    const value = project()
    value.entries.b1.push({
      ...structuredClone(value.entries.b1[0]),
      id: 'b1-2',
      values: { ...value.entries.b1[0].values, name: '另一项赛事' },
    })
    const wrapper = mount(CategoryEditor, {
      attachTo: document.body,
      props: { category: b2Category, categories: [category, b2Category], project: value, events: [event], directory: null },
      global: { stubs: { ProofDropZone: true } },
    })

    const choices = wrapper.findAll('.b2-start-link option')
    expect(choices).toHaveLength(3)
    expect(choices[0].attributes('value')).toBe('')
    expect(choices[0].attributes('disabled')).toBeDefined()
    expect(choices.slice(1).every((option) => option.attributes('value'))).toBe(true)
    expect(wrapper.find<HTMLSelectElement>('.b2-start-link select').element.value).toBe('')

    const standalone = wrapper.findAll('button').find((button) => button.text() === '新增空白B2')!
    await standalone.trigger('click')
    expect(value.entries.b2).toHaveLength(0)
    expect(wrapper.get('[role="dialog"]').text()).toContain('B2 获奖通常也有一条 B1 参与记录')
    expect(wrapper.get('[role="dialog"]').text()).toContain('仍然单独创建 B2')

    const continueButton = wrapper.get('[role="dialog"]').findAll('button').find((button) => button.text() === '仍然单独创建 B2')!
    await continueButton.trigger('click')
    expect(value.entries.b2).toHaveLength(1)
    expect(value.entries.b2[0].linked_b1_id).toBeUndefined()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('copies only newly added proofs in both directions while bidirectional reuse is enabled', async () => {
    const value = project()
    const b1 = value.entries.b1[0]
    Object.assign(b1, { catalog_event_id: event.event_id, catalog_event_name: event.canonical_name, event_match_status: 'matched' })
    const removedB1Proof = { name: 'B1-1.pdf', type: 'application/pdf', size: 1, sha256: 'removed-old' }
    b1.proofs.push(removedB1Proof)
    const b2: ProjectEntry = {
      id: 'b2-linked', catalog_event_id: event.event_id, catalog_event_name: event.canonical_name,
      event_match_status: 'matched' as const, linked_b1_id: b1.id, b1_resolution: 'linked' as const,
      reuse_linked_b1_proofs: true, linked_proofs_initialized: true,
      values: { name: event.canonical_name, date: '2025-08', level: '国家级' }, proofs: [],
    }
    value.entries.b2.push(b2)
    const directory = {} as FileSystemDirectoryHandle
    const proofStub = { emits: ['changed'], template: '<button class="proof-change" @click="$emit(\'changed\')">change</button>' }

    const b1Wrapper = mount(CategoryEditor, {
      props: { category, categories: [category, b2Category], project: value, events: [event], directory },
      global: { stubs: { ProofDropZone: proofStub } },
    })
    b1.proofs.splice(0, 1)
    await b1Wrapper.find('.proof-change').trigger('click')
    await flushPromises()
    expect(proofMocks.reuseProofFiles).not.toHaveBeenCalled()

    const newB1Proof = { name: 'B1-1.pdf', type: 'application/pdf', size: 1, sha256: 'b1-new' }
    b1.proofs.push(newB1Proof)
    await b1Wrapper.find('.proof-change').trigger('click')
    await flushPromises()
    expect(proofMocks.reuseProofFiles).toHaveBeenLastCalledWith(directory, value, b1, b2, [newB1Proof])
    b1Wrapper.unmount()

    proofMocks.reuseProofFiles.mockClear()
    const b2Wrapper = mount(CategoryEditor, {
      props: { category: b2Category, categories: [category, b2Category], project: value, events: [event], directory },
      global: { stubs: { ProofDropZone: proofStub } },
    })
    const newB2Proof = { name: 'B2-1.jpg', type: 'image/jpeg', size: 1, sha256: 'b2-new' }
    b2.proofs.push(newB2Proof)
    await b2Wrapper.find('.proof-change').trigger('click')
    await flushPromises()
    expect(proofMocks.reuseProofFiles).toHaveBeenLastCalledWith(directory, value, b2, b1, [newB2Proof])
  })
})
