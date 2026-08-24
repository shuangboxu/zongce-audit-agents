<script setup lang="ts">
import { downloadZip } from 'client-zip'
import { computed, onBeforeUnmount, onMounted, provide, ref } from 'vue'
import { auditArchives } from '../api/assistant-api'
import { CURRENT_AUDIT_PARSER_VERSION, type AuditResult } from '../types/assistant'
import type {
  AuditStudentOverviewStatus, AuditStudentStatus, AuditSubmissionRevision, AuditWorkspaceConflict, AuditWorkspaceState, AuditWorkspaceStudent, RecordAuditDecision,
} from '../types/audit-workspace'
import { leaderAuditContextKey } from '../types/leader-audit-context'
import type { AuditTargetDecision } from '../types/leader-audit-context'
import { blockingAuditIssues, changeCounts, reviewGroups, reviewTargets, studentOverviewStatus } from '../services/audit-diff'
import {
  addAuditConflict, applyStudentDecision, auditResultHasStableIndexes, chooseAuditWorkspace, cleanupFailedAuditTransactions, commitAuditSubmission, deleteAuditStudent, discoverAuditWorkspace, ensureAuditWorkspacePermission,
  forgetAuditWorkspace, importAuditArchive, loadAuditRevision, loadAuditWorkspace, loadWorkspaceStudents,
  incompleteAuditTransactions, normalizeStudentDirectory, normalizedAuditArchive, readAuditObject, reidentifyAuditStudent,
  rememberAuditWorkspace, rememberedAuditWorkspace, resolveAuditConflict, resolveOrdinaryRecordMatch, restoreRevisionDirectory, saveAuditWorkspace,
  persistStudentAuditState, replaceAuditArchive, revisionObjectHash, supportsAuditWorkspace, table1FromStudentDirectory,
  table2FromStudentDirectory, verifyAuditWorkspace,
} from '../services/audit-workspace'

const directory = ref<FileSystemDirectoryHandle | null>(null)
const remembered = ref<FileSystemDirectoryHandle | null>(null)
const workspace = ref<AuditWorkspaceState | null>(null)
const students = ref<AuditWorkspaceStudent[]>([])
const restoring = ref(true)
const selectedKey = ref('')
const selectedTargetIndex = ref(0)
const previousRevision = ref<AuditSubmissionRevision | null>(null)
const busy = ref(false)
const message = ref('')
const search = ref('')
const statusFilter = ref<'all' | AuditStudentOverviewStatus>('all')
const deleteImportedZip = ref(true)
const forceIncludeIncomplete = ref(false)
const temporaryFiles = ref<File[]>([])
const temporaryResults = ref<AuditResult[]>([])
const workspaceIssues = ref<string[]>([])
const pendingArchives = ref(new Map<string, File>())
const identityDrafts = ref<Record<string, { name: string; student_id: string }>>({})
const summarySort = ref<AuditWorkspaceState['summary_sort']>('student_id')
const matchDrafts = ref<Record<string, string>>({})
let decisionWriteQueue: Promise<void> = Promise.resolve()
const auditProgress = ref({ active: false, detail: '', current: 0, total: 0 })
const AUDIT_PROGRESS_REVEAL_DELAY_MS = 700
let auditProgressRevealTimer: ReturnType<typeof setTimeout> | undefined

const auditProgressPercent = computed(() => auditProgress.value.total
  ? Math.min(100, Math.round(auditProgress.value.current / auditProgress.value.total * 100))
  : 0)
const auditProgressCount = computed(() => auditProgress.value.total
  ? `${Math.min(Math.floor(auditProgress.value.current) + 1, auditProgress.value.total)} / ${auditProgress.value.total} 份`
  : '准备中')

function updateAuditProgress(detail: string, current = auditProgress.value.current, total = auditProgress.value.total) {
  auditProgress.value = { active: auditProgress.value.active, detail, current, total }
}

function beginAuditProgress(detail: string) {
  if (auditProgressRevealTimer) clearTimeout(auditProgressRevealTimer)
  auditProgress.value = { active: false, detail, current: 0, total: 0 }
  auditProgressRevealTimer = setTimeout(() => {
    auditProgressRevealTimer = undefined
    auditProgress.value.active = true
  }, AUDIT_PROGRESS_REVEAL_DELAY_MS)
}

function finishAuditProgress() {
  if (auditProgressRevealTimer) clearTimeout(auditProgressRevealTimer)
  auditProgressRevealTimer = undefined
  auditProgress.value.active = false
}

onBeforeUnmount(() => {
  if (auditProgressRevealTimer) clearTimeout(auditProgressRevealTimer)
})

const statusLabels: Record<AuditStudentStatus, string> = {
  pending: '待审核',
  in_progress: '审核中',
  returned: '已退回',
  resubmitted: '已重新提交',
  approved: '已通过',
  invalid: '文件异常',
}

const overviewStatusLabels: Record<AuditStudentOverviewStatus, string> = {
  pending: '待审核',
  returned: '已退回',
  approved: '已通过',
}

function overviewStatus(student: AuditWorkspaceStudent): AuditStudentOverviewStatus {
  return studentOverviewStatus(student.state.status)
}

