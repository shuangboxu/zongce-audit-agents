import type { AuditItem, AuditResult } from '../types/assistant'
import type {
  AuditReviewGroup, AuditReviewTarget, AuditRevisionChange, AuditStudentOverviewStatus, AuditStudentStatus,
  RecordAuditDecision,
} from '../types/audit-workspace'

function normalized(value: unknown): string {
  return String(value ?? '')
    .normalize('NFKC')
    .toLowerCase()
    .replace(/(?:19|20)\d{2}[年\-/.]?/g, '')
    .replace(/[\s\p{P}\p{S}]+/gu, '')
}

function fieldValue(item: AuditItem, key: string): string {
  return item.fields.find((field) => field.key === key)?.value || ''
}

function titleOf(item: AuditItem): string {
  return item.fields.find((field) => ['name', 'organization', 'activity'].includes(field.key))?.value
    || `${item.category_label} ${item.index}`
}

function editDistance(left: string, right: string): number {
  if (!left) return right.length
  if (!right) return left.length
  const previous = Array.from({ length: right.length + 1 }, (_, index) => index)
  for (let i = 1; i <= left.length; i += 1) {
    let diagonal = previous[0]
    previous[0] = i
    for (let j = 1; j <= right.length; j += 1) {
      const above = previous[j]
      previous[j] = Math.min(previous[j] + 1, previous[j - 1] + 1, diagonal + (left[i - 1] === right[j - 1] ? 0 : 1))
      diagonal = above
    }
  }
  return previous[right.length]
}

function textSimilarity(left: string, right: string): number {
  const a = normalized(left)
  const b = normalized(right)
  if (!a && !b) return 1
  if (!a || !b) return 0
  if (a === b) return 1
  if (a.includes(b) || b.includes(a)) return Math.min(a.length, b.length) / Math.max(a.length, b.length)
  return Math.max(0, 1 - editDistance(a, b) / Math.max(a.length, b.length))
}

function itemSimilarity(previous: AuditItem, current: AuditItem): number {
  if (previous.category_key !== current.category_key) return 0
  const name = textSimilarity(titleOf(previous), titleOf(current))
  const date = normalized(fieldValue(previous, 'date')) === normalized(fieldValue(current, 'date')) ? 1 : 0
  const previousFields = new Map(previous.fields.map((field) => [field.key, normalized(field.value)]))
  const common = current.fields.filter((field) => previousFields.get(field.key) === normalized(field.value)).length
  const fieldScore = common / Math.max(previous.fields.length, current.fields.length, 1)
  const previousProofs = new Set(previous.proof_files)
  const proofOverlap = current.proof_files.some((proof) => previousProofs.has(proof)) ? 1 : 0
  return name * 0.55 + date * 0.2 + fieldScore * 0.2 + proofOverlap * 0.05
}

function changedFields(previous: AuditItem, current: AuditItem): string[] {
  const oldFields = new Map(previous.fields.map((field) => [field.key, normalized(field.value)]))
  const currentFields = new Map(current.fields.map((field) => [field.key, normalized(field.value)]))
  return [...new Set([...oldFields.keys(), ...currentFields.keys()])]
    .filter((key) => oldFields.get(key) !== currentFields.get(key))
}

function proofDifference(previous: AuditItem, current: AuditItem, oldHashes: Record<string, string>, newHashes: Record<string, string>) {
  const oldValues = new Set(previous.proof_files.map((name) => oldHashes[name] || `name:${name}`))
  const newValues = new Set(current.proof_files.map((name) => newHashes[name] || `name:${name}`))
  return {
    added: current.proof_files.filter((name) => !oldValues.has(newHashes[name] || `name:${name}`)),
    removed: previous.proof_files.filter((name) => !newValues.has(oldHashes[name] || `name:${name}`)),
  }
}

function profileFingerprint(result: AuditResult): string {
  const student = result.student || {}
  return JSON.stringify(Object.entries(student).sort(([a], [b]) => a.localeCompare(b)))
}

export function ambiguousAuditMatches(previous: AuditResult | null, current: AuditResult): Array<{ current_record_id: string; candidate_record_ids: string[] }> {
  if (!previous || previous.source_kind === 'assistant_standard' || current.source_kind === 'assistant_standard') return []
  return (current.items || []).flatMap((item) => {
    const ranked = (previous.items || [])
      .map((candidate) => ({ candidate, score: itemSimilarity(candidate, item) }))
      .filter((entry) => entry.score >= 0.72)
      .sort((left, right) => right.score - left.score)
    if (ranked.length < 2 || ranked[0].score - ranked[1].score >= 0.08) return []
    return [{
      current_record_id: item.record_id,
      candidate_record_ids: ranked.filter((entry) => ranked[0].score - entry.score < 0.08).map((entry) => entry.candidate.record_id),
    }]
  })
}

