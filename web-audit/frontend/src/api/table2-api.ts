import type { ApiError, B1Participation, C3Conversion, EventCatalogOption, RepairSession, Role } from '../types/api'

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

async function repairResponse(response: Response): Promise<RepairSession> {
  if (!response.ok) throw new RequestError(await response.json() as ApiError)
  return await response.json() as RepairSession
}

export async function createRepairSession(data: FormData): Promise<RepairSession> {
  return repairResponse(await fetch('/api/v1/student/repair-sessions', { method: 'POST', body: data }))
}

export async function updateRepairIssue(
  sessionId: string,
  issueId: string,
  action: 'set' | 'skip' | 'unskip',
  value?: string,
): Promise<RepairSession> {
  return repairResponse(await fetch(`/api/v1/student/repair-sessions/${sessionId}/issues/${issueId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, value }),
  }))
}

export async function finalizeRepairSession(sessionId: string): Promise<RepairSession> {
  return repairResponse(await fetch(`/api/v1/student/repair-sessions/${sessionId}/finalize`, { method: 'POST' }))
}

export async function searchRepairEvents(sessionId: string, query: string): Promise<EventCatalogOption[]> {
  const response = await fetch(`/api/v1/student/repair-sessions/${sessionId}/events/search?q=${encodeURIComponent(query)}`)
  if (!response.ok) throw new RequestError(await response.json() as ApiError)
  return (await response.json() as { options: EventCatalogOption[] }).options
}

export async function getC3Conversion(
  sessionId: string,
  eventItemId: string,
  selectedEventId: string,
): Promise<C3Conversion> {
  const response = await fetch(
    `/api/v1/student/repair-sessions/${sessionId}/events/${eventItemId}/c3-conversion?selected_event_id=${encodeURIComponent(selectedEventId)}`,
  )
  if (!response.ok) throw new RequestError(await response.json() as ApiError)
  return await response.json() as C3Conversion
}

export async function getB1Participation(
  sessionId: string,
  eventItemId: string,
  selectedEventId: string,
  customName: string,
): Promise<B1Participation> {
  const response = await fetch(
    `/api/v1/student/repair-sessions/${sessionId}/events/${eventItemId}/b1-participation`
    + `?selected_event_id=${encodeURIComponent(selectedEventId)}&custom_name=${encodeURIComponent(customName)}`,
  )
  if (!response.ok) throw new RequestError(await response.json() as ApiError)
  return await response.json() as B1Participation
}

export async function updateRepairEvent(
  sessionId: string,
  eventItemId: string,
  action: 'keep' | 'normalize' | 'move_to_c3' | 'delete' | 'separate',
  selectedEventId?: string,
  values?: Record<string, string>,
  customName?: string,
  participationAction?: 'create_b1' | 'link_existing' | 'previous_year' | 'keep_missing',
  linkedB1EventItemId?: string,
  locationNames?: Record<string, string>,
): Promise<RepairSession> {
  return repairResponse(await fetch(`/api/v1/student/repair-sessions/${sessionId}/events/${eventItemId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      action,
      selected_event_id: selectedEventId,
      values,
      custom_name: customName,
      location_names: locationNames,
      participation_action: participationAction,
      linked_b1_event_item_id: linkedB1EventItemId,
    }),
  }))
}

export async function skipRepairEvents(sessionId: string): Promise<RepairSession> {
  return repairResponse(await fetch(`/api/v1/student/repair-sessions/${sessionId}/events/skip`, { method: 'POST' }))
}

export async function updateEventConsistency(
  sessionId: string,
  issueId: string,
  action: 'set' | 'keep',
  value?: string,
): Promise<RepairSession> {
  return repairResponse(await fetch(`/api/v1/student/repair-sessions/${sessionId}/event-checks/${issueId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, value }),
  }))
}

export async function undoRepairAction(sessionId: string): Promise<RepairSession> {
  return repairResponse(await fetch(`/api/v1/student/repair-sessions/${sessionId}/undo`, { method: 'POST' }))
}