const filteredStudents = computed(() => {
  const keyword = search.value.trim().toLowerCase()
  return students.value.filter((student) => {
    if (statusFilter.value !== 'all' && overviewStatus(student) !== statusFilter.value) return false
    if (!keyword) return true
    const profile = student.revision.result.student
    return [profile?.name, profile?.student_id, profile?.class_name, profile?.major, student.revision.result.template_version, student.state.directory_name]
      .some((value) => String(value || '').toLowerCase().includes(keyword))
  })
})
const selected = computed(() => students.value.find((student) => student.state.student_key === selectedKey.value) || filteredStudents.value[0] || null)
const targets = computed(() => selected.value ? reviewTargets(selected.value.revision.result, selected.value.revision.changes) : [])
const targetGroups = computed(() => reviewGroups(targets.value))
const selectedTarget = computed(() => targets.value[selectedTargetIndex.value] || targets.value[0] || null)
const selectedGroup = computed(() => targetGroups.value.find((group) => group.targets.some((target) => target.id === selectedTarget.value?.id)) || targetGroups.value[0] || null)
const selectedDecision = computed(() => selected.value && selectedTarget.value ? selected.value.state.decisions[selectedTarget.value.id] : undefined)
const stats = computed(() => Object.fromEntries(
  (Object.keys(overviewStatusLabels) as AuditStudentOverviewStatus[])
    .map((status) => [status, students.value.filter((student) => overviewStatus(student) === status).length]),
) as Record<AuditStudentOverviewStatus, number>)
const selectedChangeCounts = computed(() => selected.value ? changeCounts(selected.value.revision.changes) : { modified: 0, added: 0, removed: 0 })
const openConflicts = computed(() => workspace.value?.conflicts.filter((conflict) => conflict.status === 'open') || [])
const inclusionRows = computed(() => students.value.map((student) => {
  const blockers = blockingAuditIssues(student.revision.result)
  const reasons = student.state.status === 'approved' && !blockers.length
    ? [] : [...blockers, statusLabels[student.state.status] === '已通过' ? '' : `当前状态：${statusLabels[student.state.status]}`].filter(Boolean)
  return { student, included: !reasons.length, reasons }
}))

function decisionLabel(status?: RecordAuditDecision['status']): string {
  return { pending: '待审核', approved: '已通过', rejected: '已驳回' }[status || 'pending']
}

function identityValue(conflictId: string, key: 'name' | 'student_id'): string {
  return identityDrafts.value[conflictId]?.[key] || ''
}

function updateIdentity(conflictId: string, key: 'name' | 'student_id', event: Event) {
  const draft = identityDrafts.value[conflictId] || { name: '', student_id: '' }
  draft[key] = (event.target as HTMLInputElement).value
  identityDrafts.value[conflictId] = draft
}

function matchCandidateValue(currentRecordId: string, candidates: string[]): string {
  return matchDrafts.value[currentRecordId] || candidates[0] || ''
}

function updateMatchCandidate(currentRecordId: string, event: Event) {
  matchDrafts.value[currentRecordId] = (event.target as HTMLSelectElement).value
}

function previousRecordTitle(recordId: string): string {
  const item = previousRevision.value?.result.items?.find((candidate) => candidate.record_id === recordId)
  return item?.fields.find((field) => ['name', 'organization', 'activity'].includes(field.key))?.value || recordId
}

onMounted(async () => {
  try {
    if (!supportsAuditWorkspace()) return
    remembered.value = await rememberedAuditWorkspace()
    if (remembered.value) await openWorkspace(remembered.value, false)
  } finally {
    restoring.value = false
  }
})

async function chooseWorkspace() {
  try {
    await decisionWriteQueue
    await openWorkspace(await chooseAuditWorkspace(), false)
  } catch (problem) {
    if ((problem as DOMException)?.name !== 'AbortError') message.value = problem instanceof Error ? problem.message : '无法打开审核工作区。'
  }
}

async function openWorkspace(handle: FileSystemDirectoryHandle, requestPermission = true) {
  if (!await ensureAuditWorkspacePermission(handle, requestPermission)) {
    remembered.value = handle
    message.value = '需要重新授权上次审核工作区。'
    return
  }
  directory.value = handle
  remembered.value = handle
  await rememberAuditWorkspace(handle)
  workspace.value = await loadAuditWorkspace(handle)
  summarySort.value = workspace.value.summary_sort
  students.value = await loadWorkspaceStudents(handle, workspace.value)
  if (!selectedKey.value || !students.value.some((student) => student.state.student_key === selectedKey.value)) {
    selectedKey.value = students.value[0]?.state.student_key || ''
  }
  await loadPreviousRevision()
  message.value = students.value.length
    ? `已从本地恢复 ${students.value.length} 名学生，正在后台检查目录变化…`
    : '工作区已打开，正在扫描学生目录和ZIP…'
  void refreshWorkspace()
}

async function exitWorkspace() {
  await decisionWriteQueue
  await forgetAuditWorkspace()
  directory.value = null
  remembered.value = null
  workspace.value = null
  students.value = []
  selectedKey.value = ''
  message.value = '已退出本地审核工作区。'
}

