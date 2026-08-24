import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import type { CounselorLoadedStudent } from '../types/counselor-audit'
import type { AssistantSchema } from '../types/assistant'
import CounselorProfileAdjudication from './CounselorProfileAdjudication.vue'

const schema = {
  schema_version: 1, template_version: 'test', rule_version: 'test', project_filename: '', proof_directory: '', supported_browsers: [], categories: [],
  profile_fields: {
    term: { label: '统计学期', type: 'select', required: true, options: ['2025-2026(1)'] },
    name: { label: '姓名', type: 'text', required: true }, student_id: { label: '学号', type: 'text', required: true },
    grade: { label: '年级', type: 'select', required: true, options: ['2024级'] },
    class_name: { label: '行政班级', type: 'select', required: true, options: ['睿信2424'] },
    major: { label: '专业', type: 'select', required: true, options: ['计算机科学与技术', '软件工程'] },
    advisor: { label: '辅导员', type: 'select', options: ['测试辅导员'] },
  },
} satisfies AssistantSchema

const student = {
  state: { schema_version: 1, student_key: 'term::1', class_key: 'class', current_revision_id: 'revision', revision_ids: ['revision'], adjudication_ids: [], status: 'pending', updated_at: '' },
  revision: {
    schema_version: 1, revision_id: 'revision', class_key: 'class', student_key: 'term::1', tree_fingerprint: 'tree', created_at: '', file_manifest: [],
    result: { index: 0, status: 'ok', issues: [], student: { term: '2025-2026(1)', name: '测试学生', student_id: '1120240001', grade: '2024级', class_name: '睿信2424', major: '计算机科学与技术', advisor: '测试辅导员' } },
  },
  adjudications: [],
} satisfies CounselorLoadedStudent

describe('CounselorProfileAdjudication', () => {
  it('shows Chinese profile labels and requires an explicit decision', () => {
    const wrapper = mount(CounselorProfileAdjudication, { props: { student, schema } })
    expect(wrapper.text()).toContain('统计学期')
    expect(wrapper.text()).toContain('行政班级')
    expect(wrapper.text()).toContain('辅导员')
    expect(wrapper.text()).toContain('请选择基本信息审核结果')
    expect(wrapper.text()).not.toContain('退回学生修改')
    expect(wrapper.get<HTMLButtonElement>('.counselor-submit-action').element.disabled).toBe(true)
  })

  it('lets the counselor amend profile information without an appeal policy', async () => {
    const wrapper = mount(CounselorProfileAdjudication, { props: { student, schema } })
    await wrapper.get('input[value="amend"]').setValue(true)
    await wrapper.get('select[aria-label="修正专业"]').setValue('软件工程')
    await wrapper.get('.counselor-submit-action').trigger('click')
    expect(wrapper.emitted('submit')?.[0]?.[0]).toEqual({
      action: 'amend', reason: '',
      field_patches: [{ field_key: 'major', label: '专业', before: '计算机科学与技术', after: '软件工程' }],
    })
  })
})