export function diffAuditResults(
  previous: AuditResult | null,
  current: AuditResult,
  matchOverrides: Record<string, string> = {},
): AuditRevisionChange[] {
  if (!previous) {
    return (current.items || []).map((item) => ({
      kind: 'record_added', record_id: item.record_id, category_key: item.category_key,
      summary: `新增 ${titleOf(item)}`, changed_fields: item.fields.map((field) => field.key),
      proof_added: [...item.proof_files], proof_removed: [], current_item: item,
    }))
  }
  const changes: AuditRevisionChange[] = []
  if (profileFingerprint(previous) !== profileFingerprint(current)) {
    changes.push({ kind: 'profile_changed', record_id: 'profile', summary: '基本信息有修改', changed_fields: ['profile'], proof_added: [], proof_removed: [] })
  }
  if (JSON.stringify(previous.issues) !== JSON.stringify(current.issues)) {
    changes.push({ kind: 'system_changed', record_id: 'system', summary: '自动检查结果有变化', changed_fields: ['issues'], proof_added: [], proof_removed: [] })
  }

  const oldItems = [...(previous.items || [])]
  const newItems = [...(current.items || [])]
  const matchedOld = new Set<number>()
  const matches = new Map<number, number>()

  newItems.forEach((item, newIndex) => {
    const previousId = matchOverrides[item.record_id]
    if (!previousId) return
    const oldIndex = oldItems.findIndex((candidate, index) => !matchedOld.has(index) && candidate.record_id === previousId)
    if (oldIndex >= 0) {
      matchedOld.add(oldIndex)
      matches.set(newIndex, oldIndex)
    }
  })

  newItems.forEach((item, newIndex) => {
    if (current.source_kind !== 'assistant_standard' || previous.source_kind !== 'assistant_standard') return
    const oldIndex = oldItems.findIndex((candidate, index) => !matchedOld.has(index) && candidate.record_id === item.record_id)
    if (oldIndex >= 0) {
      matchedOld.add(oldIndex)
      matches.set(newIndex, oldIndex)
    }
  })

  newItems.forEach((item, newIndex) => {
    if (matches.has(newIndex)) return
    const ranked = oldItems
      .map((candidate, index) => ({ index, score: matchedOld.has(index) ? 0 : itemSimilarity(candidate, item) }))
      .sort((left, right) => right.score - left.score)
    if (ranked[0]?.score >= 0.72 && ranked[0].score - (ranked[1]?.score || 0) >= 0.08) {
      matchedOld.add(ranked[0].index)
      matches.set(newIndex, ranked[0].index)
    }
  })

  const oldHashes = previous.file_fingerprints || {}
  const newHashes = current.file_fingerprints || {}
  newItems.forEach((item, newIndex) => {
    const oldIndex = matches.get(newIndex)
    if (oldIndex === undefined) {
      changes.push({
        kind: 'record_added', record_id: item.record_id, category_key: item.category_key,
        summary: `新增 ${titleOf(item)}`, changed_fields: item.fields.map((field) => field.key),
        proof_added: [...item.proof_files], proof_removed: [], current_item: item,
      })
      return
    }
    const oldItem = oldItems[oldIndex]
    const fields = changedFields(oldItem, item)
    const proofs = proofDifference(oldItem, item, oldHashes, newHashes)
    const eventChanged = JSON.stringify(oldItem.event_reference || null) !== JSON.stringify(item.event_reference || null)
    if (!fields.length && !proofs.added.length && !proofs.removed.length && !eventChanged) {
      if (oldItem.record_id !== item.record_id) changes.push({
        kind: 'record_matched', record_id: item.record_id, previous_record_id: oldItem.record_id,
        category_key: item.category_key, summary: `${titleOf(item)}与上一版本记录对应`,
        changed_fields: [], proof_added: [], proof_removed: [], previous_item: oldItem, current_item: item,
      })
      return
    }
    if (eventChanged) fields.push('event_reference')
    changes.push({
      kind: 'record_modified', record_id: item.record_id, previous_record_id: oldItem.record_id,
      category_key: item.category_key, summary: `${titleOf(item)}有修改`, changed_fields: fields,
      proof_added: proofs.added, proof_removed: proofs.removed, previous_item: oldItem, current_item: item,
    })
  })
  oldItems.forEach((item, index) => {
    if (matchedOld.has(index)) return
    changes.push({
      kind: 'record_removed', record_id: item.record_id, category_key: item.category_key,
      summary: `删除 ${titleOf(item)}`, changed_fields: [], proof_added: [], proof_removed: [...item.proof_files], previous_item: item,
    })
  })
  const workbookHash = (value: AuditResult, kind: '表1：' | '表2：') => {
    const entry = Object.entries(value.file_fingerprints || {}).find(([name]) => name.includes(kind) && name.toLowerCase().endsWith('.xlsx'))
    return entry?.[1] || ''
  }
  const table1Changed = workbookHash(previous, '表1：') !== workbookHash(current, '表1：')
  const table2Changed = workbookHash(previous, '表2：') !== workbookHash(current, '表2：')
  const explainedTable1 = changes.some((change) => ['profile_changed', 'record_added', 'record_removed', 'record_modified', 'record_matched'].includes(change.kind))
  if ((table2Changed || (table1Changed && !explainedTable1)) && !changes.some((change) => change.kind === 'system_changed')) {
    changes.unshift({
      kind: 'system_changed', record_id: 'system',
      summary: table2Changed ? '表2文件发生变化，需要重新核对' : '表1存在无法归因到记录字段的变化',
      changed_fields: [table2Changed ? 'table2' : 'table1'], proof_added: [], proof_removed: [],
    })
  }
  return changes
}