async function analyzeOne(file: File): Promise<AuditResult> {
  return (await auditArchives([file])).results[0]
}

async function refreshWorkspace() {
  if (!directory.value || !workspace.value) return
  busy.value = true
  await decisionWriteQueue
  message.value = '正在扫描本地目录并比较学生最新提交…'
  beginAuditProgress('正在扫描学生目录和待导入 ZIP…')
  try {
    const discovery = await discoverAuditWorkspace(directory.value)
    pendingArchives.value = new Map(discovery.archives.map((file) => [file.name, file]))
    let changed = 0
    let imported = 0
    const pendingSubmissions = discovery.submissions.filter((submission) => {
      const state = Object.values(workspace.value!.students).find((item) => item.directory_name === submission.directory_name)
      if (!state) return true
      const loaded = students.value.find((item) => item.state.student_key === state.student_key)
      return !loaded || loaded.revision.tree_fingerprint !== submission.tree_fingerprint
        || !auditResultHasStableIndexes(loaded.revision.result)
        || loaded.revision.result.audit_parser_version !== CURRENT_AUDIT_PARSER_VERSION
    })
    const totalJobs = pendingSubmissions.length + discovery.archives.length

    if (pendingSubmissions.length) {
      updateAuditProgress(`正在分析 ${pendingSubmissions.length} 份有变化的学生目录…`, 0, totalJobs)
      const response = await auditArchives(pendingSubmissions.map((submission) => submission.archive))
      for (let index = 0; index < pendingSubmissions.length; index += 1) {
        const submission = pendingSubmissions[index]
        updateAuditProgress(`正在比较并保存 ${submission.directory_name}…`, index + 0.55, totalJobs)
        let result = response.results[index]
        const name = result.student?.name?.trim()
        const studentId = result.student?.student_id?.trim()
        if (name && studentId) {
          const existing = workspace.value.students[studentId]
          if (existing && existing.directory_name !== submission.directory_name) {
            await addAuditConflict(directory.value, workspace.value, {
              kind: 'duplicate', source_name: submission.directory_name, student_key: studentId,
              title: '发现重复学生目录', detail: `${submission.directory_name} 与 ${existing.canonical_name} 使用同一学号，未自动合并。`,
            })
            updateAuditProgress(`${submission.directory_name} 已转入待处理事项。`, index + 1, totalJobs)
            continue
          }
          const canonical = name + '+' + studentId
          if (submission.directory_name !== canonical) {
            await normalizeStudentDirectory(directory.value, submission.directory_name, canonical)
            submission.directory_name = canonical
            submission.archive = new File([submission.archive], canonical + '.zip', { type: 'application/zip' })
            result = await analyzeOne(submission.archive)
          }
        }
        if (!name || !studentId) {
          await addAuditConflict(directory.value, workspace.value, {
            kind: 'identity', source_name: submission.directory_name,
            title: '需要确认学生身份', detail: '表1、表2和目录名未能同时可靠识别姓名与学号。',
          })
        }
        await commitAuditSubmission(directory.value, workspace.value, submission, result)
        changed += 1
        updateAuditProgress(`${submission.directory_name} 已完成更新。`, index + 1, totalJobs)
      }
    }

    for (let archiveIndex = 0; archiveIndex < discovery.archives.length; archiveIndex += 1) {
      const source = discovery.archives[archiveIndex]
      const progressBase = pendingSubmissions.length + archiveIndex
      try {
        updateAuditProgress(`正在读取并解压 ${source.name}…`, progressBase + 0.1, totalJobs)
        const normalized = await normalizedAuditArchive(source)
        updateAuditProgress(`正在识别 ${source.name} 中的学生和综测记录…`, progressBase + 0.3, totalJobs)
        const firstResult = await analyzeOne(normalized)
        const studentId = firstResult.student?.student_id?.trim()
        const studentName = firstResult.student?.name?.trim()
        if (!studentId || !studentName) {
          await addAuditConflict(directory.value, workspace.value, {
            kind: 'identity', source_name: source.name,
            title: 'ZIP需要确认学生身份', detail: 'ZIP中的表格未能同时可靠识别姓名与学号，原ZIP已保留。',
          })
          updateAuditProgress(`${source.name} 无法确认身份，原 ZIP 已保留。`, progressBase + 1, totalJobs)
          continue
        }
        if (studentId && workspace.value.students[studentId]) {
          await addAuditConflict(directory.value, workspace.value, {
            kind: 'duplicate', source_name: source.name, student_key: studentId,
            title: '发现重复提交', detail: `${source.name} 对应的学生已经存在；原ZIP已保留，未覆盖个人目录。`,
          })
          updateAuditProgress(`${source.name} 为重复提交，原 ZIP 已保留。`, progressBase + 1, totalJobs)
          continue
        }
        updateAuditProgress(`正在解压并写入 ${studentName} 的学生目录…`, progressBase + 0.5, totalJobs)
        const importedSubmission = await importAuditArchive(directory.value, source, firstResult, deleteImportedZip.value)
        updateAuditProgress(`正在复核 ${studentName} 的解压结果…`, progressBase + 0.7, totalJobs)
        const finalResult = await analyzeOne(importedSubmission.archive)
        updateAuditProgress(
          deleteImportedZip.value
            ? `正在保存 ${studentName} 的审核版本，完成后删除原 ZIP…`
            : `正在保存 ${studentName} 的审核版本…`,
          progressBase + 0.88, totalJobs,
        )
        await commitAuditSubmission(directory.value, workspace.value, importedSubmission, finalResult)
        imported += 1
        updateAuditProgress(
          deleteImportedZip.value ? `${studentName} 已导入，原 ZIP 已删除。` : `${studentName} 已导入，原 ZIP 已保留。`,
          progressBase + 1, totalJobs,
        )
      } catch (problem) {
        await addAuditConflict(directory.value, workspace.value, {
          kind: 'import', source_name: source.name, title: 'ZIP导入失败',
          detail: problem instanceof Error ? problem.message : '导入失败，原ZIP已保留。',
        })
        updateAuditProgress(`${source.name} 导入失败，原 ZIP 已保留。`, progressBase + 1, totalJobs)
      }
    }

    updateAuditProgress('正在检查审核记录和本地文件完整性…', totalJobs, totalJobs)
    students.value = await loadWorkspaceStudents(directory.value, workspace.value)
    if (!selectedKey.value || !students.value.some((student) => student.state.student_key === selectedKey.value)) {
      selectedKey.value = students.value[0]?.state.student_key || ''
    }
    await loadPreviousRevision()
    const integrityIssues = await verifyAuditWorkspace(directory.value, workspace.value)
    const transactions = await incompleteAuditTransactions(directory.value)
    for (const issue of integrityIssues) await addAuditConflict(directory.value, workspace.value, {
      kind: 'integrity', title: '工作区完整性异常', detail: issue,
    })
    workspaceIssues.value = integrityIssues
    message.value = integrityIssues.length
      ? '扫描完成，但有 ' + integrityIssues.length + ' 项工作区异常需要处理：' + integrityIssues[0]
      : '扫描完成：' + students.value.length + ' 名学生，更新 ' + changed + ' 份，导入 ' + imported + ' 份'
        + (transactions.length ? `，另有 ${transactions.length} 个可清理的中断事务` : '') + '。'
  } catch (problem) {
    message.value = problem instanceof Error ? problem.message : '审核工作区扫描失败。'
  } finally {
    busy.value = false
    finishAuditProgress()
  }
}

