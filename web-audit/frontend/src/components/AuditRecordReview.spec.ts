import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import type { AuditReviewTarget } from '../types/audit-workspace'
import AuditRecordReview from './AuditRecordReview.vue'

const target: AuditReviewTarget = {
  id: 'record:r1', kind: 'record', label: 'B1-1', title: '测试赛事',
  item: {
    record_id: 'r1', source_confidence: 'standard', category: 'B1', category_key: 'b1', category_label: 'B1',
    index: 1, proof_prefix: 'B1-1', proof_status: '有电子证明', proof_files: [],
    fields: [{ key: 'name', label: '赛事名称', value: '测试赛事' }],
  },
}

describe('record-level audit review', () => {
  it('approves one record without changing other records', async () => {
    const wrapper = mount(AuditRecordReview, { props: { target, revisionId: 'rev-1', resolveProof: async () => new File([], 'proof.pdf') } })
    const approveButton = wrapper.get('.audit-decision-actions button')
    expect(approveButton.classes()).toContain('approve-action')
    await approveButton.trigger('click')
    expect(wrapper.emitted('decide')?.[0]?.[0]).toMatchObject({ status: 'approved', revision_id: 'rev-1' })
  })

  it('allows rejecting without a reason', async () => {
    const wrapper = mount(AuditRecordReview, { props: { target, revisionId: 'rev-1', resolveProof: async () => new File([], 'proof.pdf') } })
    const rejectButton = wrapper.findAll('.audit-decision-actions button')[1]
    expect(rejectButton.classes()).toContain('reject-action')
    expect(wrapper.findAll('.audit-decision-actions button')[2].classes()).toContain('pending-action')
    await rejectButton.trigger('click')
    await wrapper.get('.audit-reject-form button').trigger('click')
    expect(wrapper.find('select').exists()).toBe(false)
    expect(wrapper.emitted('decide')?.[0]?.[0]).toMatchObject({ status: 'rejected', note: '', revision_id: 'rev-1' })
  })

  it('keeps decisions outside the scrolling record content and resets content scroll for the next item', async () => {
    const wrapper = mount(AuditRecordReview, { props: { target, revisionId: 'rev-1', resolveProof: async () => new File([], 'proof.pdf') } })
    const scroll = wrapper.get<HTMLElement>('.audit-record-scroll')
    scroll.element.scrollTop = 240
    const nextTarget = structuredClone(target)
    nextTarget.id = 'record:r2'
    nextTarget.item!.record_id = 'r2'

    await wrapper.setProps({ target: nextTarget })

    expect(scroll.element.scrollTop).toBe(0)
    expect(wrapper.get('.audit-record-review').element.lastElementChild).toBe(wrapper.get('.audit-decision-panel').element)
    expect(wrapper.get('.audit-decision-panel').element.lastElementChild).toBe(wrapper.get('.audit-decision-actions').element)
  })

  it('shows preset Chinese labels for profile fields', () => {
    const profileTarget: AuditReviewTarget = {
      id: 'profile', kind: 'profile', label: '基本信息', title: '陈卓凡',
      student: { advisor: '', class_name: '睿信2424', grade: '2024级', major: '数据科学与大数据技术', name: '陈卓凡', student_id: '1120240915', term: '2024-2025(2)' },
    }
    const wrapper = mount(AuditRecordReview, { props: { target: profileTarget, revisionId: 'rev-1', resolveProof: async () => new File([], 'proof.pdf') } })
    expect(wrapper.text()).toContain('辅导员')
    expect(wrapper.text()).toContain('行政班级')
    expect(wrapper.text()).toContain('统计学期')
    expect(wrapper.text()).not.toContain('advisor')
    expect(wrapper.text()).not.toContain('class_name')
  })

  it('opens the first image by default when images and other proofs coexist', async () => {
    Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: vi.fn(() => 'blob:proof') })
    Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: vi.fn() })
    const imageTarget: AuditReviewTarget = structuredClone(target)
    imageTarget.item!.proof_files = ['证明材料/B1-1.pdf', '证明材料/B1-1-1.png', '证明材料/B1-1-2.jpg']
    const resolveProof = vi.fn(async (name: string) => new File([], name))

    const wrapper = mount(AuditRecordReview, { props: { target: imageTarget, revisionId: 'rev-1', resolveProof } })
    await flushPromises()

    expect(resolveProof).toHaveBeenCalledTimes(1)
    expect(resolveProof).toHaveBeenCalledWith('证明材料/B1-1-1.png', false)
    expect(wrapper.get('.audit-preview img').attributes('src')).toBe('blob:proof')
    expect(wrapper.get('.audit-proof-list button.active').text()).toBe('B1-1-1.png')
  })

  it('opens the first available non-image proof when no image exists', async () => {
    Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: vi.fn(() => 'blob:pdf') })
    Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: vi.fn() })
    const pdfTarget: AuditReviewTarget = structuredClone(target)
    pdfTarget.item!.proof_files = ['证明材料/B1-1.pdf']
    const resolveProof = vi.fn(async (name: string) => new File([], name))

    const wrapper = mount(AuditRecordReview, { props: { target: pdfTarget, revisionId: 'rev-1', resolveProof } })
    await flushPromises()

    expect(resolveProof).toHaveBeenCalledWith('证明材料/B1-1.pdf', false)
    expect(wrapper.get('.audit-preview iframe').attributes('src')).toBe('blob:pdf')
  })

  it('shows only the catalog and written names for an event record', () => {
    const eventTarget = structuredClone(target)
    eventTarget.item!.category_key = 'b2'
    eventTarget.item!.event_reference = {
      status: 'matched', catalog_event_name: '全国大学生数学竞赛-数学类、非数学类', written_name: '全国大学生数学竞赛-非数学类(国家级)',
      catalog_version: '1', record_number: 'B2-1', linked_b1_record: 'B1-1', catalog_note: '国家级',
      expected_b2_level: '国家级', level_policy: 'explicit', guidance_catalog_version: '2',
    }
    eventTarget.item!.fields.push({ key: 'level', label: '级别', value: '省部级' })
    const wrapper = mount(AuditRecordReview, { props: { target: eventTarget, revisionId: 'rev-1', resolveProof: async () => new File([], 'proof.pdf') } })

    expect(wrapper.find('.audit-record-heading h3').exists()).toBe(false)
    const names = wrapper.findAll('.audit-event-reference > div')
    expect(names).toHaveLength(1)
    expect(names[0].classes()).toContain('event-written-name')
    expect(wrapper.get('.audit-event-reference').text()).toContain('表中填写名称')
    expect(wrapper.get('.audit-event-reference').text()).not.toContain('对应名单赛事')
    expect(wrapper.get('.audit-event-reference').text()).not.toContain('对应B1')
    expect(wrapper.get('.catalog-event-row th').text()).toBe('对应名单赛事')
    expect(wrapper.get('.catalog-event-row td').text()).toBe('全国大学生数学竞赛-数学类、非数学类')
    expect(wrapper.get('.catalog-level-advice.mismatch').text()).toContain('名单备注国家级')
    expect(wrapper.get('.catalog-level-advice.mismatch').text()).toContain('表中填写“省部级”，名单建议“国家级”')
  })

  it('explains whether the catalog defers the level to proof or leaves it unspecified', async () => {
    const eventTarget = structuredClone(target)
    eventTarget.item!.category_key = 'b2'
    eventTarget.item!.fields.push({ key: 'level', label: '级别', value: '省部级' })
    eventTarget.item!.event_reference = {
      status: 'matched', catalog_event_name: '测试创新赛事', written_name: '测试创新赛事', catalog_version: '1',
      catalog_note: '按证书实际获奖等级', expected_b2_level: null, level_policy: 'proof_required', guidance_catalog_version: '2',
    }
    const wrapper = mount(AuditRecordReview, { props: { target: eventTarget, revisionId: 'rev-1', resolveProof: async () => new File([], 'proof.pdf') } })

    expect(wrapper.get('.catalog-level-advice.proof').text()).toContain('名单备注按证书实际获奖等级')
    expect(wrapper.get('.catalog-level-advice.proof').text()).toContain('请以右侧奖状或证明材料中的实际级别为准')

    eventTarget.item!.event_reference.level_policy = 'unknown'
    eventTarget.item!.event_reference.catalog_note = ''
    await wrapper.setProps({ target: structuredClone(eventTarget) })
    expect(wrapper.get('.catalog-level-advice.unspecified').text()).toContain('名单未规定固定级别')
  })

  it('reviews linked B1 and B2 records together while keeping separate decisions', async () => {
    Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: vi.fn(() => 'blob:shared') })
    Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: vi.fn() })
    const b1 = structuredClone(target)
    b1.item!.proof_files = ['证明材料/B1-1.png']
    const b2 = structuredClone(target)
    b2.id = 'record:r2'
    b2.label = 'B2-1'
    b2.item!.record_id = 'r2'
    b2.item!.category_key = 'b2'
    b2.item!.proof_prefix = 'B2-1'
    b2.item!.proof_files = ['证明材料/B2-1.png']
    const wrapper = mount(AuditRecordReview, {
      props: {
        target: b1, relatedTargets: [b1, b2], revisionId: 'rev-1',
        decisions: {
          [b1.id]: { status: 'pending', note: '', revision_id: 'rev-1' },
          [b2.id]: { status: 'pending', note: '', revision_id: 'rev-1' },
        },
        fileFingerprints: { '证明材料/B1-1.png': 'shared-hash', '证明材料/B2-1.png': 'shared-hash' },
        resolveProof: async (name: string) => new File([], name),
      },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('B1-1 + B2-1')
    expect(wrapper.findAll('.audit-linked-record')).toHaveLength(2)
    expect(wrapper.findAll('.audit-proof-list button')).toHaveLength(1)
    expect(wrapper.get('.audit-proof-list button').text()).toContain('B1-1 / B2-1 共用')

    await wrapper.get('.audit-decision-actions button').trigger('click')
    const entries = wrapper.emitted('decideGroup')?.[0]?.[0] as Array<{ targetId: string; decision: { status: string } }>
    expect(entries.map((entry) => [entry.targetId, entry.decision.status])).toEqual([
      ['record:r1', 'approved'], ['record:r2', 'approved'],
    ])

    await wrapper.setProps({
      decisions: {
        [b1.id]: { status: 'approved', note: '', revision_id: 'rev-1' },
        [b2.id]: { status: 'pending', note: '', revision_id: 'rev-1' },
      },
    })
    await wrapper.get('.audit-decision-actions button').trigger('click')
    const remaining = wrapper.emitted('decideGroup')?.[1]?.[0] as Array<{ targetId: string; decision: { status: string } }>
    expect(remaining.map((entry) => entry.targetId)).toEqual(['record:r2'])
  })

})