export function decisionKeyForRecord(recordId: string): string {
  return `record:${recordId}`
}

function targetWasChanged(decision: RecordAuditDecision, change: AuditRevisionChange): boolean {
  if (decision.target === 'proofs') return Boolean(change.proof_added.length || change.proof_removed.length)
  if (decision.target?.startsWith('field:')) return change.changed_fields.includes(decision.target.slice(6))
  return change.kind !== 'record_removed'
}

export function inheritAuditDecisions(
  previous: Record<string, RecordAuditDecision>,
  changes: AuditRevisionChange[],
  revisionId: string,
): Record<string, RecordAuditDecision> {
  const result: Record<string, RecordAuditDecision> = {}
  const changedCurrent = new Map(changes.filter((change) => change.kind === 'record_modified').map((change) => [change.record_id, change]))
  const added = new Set(changes.filter((change) => change.kind === 'record_added').map((change) => change.record_id))
  const matchedPrevious = new Map(
    changes.filter((change) => ['record_modified', 'record_matched'].includes(change.kind) && change.previous_record_id)
      .map((change) => [change.previous_record_id as string, change.record_id]),
  )

  for (const [key, decision] of Object.entries(previous)) {
    if (key === 'profile') {
      result.profile = changes.some((change) => change.kind === 'profile_changed')
        ? { status: 'pending', note: '', revision_id: revisionId, revision_state: 'changed' }
        : { ...decision, revision_id: revisionId, revision_state: 'unchanged' }
      continue
    }
    if (key === 'system') {
      result.system = changes.some((change) => change.kind === 'system_changed')
        ? { status: 'pending', note: '', revision_id: revisionId, revision_state: 'changed' }
        : { ...decision, revision_id: revisionId, revision_state: 'unchanged' }
      continue
    }
    if (!key.startsWith('record:')) continue
    const oldId = key.slice(7)
    const currentId = matchedPrevious.get(oldId) || oldId
    const change = changedCurrent.get(currentId)
    if (!change && !added.has(currentId)) {
      result[decisionKeyForRecord(currentId)] = { ...decision, revision_id: revisionId, revision_state: 'unchanged' }
      continue
    }
    if (!change) continue
    if (decision.status === 'rejected' && !targetWasChanged(decision, change)) {
      result[decisionKeyForRecord(currentId)] = { ...decision, revision_id: revisionId, revision_state: 'unaddressed' }
    } else {
      result[decisionKeyForRecord(currentId)] = {
        status: 'pending', note: '', revision_id: revisionId,
        revision_state: decision.status === 'rejected' ? 'addressed' : 'changed',
      }
    }
  }
  for (const recordId of added) {
    result[decisionKeyForRecord(recordId)] ||= { status: 'pending', note: '', revision_id: revisionId, revision_state: 'added' }
  }
  for (const change of changes.filter((item) => item.kind === 'record_removed')) {
    result[`removed:${change.record_id}`] = { status: 'pending', note: '', revision_id: revisionId, revision_state: 'removed' }
  }
  return result
}