async function selectStudent(studentKey: string) {
  selectedKey.value = studentKey
  selectedTargetIndex.value = 0
  await loadPreviousRevision()
}

async function loadPreviousRevision() {
  previousRevision.value = null
  if (!directory.value || !selected.value?.revision.parent_revision_id) return
  try {
    previousRevision.value = await loadAuditRevision(directory.value, selected.value.revision.parent_revision_id)
  } catch {
    message.value = '上一提交版本无法读取，当前材料仍可继续审核。'
  }
}

async function resolveProof(name: string, previous: boolean): Promise<File> {
  if (!directory.value || !selected.value) throw new Error('审核工作区未打开。')
  const result = previous ? previousRevision.value?.result : selected.value.revision.result
  const revision = previous ? previousRevision.value : selected.value.revision
  const hash = result?.file_fingerprints?.[name] || revisionObjectHash(revision, name)
  if (!hash) throw new Error('历史材料索引缺失，可以刷新工作区重新建立快照。')
  const object = await readAuditObject(directory.value, hash)
  const type = name.toLowerCase().endsWith('.pdf') ? 'application/pdf'
    : /\.(jpg|jpeg)$/i.test(name) ? 'image/jpeg'
      : name.toLowerCase().endsWith('.png') ? 'image/png'
        : name.toLowerCase().endsWith('.webp') ? 'image/webp' : 'application/octet-stream'
  return new File([object], name.split('/').at(-1) || name, { type })
}

async function decideMany(entries: AuditTargetDecision[]): Promise<string | null> {
  if (!directory.value || !workspace.value || !selected.value || !selectedTarget.value) return null
  const root = directory.value
  const currentWorkspace = workspace.value
  const currentStudent = selected.value
  const currentGroup = selectedGroup.value
  for (const entry of entries) {
    if (!targets.value.some((target) => target.id === entry.targetId)) continue
    applyStudentDecision(currentWorkspace, currentStudent, entry.targetId, entry.decision)
  }
  decisionWriteQueue = decisionWriteQueue
    .then(() => persistStudentAuditState(root, currentWorkspace, currentStudent))
    .catch((problem) => {
      message.value = problem instanceof Error
        ? `审核决定尚未写入本地：${problem.message}。请停止审核并重试。`
        : '审核决定尚未写入本地，请停止审核并重试。'
    })
  const currentPending = currentGroup?.targets.find((target) => currentStudent.state.decisions[target.id]?.status === 'pending')
  if (currentPending) {
    selectedTargetIndex.value = targets.value.findIndex((target) => target.id === currentPending.id)
    return currentPending.id
  }
  const currentGroupIndex = currentGroup ? targetGroups.value.findIndex((group) => group.id === currentGroup.id) : -1
  const nextPending = targetGroups.value.slice(currentGroupIndex + 1)
    .flatMap((group) => group.targets)
    .find((target) => currentStudent.state.decisions[target.id]?.status === 'pending')
  if (nextPending) {
    selectedTargetIndex.value = targets.value.findIndex((target) => target.id === nextPending.id)
    return nextPending.id
  }
  return null
}

