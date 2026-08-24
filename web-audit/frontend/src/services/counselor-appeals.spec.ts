import { describe, expect, it } from 'vitest'
import { parseCounselorAppealManifest } from './counselor-appeals'

describe('counselor appeal packages', () => {
  it('reads a stable appeal submission identity', () => {
    const payload = {
      schema_version: 1, package_kind: 'counselor_appeal_submission', appeal_id: 'appeal-1', source_revision_id: 'revision-1',
      student_key: 'term::100000001', target_record_ids: ['b2-1'], student_id: '100000001', term: '2025-2026(1)', submitted_at: '2026-08-23T00:00:00Z',
    }
    expect(parseCounselorAppealManifest({ '申诉提交.zc.json': new TextEncoder().encode(JSON.stringify(payload)) })).toEqual(payload)
  })

  it('rejects an ordinary student archive without appeal metadata', () => {
    expect(() => parseCounselorAppealManifest({ '学生表1.xlsx': new Uint8Array([1]) })).toThrow('不是填写助手生成的申诉提交包')
  })
})