export function reviewTargets(result: AuditResult, changes: AuditRevisionChange[]): AuditReviewTarget[] {
  const targets: AuditReviewTarget[] = [{
    id: 'profile', kind: 'profile', label: '基本信息', title: result.student?.name || '学生基本信息', student: result.student,
    change: changes.find((change) => change.kind === 'profile_changed'),
  }]
  if (result.issues.length) targets.push({
    id: 'system', kind: 'system', label: '系统检查',
    title: `${result.issues.length} 个自动检查问题${blockingAuditIssues(result).length ? '（含阻断项）' : ''}`, issues: result.issues,
    change: changes.find((change) => change.kind === 'system_changed'),
  })
  for (const item of result.items || []) {
    targets.push({
      id: decisionKeyForRecord(item.record_id), kind: 'record', label: item.proof_prefix, title: titleOf(item), item,
      change: changes.find((change) => change.record_id === item.record_id && ['record_added', 'record_modified'].includes(change.kind)),
    })
  }
  for (const change of changes.filter((item) => item.kind === 'record_removed')) {
    targets.push({ id: `removed:${change.record_id}`, kind: 'removed', label: '已删除', title: change.summary, previous_item: change.previous_item, change })
  }
  return targets
}

function linkedRecordNumbers(value?: string): string[] {
  return String(value || '').split(/[、,，;；\s]+/).map((part) => part.trim()).filter((part) => part && !['无', '未记录'].includes(part))
}

export function reviewGroups(targets: AuditReviewTarget[]): AuditReviewGroup[] {
  const byRecordNumber = new Map(targets.flatMap((target) => {
    const recordNumber = target.item?.event_reference?.record_number?.trim()
    return recordNumber ? [[recordNumber, target] as const] : []
  }))
  const linkedTargets = new Map<string, AuditReviewTarget[]>()
  const linkedOwners = new Map<string, string>()

  for (const target of targets) {
    const item = target.item
    const reference = item?.event_reference
    if (item?.category_key !== 'b1' || !reference?.record_number || !reference.link_group_id) continue
    const related = linkedRecordNumbers(reference.linked_b2_records)
      .map((recordNumber) => byRecordNumber.get(recordNumber))
      .filter((candidate): candidate is AuditReviewTarget => Boolean(
        candidate?.item?.category_key === 'b2'
        && candidate.item.event_reference?.linked_b1_record === reference.record_number
        && candidate.item.event_reference?.link_group_id === reference.link_group_id,
      ))
    if (related.length) {
      linkedTargets.set(target.id, related)
      related.forEach((candidate) => linkedOwners.set(candidate.id, target.id))
    }
  }

  const consumed = new Set<string>()
  const groups: AuditReviewGroup[] = []
  for (const target of targets) {
    if (consumed.has(target.id)) continue
    if (linkedOwners.has(target.id)) continue
    const related = linkedTargets.get(target.id) || []
    const members = [target, ...related]
    members.forEach((member) => consumed.add(member.id))
    groups.push({
      id: related.length ? `linked:${target.id}` : `single:${target.id}`,
      label: members.map((member) => member.label).join(' + '),
      title: target.item?.event_reference?.catalog_event_name || target.title,
      targets: members,
      linked: Boolean(related.length),
    })
  }
  return groups
}

export function studentAuditStatus(
  result: AuditResult,
  decisions: Record<string, RecordAuditDecision>,
  targets: AuditReviewTarget[],
  hasPreviousRevision: boolean,
): AuditStudentStatus {
  if (result.status === 'invalid') return 'invalid'
  const values = targets.map((target) => decisions[target.id]?.status || 'pending')
  if (values.includes('rejected')) return 'returned'
  if (values.length && values.every((status) => status === 'approved') && !blockingAuditIssues(result).length) return 'approved'
  if (hasPreviousRevision && targets.some((target) => target.change)) return 'resubmitted'
  if (values.some((status) => status !== 'pending')) return 'in_progress'
  return 'pending'
}

export function studentOverviewStatus(status: AuditStudentStatus): AuditStudentOverviewStatus {
  if (status === 'approved') return 'approved'
  if (status === 'returned') return 'returned'
  return 'pending'
}

export function blockingAuditIssues(result: AuditResult): string[] {
  const blocking = /(模板版本或结构.*不兼容|内容无法按兼容模板读取|表1逐项字段无法读取|工作表保护已被移除|可直接修改的公式|可直接修改的序号、分数或总分|表2基础信息、项目详情或分数与表1不一致|工作区统计学期不一致|工作区班级不一致|工作区模板版本不一致)/
  return result.issues.filter((issue) => blocking.test(issue))
}

export function changeCounts(changes: AuditRevisionChange[]) {
  return {
    modified: changes.filter((change) => ['profile_changed', 'system_changed', 'record_modified'].includes(change.kind)).length,
    added: changes.filter((change) => change.kind === 'record_added').length,
    removed: changes.filter((change) => change.kind === 'record_removed').length,
  }
}