async function decide(decision: RecordAuditDecision): Promise<string | null> {
  if (!selectedTarget.value) return null
  return decideMany([{ targetId: selectedTarget.value.id, decision }])
}

async function resolveMatch(currentRecordId: string, candidates: string[]) {
  if (!directory.value || !workspace.value || !selected.value) return
  try {
    await resolveOrdinaryRecordMatch(
      directory.value, workspace.value, selected.value, currentRecordId, matchCandidateValue(currentRecordId, candidates),
    )
    message.value = '已确认普通表格中新旧记录的对应关系，差异和审核状态已重新计算。'
  } catch (problem) {
    message.value = problem instanceof Error ? problem.message : '记录对应关系保存失败。'
  }
}

async function dismissConflict(conflict: AuditWorkspaceConflict) {
  if (!directory.value || !workspace.value) return
  await resolveAuditConflict(directory.value, workspace.value, conflict.id)
}

async function applyConflictIdentity(conflict: AuditWorkspaceConflict) {
  if (!directory.value || !workspace.value || !conflict.source_name) return
  const identity = identityDrafts.value[conflict.id]
  if (!identity?.name.trim() || !/^\d{6,20}$/.test(identity.student_id.trim())) {
    message.value = '请填写姓名和6至20位数字学号。'
    return
  }
  busy.value = true
  try {
    const existingStudent = students.value.find((item) => item.state.directory_name === conflict.source_name)
    if (existingStudent) {
      await reidentifyAuditStudent(directory.value, workspace.value, existingStudent, identity.name, identity.student_id)
    } else {
      const source = pendingArchives.value.get(conflict.source_name)
      if (!source) throw new Error('原ZIP已移动，请刷新工作区后重试。')
      const normalized = await normalizedAuditArchive(source)
      const analyzed = await analyzeOne(normalized)
      analyzed.student = { ...(analyzed.student || {}), name: identity.name.trim(), student_id: identity.student_id.trim() }
      const submission = await importAuditArchive(directory.value, source, analyzed, deleteImportedZip.value)
      await commitAuditSubmission(directory.value, workspace.value, submission, analyzed)
    }
    await resolveAuditConflict(directory.value, workspace.value, conflict.id)
    await refreshWorkspace()
  } catch (problem) {
    message.value = problem instanceof Error ? problem.message : '身份确认失败。'
  } finally {
    busy.value = false
  }
}

async function cleanupTransactions() {
  if (!directory.value) return
  const count = await cleanupFailedAuditTransactions(directory.value)
  message.value = count ? `已清理 ${count} 个失败事务；学生原ZIP和正式目录均未删除。` : '没有可清理的失败事务。'
}

async function restoreSelected() {
  if (!directory.value || !selected.value) return
  try {
    await restoreRevisionDirectory(directory.value, selected.value.revision, selected.value.state.directory_name)
    message.value = '已从本地历史对象恢复当前版本文件，正在重新扫描。'
    await refreshWorkspace()
  } catch (problem) {
    message.value = problem instanceof Error ? problem.message : '历史版本恢复失败。'
  }
}

async function replaceStudent(student: AuditWorkspaceStudent, event: Event) {
  const input = event.target as HTMLInputElement
  const source = input.files?.[0]
  if (!source || !directory.value || !workspace.value) return
  busy.value = true
  try {
    const normalized = await normalizedAuditArchive(source)
    const result = await analyzeOne(normalized)
    const expectedId = student.revision.result.student?.student_id?.trim() || student.state.student_key
    const replacementId = result.student?.student_id?.trim()
    if (!replacementId || replacementId !== expectedId) {
      throw new Error(`所选ZIP的学号与${student.state.canonical_name}不一致，已停止替换。请确认材料属于同一名学生。`)
    }
    const submission = await replaceAuditArchive(directory.value, student, normalized)
    const committed = await commitAuditSubmission(directory.value, workspace.value, submission, result)
    students.value = await loadWorkspaceStudents(directory.value, workspace.value)
    selectedKey.value = committed.state.student_key
    selectedTargetIndex.value = 0
    await loadPreviousRevision()
    if (committed.revision.revision_id === student.revision.revision_id) {
      message.value = `${committed.state.canonical_name}的替换材料与当前版本一致，审核进度保持不变。`
    } else {
      const counts = changeCounts(committed.revision.changes)
      message.value = `${committed.state.canonical_name}已替换：${counts.modified} 项修改、${counts.added} 项新增、${counts.removed} 项删除；未变化项目的审核进度已保留。`
    }
  } catch (problem) {
    message.value = problem instanceof Error ? problem.message : '学生材料替换失败，原审核记录仍保留。'
  } finally {
    input.value = ''
    busy.value = false
  }
}

