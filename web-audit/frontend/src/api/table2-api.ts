import type { ApiError, Role } from '../types/api'

export class RequestError extends Error {
  constructor(public readonly body: ApiError) { super(body.message) }
}

function filename(header: string | null, fallback: string): string {
  const encoded = header?.match(/filename\*=UTF-8''([^;]+)/)?.[1]
  return encoded ? decodeURIComponent(encoded) : fallback
}

export async function submitTable2(role: Role, data: FormData): Promise<{ file: Blob; filename: string; records: string }> {
  const endpoint = role === 'student' ? '/api/v1/student/table2' : `/api/v1/${role}/table2-merge`
  const response = await fetch(endpoint, { method: 'POST', body: data })
  if (!response.ok) throw new RequestError(await response.json() as ApiError)
  return {
    file: await response.blob(),
    filename: filename(response.headers.get('Content-Disposition'), role === 'student' ? '个人表2.xlsx' : '表2汇总.xlsx'),
    records: response.headers.get(role === 'student' ? 'X-Generated-Record-Count' : 'X-Merged-Record-Count') ?? '0',
  }
}

export function download(result: { file: Blob; filename: string }): void {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(result.file)
  link.download = result.filename
  link.click()
  URL.revokeObjectURL(link.href)
}
