import { afterEach, describe, expect, it, vi } from 'vitest'
import { auditArchives } from './assistant-api'

describe('assistant audit API contract', () => {
  afterEach(() => vi.restoreAllMocks())

  it('refuses to persist results returned by a stale backend', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({
      results: [{ index: 1, status: 'ok', issues: [], items: [{ category: 'B1' }] }],
      summary: { total: 1, ok: 1, needs_review: 0, invalid: 0 },
      retention: 'deleted',
    }), { status: 200, headers: { 'Content-Type': 'application/json' } }))

    await expect(auditArchives([new File(['zip'], 'student.zip')]))
      .rejects.toThrow('审核服务版本与前端不一致')
  })

  it('accepts the current audit contract', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({
      contract_version: 2, results: [],
      summary: { total: 0, ok: 0, needs_review: 0, invalid: 0 }, retention: 'deleted',
    }), { status: 200, headers: { 'Content-Type': 'application/json' } }))

    await expect(auditArchives([])).resolves.toMatchObject({ contract_version: 2, results: [] })
  })
})