async function removeStudent(student: AuditWorkspaceStudent) {
  if (!directory.value || !workspace.value || busy.value) return
  const displayName = student.revision.result.student?.name || student.state.canonical_name
  const confirmed = window.confirm(
    `将彻底删除“${displayName}”的学生目录、全部历史版本和审核进度，删除后无法恢复。\n\n如果只是更新了材料，请取消并使用“替换材料”。\n\n确认彻底删除？`,
  )
  if (!confirmed) return
  busy.value = true
  try {
    await deleteAuditStudent(directory.value, workspace.value, student)
    students.value = await loadWorkspaceStudents(directory.value, workspace.value)
    if (selectedKey.value === student.state.student_key) selectedKey.value = students.value[0]?.state.student_key || ''
    selectedTargetIndex.value = 0
    previousRevision.value = null
    workspaceIssues.value = await verifyAuditWorkspace(directory.value, workspace.value)
    message.value = `已彻底删除${displayName}的材料、历史版本和审核进度。此操作无法恢复。`
  } catch (problem) {
    message.value = problem instanceof Error ? problem.message : '学生数据删除失败。'
  } finally {
    busy.value = false
  }
}

function downloadBlob(blob: Blob, name: string) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = name
  link.click()
  URL.revokeObjectURL(link.href)
}

async function sha256Blob(blob: Blob): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer())
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('')
}

function exportFeedback() {
  const quote = (value: unknown) => '"' + String(value ?? '').replace(/"/g, '""') + '"'
  const rows = [['姓名', '学号', '审核状态', '记录', '决定', '问题位置', '理由']]
  for (const student of students.value) {
    const profile = student.revision.result.student
    for (const target of reviewTargets(student.revision.result, student.revision.changes)) {
      const decision = student.state.decisions[target.id]
      if (!decision || decision.status === 'approved') continue
      rows.push([
        profile?.name || '', profile?.student_id || '', statusLabels[student.state.status],
        target.label + ' ' + target.title, decision.status, decision.target || '', decision.note || '',
      ])
    }
  }
  const csv = '\uFEFF' + rows.map((row) => row.map(quote).join(',')).join('\r\n')
  downloadBlob(new Blob([csv], { type: 'text/csv;charset=utf-8' }), '班级综测审核反馈.csv')
}

function exportAuditJson() {
  if (!workspace.value) return
  downloadBlob(new Blob([JSON.stringify(workspace.value, null, 2)], { type: 'application/json' }), '班级综测审核记录.json')
}

function inclusionReportBlob(includedKeys = new Set(inclusionRows.value.filter((row) => row.included).map((row) => row.student.state.student_key))) {
  const quote = (value: unknown) => '"' + String(value ?? '').replace(/"/g, '""') + '"'
  const rows = [['姓名', '学号', '审核状态', '默认纳入汇总', '原因']]
  for (const student of students.value) {
    const included = includedKeys.has(student.state.student_key)
    const row = inclusionRows.value.find((item) => item.student.state.student_key === student.state.student_key)
    rows.push([
      student.revision.result.student?.name || '', student.revision.result.student?.student_id || '',
      statusLabels[student.state.status], included ? '是' : '否', included ? '' : row?.reasons.join('；') || '缺少可用表2',
    ])
  }
  return new Blob(['\uFEFF' + rows.map((row) => row.map(quote).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' })
}

function exportInclusionReport() {
  downloadBlob(inclusionReportBlob(), '班级综测汇总纳入排除清单.csv')
}

async function regeneratedStandardTable2(student: AuditWorkspaceStudent): Promise<File | null> {
  if (!directory.value) return null
  if (student.revision.result.source_kind !== 'assistant_standard') {
    return table2FromStudentDirectory(directory.value, student.state.directory_name)
  }
  const table1 = await table1FromStudentDirectory(directory.value, student.state.directory_name)
  if (!table1) return null
  const form = new FormData()
  form.append('table1_file', table1)
  form.append('accept_warnings', 'true')
  const response = await fetch('/api/v1/student/table2', { method: 'POST', body: form })
  if (!response.ok) throw new Error((await response.json().catch(() => null))?.message || '无法根据表1重新核算个人表2。')
  return new File([await response.blob()], `${student.state.canonical_name}-复核表2.xlsx`, {
    type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  })
}

async function mergeApprovedTable2() {
  if (!directory.value) return
  const approved = students.value.filter((student) => student.state.status === 'approved')
  const candidates = forceIncludeIncomplete.value ? students.value.filter((student) => student.state.status !== 'invalid') : approved
  const forcedCount = candidates.length - approved.length
  if (forcedCount > 0 && !window.confirm(`将强制纳入 ${forcedCount} 名尚未审核通过的学生，是否继续？`)) return
  if (!candidates.length) {
    message.value = '当前没有已经完成逐条审核的学生，未生成汇总表2。'
    return
  }
  busy.value = true
  try {
    if (workspace.value) {
      workspace.value.summary_sort = summarySort.value
      await saveAuditWorkspace(directory.value, workspace.value)
    }
    const form = new FormData()
    const excluded: string[] = []
    for (const student of candidates) {
      try {
        const file = await regeneratedStandardTable2(student)
        if (file) form.append('table2_files', file)
        else excluded.push(student.state.canonical_name)
      } catch {
        excluded.push(student.state.canonical_name)
      }
    }
    form.append('sort_by', summarySort.value)
    if (!form.getAll('table2_files').length) throw new Error('已通过学生中没有可用表2。')
    const response = await fetch('/api/v1/leader/table2-merge', { method: 'POST', body: form })
    if (!response.ok) throw new Error((await response.json().catch(() => null))?.message || '表2合并失败。')
    downloadBlob(await response.blob(), '班级表2汇总.xlsx')
    const includedKeys = new Set(candidates.filter((student) => !excluded.includes(student.state.canonical_name)).map((student) => student.state.student_key))
    downloadBlob(inclusionReportBlob(includedKeys), '班级综测汇总纳入排除清单.csv')
    message.value = '已汇总 ' + form.getAll('table2_files').length + ' 名学生'
      + (forcedCount ? '，其中 ' + forcedCount + ' 名为强制纳入' : '')
      + (excluded.length ? '，排除 ' + excluded.length + ' 名缺少表2的学生' : '') + '。'
  } catch (problem) {
    message.value = problem instanceof Error ? problem.message : '汇总表2生成失败。'
  } finally {
    busy.value = false
  }
}

async function mergedTable2ForStudents(candidates: AuditWorkspaceStudent[]): Promise<Blob> {
  const form = new FormData()
  for (const student of candidates) {
    const table2 = await regeneratedStandardTable2(student)
    if (!table2) throw new Error(`${student.state.canonical_name}缺少可用表2，不能生成正式辅导员审核包。`)
    form.append('table2_files', table2)
  }
  form.append('sort_by', summarySort.value)
  const response = await fetch('/api/v1/leader/table2-merge', { method: 'POST', body: form })
  if (!response.ok) throw new Error((await response.json().catch(() => null))?.message || '班级表2生成失败。')
  return response.blob()
}

async function exportCounselorPackage() {
  if (!directory.value || !workspace.value) return
  const candidates = students.value.filter((student) => student.state.status === 'approved' && !blockingAuditIssues(student.revision.result).length)
  if (!candidates.length) {
    message.value = '没有已经逐项审核通过的学生，不能导出辅导员审核包。'
    return
  }
  if (candidates.length !== students.value.length) {
    message.value = `仍有 ${students.value.length - candidates.length} 名学生未完成审核，正式辅导员审核包未生成。`
    return
  }
  busy.value = true
  message.value = '正在从已校验的本地版本生成辅导员审核包…'
  try {
    const className = workspace.value.expected_class_name || candidates[0].revision.result.student?.class_name || directory.value.name
    const grade = candidates[0].revision.result.student?.grade || ''
    const term = workspace.value.expected_term || candidates[0].revision.result.student?.term || ''
    const advisor = candidates[0].revision.result.student?.advisor || ''
    const rootName = `${className.replace(/综合测评材料$/, '')}班综合测评材料`.replace(/班班/g, '班')
    const table2Name = `${className}+${grade}表2：北京理工大学睿信书院个人及班级综测成绩汇总版.xlsx`
    const table2 = await mergedTable2ForStudents(candidates)
    const packageId = crypto.randomUUID()
    const entries: Array<{ name: string; input: Blob }> = [{ name: `${rootName}/${table2Name}`, input: table2 }]
    const manifestStudents: Array<Record<string, unknown>> = []
    for (const student of candidates) {
      const profile = student.revision.result.student
      const files: Array<{ path: string; size: number; sha256: string }> = []
      for (const file of student.revision.file_manifest) {
        if (!file.path.includes('表1：') && !file.path.startsWith('证明材料/')) continue
        const object = await readAuditObject(directory.value, file.sha256)
        const relative = `${className}-表1汇总/${student.state.canonical_name}/${file.path}`
        entries.push({ name: `${rootName}/${relative}`, input: object })
        files.push({ path: relative, size: file.size, sha256: file.sha256 })
      }
      manifestStudents.push({
        student_id: profile?.student_id || student.state.student_key,
        name: profile?.name || student.state.canonical_name,
        student_revision_id: student.revision.revision_id,
        leader_status: student.state.status,
        files,
      })
    }
    const manifest = {
      schema_version: 1,
      package_id: packageId,
      class_submission_id: `${term}::${className}`,
      revision_no: 1,
      parent_package_id: null,
      status: 'final',
      term, grade, class_name: className, advisor,
      template_version: workspace.value.expected_template_version,
      generated_at: new Date().toISOString(),
      generator_version: 'web-audit-local-v1',
      table2: { path: table2Name, size: table2.size, sha256: await sha256Blob(table2), sort_by: summarySort.value },
      students: manifestStudents,
    }
    entries.push({
      name: `${rootName}/班级提交.zc.json`,
      input: new Blob([JSON.stringify(manifest, null, 2)], { type: 'application/json;charset=utf-8' }),
    })
    const archive = downloadZip(entries)
    downloadBlob(new Blob([await archive.arrayBuffer()], { type: 'application/zip' }), `${rootName}.zip`)
    message.value = `已导出 ${candidates.length} 名学生的标准辅导员审核包。`
  } catch (problem) {
    message.value = problem instanceof Error ? problem.message : '辅导员审核包生成失败。'
  } finally {
    busy.value = false
  }
}

function onTemporaryInput(event: Event) {
  temporaryFiles.value = Array.from((event.target as HTMLInputElement).files || []).filter((file) => file.name.toLowerCase().endsWith('.zip'))
}

async function inspectTemporary() {
  if (!temporaryFiles.value.length) return
  busy.value = true
  try {
    temporaryResults.value = (await auditArchives(temporaryFiles.value)).results
    message.value = '临时检查完成：' + temporaryResults.value.length + ' 份。关闭页面后不会保留审核状态。'
  } catch (problem) {
    message.value = problem instanceof Error ? problem.message : '临时检查失败。'
  } finally {
    busy.value = false
  }
}

provide(leaderAuditContextKey, {
  directory, workspace, students, selectedKey, selectedTargetIndex, busy, message, search, statusFilter,
  deleteImportedZip, forceIncludeIncomplete, workspaceIssues, summarySort, previousRevision, statusLabels,
  overviewStatusLabels, overviewStatus,
  filteredStudents, selected, targets, targetGroups, selectedTarget, selectedGroup, selectedDecision, stats, selectedChangeCounts,
  openConflicts, inclusionRows, decisionLabel, identityValue, updateIdentity, matchCandidateValue,
  updateMatchCandidate, previousRecordTitle, refreshWorkspace, selectStudent, resolveProof, decide, decideMany,
  resolveMatch, dismissConflict, applyConflictIdentity, cleanupTransactions, restoreSelected,
  replaceStudent, removeStudent, mergeApprovedTable2, exportCounselorPackage, exportInclusionReport, exportFeedback, exportAuditJson,
})
</script>

<template>
  <div class="leader-audit-frame">
    <header v-if="directory" class="audit-commandbar">
      <div class="audit-commandbar-title"><strong>{{ directory.name }}</strong><span>班长审核</span></div>
      <p role="status" aria-live="polite">{{ message }}</p>
      <div class="audit-workspace-actions"><button type="button" :disabled="busy" @click="refreshWorkspace">{{ busy ? '正在扫描…' : '刷新' }}</button><button class="secondary-action" type="button" @click="chooseWorkspace">更换工作区</button><button class="text-button" type="button" @click="exitWorkspace">退出</button></div>
    </header>
    <section v-if="directory && auditProgress.active" class="audit-operation-progress" role="status" aria-live="polite">
      <div><strong>正在刷新审核工作区</strong><span>{{ auditProgressCount }}<template v-if="auditProgress.total"> · {{ auditProgressPercent }}%</template></span></div>
      <p>{{ auditProgress.detail }}</p>
      <i :class="{ indeterminate: !auditProgress.total }"><b :style="auditProgress.total ? { width: `${auditProgressPercent}%` } : undefined"></b></i>
      <small>请保持此页面打开，处理完成前不会提前删除原 ZIP。</small>
    </section>

    <div v-if="restoring" class="audit-restore-screen" role="status" aria-live="polite"><span></span><strong>正在恢复上次审核工作区</strong><small>先载入本地审核记录，再在后台检查文件变化。</small></div>

    <div v-else-if="!directory" class="audit-entry-page">
      <header class="audit-page-header"><div><p class="eyebrow">班长本地审核</p><h1>选择班级审核工作区</h1><p>审核决定、学生提交版本和汇总记录都会保存在所选本地目录。</p></div></header>
      <section class="audit-workspace-entry">
        <button v-if="remembered" type="button" @click="openWorkspace(remembered)"><strong>继续上次工作区</strong><span>{{ remembered.name }} · 需要时重新授权</span></button>
        <button type="button" @click="chooseWorkspace"><strong>选择班级材料文件夹</strong><span>扫描学生目录和ZIP并保存审核进度</span></button>
        <p v-if="!supportsAuditWorkspace()">当前浏览器不支持持续写入文件夹，可以在下方使用临时ZIP检查。</p>
      </section>
      <details class="audit-temporary">
        <summary>临时检查ZIP</summary>
        <label class="audit-drop"><input type="file" accept=".zip" multiple @change="onTemporaryInput"><strong>选择学生ZIP</strong><span>不创建工作区，关闭页面后不保留状态</span></label>
        <button type="button" :disabled="busy || !temporaryFiles.length" @click="inspectTemporary">开始临时检查</button>
        <article v-for="result in temporaryResults" :key="result.index"><strong>{{ result.student?.name || '第 ' + result.index + ' 份' }}</strong><span>{{ result.status }} · {{ result.items?.length || 0 }} 条记录</span><ul v-if="result.issues.length"><li v-for="issue in result.issues" :key="issue">{{ issue }}</li></ul></article>
      </details>
      <p v-if="message" class="feedback" role="status">{{ message }}</p>
    </div>

    <RouterView v-else-if="workspace" />
  </div>
</template>
