<script setup lang="ts">
import { computed, onMounted, provide, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { auditArchives, loadAssistantBootstrap } from '../api/assistant-api'
import { COUNSELOR_PROFILE_RECORD_ID, applyCounselorAdjudications, counselorProfileHash, counselorRecordStatus, counselorSourceRecordHash, validateCounselorAdjudication } from '../services/counselor-adjudication'
import { exportCounselorAppealFeedback, parseCounselorAppealManifest } from '../services/counselor-appeals'
import { readAuditArchive } from '../services/audit-workspace'
import {
  chooseCounselorWorkspace, commitCounselorAppealStudent, commitCounselorClass, counselorClassIsCurrent, counselorProofFile, counselorProofHash, discoverCounselorClassArchive, discoverCounselorWorkspace,
  ensureCounselorWorkspacePermission, forgetCounselorWorkspace, loadCounselorStudents, loadCounselorWorkspace,
  materializeCounselorClassArchive, readCounselorObject, rememberCounselorWorkspace, rememberedCounselorWorkspace, revokeCounselorAdjudication, saveCounselorAdjudication, saveCounselorPublicationSnapshot, saveCounselorWorkspace,
  supportsCounselorWorkspace,
} from '../services/counselor-workspace'
import type { AssistantSchema, AuditItem } from '../types/assistant'
import type { CounselorAdjudication, CounselorLoadedStudent, CounselorPublicationSort, CounselorWorkspaceState } from '../types/counselor-audit'
import { counselorAuditContextKey, type CounselorDecisionInput } from '../types/counselor-audit-context'

const route = useRoute()
const router = useRouter()
const directory = ref<FileSystemDirectoryHandle | null>(null)
const workspace = ref<CounselorWorkspaceState | null>(null)
const schema = ref<AssistantSchema | null>(null)
const students = ref<CounselorLoadedStudent[]>([])
const busy = ref(false)
const restoring = ref(true)
const message = ref('')
const progress = ref({ active: false, detail: '', current: 0, total: 0 })
const emptyDirectories = ref<string[]>([])
const importFailures = ref<Array<{ name: string; message: string }>>([])
let refreshController: AbortController | null = null
const sidebarOpen = ref(localStorage.getItem('counselor-audit-sidebar') === 'open')
const search = ref('')
const statusFilter = ref('all')
const publicationSortOptions = new Set<CounselorPublicationSort>(['keep', 'name_pinyin', 'student_id', 'class_name', 'major', 'b_total', 'c_total'])
const storedPublicationSort = localStorage.getItem('counselor-publication-sort') as CounselorPublicationSort | null
const publicationSort = ref<CounselorPublicationSort>(storedPublicationSort && publicationSortOptions.has(storedPublicationSort) ? storedPublicationSort : 'student_id')
const selectedClassKey = ref('')
const selectedStudentKey = ref('')
const selectedRecordId = ref('')

const classes = computed(() => Object.values(workspace.value?.classes || {}).sort((left, right) => (
  `${left.term}|${left.grade}|${left.class_name}`.localeCompare(`${right.term}|${right.grade}|${right.class_name}`, 'zh-CN')
)))
const classGroups = computed(() => [...new Set(classes.value.map((item) => `${item.term} · ${item.grade}`))])
const selectedClass = computed(() => workspace.value?.classes[selectedClassKey.value] || null)
const classStudents = computed(() => {
  const keys = new Set(selectedClass.value?.student_keys || [])
  const keyword = search.value.trim().toLowerCase()
  return students.value.filter((student) => {
    if (!keys.has(student.state.student_key)) return false
    if (statusFilter.value !== 'all' && student.state.status !== statusFilter.value) return false
    if (!keyword) return true
    const profile = effectiveResult(student)?.result.student || student.revision.result.student
    return [profile?.name, profile?.student_id, profile?.major].some((value) => String(value || '').toLowerCase().includes(keyword))
  })
})
const selectedStudent = computed(() => students.value.find((student) => student.state.student_key === selectedStudentKey.value) || null)
const selectedRecord = computed(() => selectedStudent.value?.revision.result.items?.find((item) => item.record_id === selectedRecordId.value) || null)
const selectedIsProfile = computed(() => selectedRecordId.value === COUNSELOR_PROFILE_RECORD_ID)

function toggleSidebar() {
  sidebarOpen.value = !sidebarOpen.value
  localStorage.setItem('counselor-audit-sidebar', sidebarOpen.value ? 'open' : 'closed')
}

function selectClass(classKey: string) {
  selectedClassKey.value = classKey
  const first = workspace.value?.classes[classKey]?.student_keys[0]
  if (first) selectedStudentKey.value = first
}

function selectStudent(studentKey: string) {
  selectedStudentKey.value = studentKey
  const student = students.value.find((item) => item.state.student_key === studentKey)
  selectedClassKey.value = student?.state.class_key || selectedClassKey.value
  selectedRecordId.value = student ? COUNSELOR_PROFILE_RECORD_ID : ''
}

function selectRecord(recordId: string) {
  selectedRecordId.value = recordId
}

function effectiveResult(student: CounselorLoadedStudent) {
  if (!schema.value) return null
  return applyCounselorAdjudications(student.revision.result, schema.value, student.adjudications)
}

function recordStatus(student: CounselorLoadedStudent, recordId: string): string {
  return counselorRecordStatus(recordId, student.adjudications)
}

onMounted(async () => {
  try {
    schema.value = (await loadAssistantBootstrap()).schema
    if (!supportsCounselorWorkspace()) return
    const remembered = await rememberedCounselorWorkspace()
    if (remembered) await openWorkspace(remembered, false)
  } catch (problem) {
    message.value = problem instanceof Error ? problem.message : '辅导员审核资源加载失败。'
  } finally {
    restoring.value = false
  }
})

watch(() => [String(route.params.classKey || ''), String(route.params.studentKey || ''), String(route.params.recordId || '')] as const, ([classKey, studentKey, recordId]) => {
  if (classKey && workspace.value?.classes[classKey]) selectClass(classKey)
  if (studentKey && workspace.value?.students[studentKey]) selectStudent(studentKey)
  if (recordId) selectRecord(recordId)
})
watch(publicationSort, (value) => localStorage.setItem('counselor-publication-sort', value))

async function openWorkspace(handle: FileSystemDirectoryHandle, requestPermission = true) {
  if (!await ensureCounselorWorkspacePermission(handle, requestPermission)) {
    message.value = '需要重新授权上次辅导员审核工作区。'
    return
  }
  directory.value = handle
  await rememberCounselorWorkspace(handle)
  workspace.value = await loadCounselorWorkspace(handle)
  students.value = await loadCounselorStudents(handle, workspace.value)
  const routeClass = String(route.params.classKey || '')
  const routeStudent = String(route.params.studentKey || '')
  selectedClassKey.value = workspace.value.classes[routeClass] ? routeClass : classes.value[0]?.class_key || ''
  selectedStudentKey.value = workspace.value.students[routeStudent] ? routeStudent : workspace.value.classes[selectedClassKey.value]?.student_keys[0] || ''
  selectedRecordId.value = String(route.params.recordId || '') || (selectedStudent.value ? COUNSELOR_PROFILE_RECORD_ID : '')
  message.value = students.value.length ? `已恢复 ${classes.value.length} 个班、${students.value.length} 名学生，正在后台检查新提交…` : '工作区已打开，正在扫描班级材料…'
  void refreshWorkspace()
}

async function chooseWorkspace() {
  try { await openWorkspace(await chooseCounselorWorkspace(), false) } catch (problem) {
    if ((problem as DOMException)?.name !== 'AbortError') message.value = problem instanceof Error ? problem.message : '无法打开辅导员审核工作区。'
  }
}

async function exitWorkspace() {
  await forgetCounselorWorkspace()
  directory.value = null
  workspace.value = null
  students.value = []
  selectedClassKey.value = ''
  selectedStudentKey.value = ''
  selectedRecordId.value = ''
  await router.push({ name: 'counselor-audit-overview' })
}

async function refreshWorkspace() {
  if (!directory.value || !workspace.value) return
  busy.value = true
  refreshController?.abort()
  refreshController = new AbortController()
  progress.value = { active: true, detail: '正在扫描班级文件夹和 ZIP…', current: 0, total: 0 }
  try {
    const discovery = await discoverCounselorWorkspace(directory.value)
    emptyDirectories.value = discovery.empty
    importFailures.value = []
    if (!workspace.value.counselor_name) {
      const advisors = [...new Set(discovery.classes.map((item) => item.advisor).filter(Boolean))]
      if (advisors.length === 1) {
        const confirmed = window.prompt('请确认当前辅导员姓名。后续导入不同辅导员的班级包会提示冲突。', advisors[0])?.trim()
        if (confirmed) {
          workspace.value.counselor_name = confirmed
          await saveCounselorWorkspace(directory.value, workspace.value)
        }
      }
    }
    progress.value.total = discovery.classes.length
    for (let classIndex = 0; classIndex < discovery.classes.length; classIndex += 1) {
      const found = discovery.classes[classIndex]
      try {
        if (refreshController.signal.aborted) throw new DOMException('操作已取消。', 'AbortError')
        if (workspace.value.counselor_name && found.advisor && workspace.value.counselor_name !== found.advisor) throw new Error(`包内辅导员为 ${found.advisor}，与当前工作区 ${workspace.value.counselor_name} 不一致。`)
        if (await counselorClassIsCurrent(directory.value, workspace.value, found)) {
          if (found.source_archive) {
            progress.value = { active: true, detail: `正在自动解压 ${found.directory_name}…`, current: classIndex, total: discovery.classes.length }
            await materializeCounselorClassArchive(directory.value, found.source_archive, found.directory_name)
          }
          progress.value = { active: true, detail: `${found.directory_name} 未变化，沿用本地审核快照。`, current: classIndex + 1, total: discovery.classes.length }
          continue
        }
        progress.value = { active: true, detail: `正在解析 ${found.directory_name} 的 ${found.students.length} 名学生…`, current: classIndex, total: discovery.classes.length }
        const response = await auditArchives(found.students.map((student) => student.archive), refreshController.signal, 'counselor', found.table2)
        const results = response.results.map((result) => ({
          ...result,
          ...(result.student ? { student: { ...result.student, advisor: result.student.advisor || found.advisor } } : {}),
        }))
        await commitCounselorClass(directory.value, workspace.value, found, results)
        if (found.source_archive) {
          progress.value = { active: true, detail: `正在自动解压 ${found.directory_name}…`, current: classIndex + 0.8, total: discovery.classes.length }
          await materializeCounselorClassArchive(directory.value, found.source_archive, found.directory_name)
        }
        progress.value = { active: true, detail: `${found.directory_name} 已保存。`, current: classIndex + 1, total: discovery.classes.length }
      } catch (problem) {
        if ((problem as DOMException)?.name === 'AbortError') throw problem
        importFailures.value.push({ name: found.directory_name, message: problem instanceof Error ? problem.message : '班级导入失败。' })
      }
    }
    students.value = await loadCounselorStudents(directory.value, workspace.value)
    if (!selectedClassKey.value || !workspace.value.classes[selectedClassKey.value]) selectedClassKey.value = classes.value[0]?.class_key || ''
    if (!selectedStudentKey.value || !workspace.value.students[selectedStudentKey.value]) selectedStudentKey.value = selectedClass.value?.student_keys[0] || ''
    message.value = discovery.classes.length
      ? `扫描完成：${classes.value.length} 个班，${students.value.length} 名学生` + (discovery.empty.length ? `；${discovery.empty.length} 个空目录待补材料` : '') + (importFailures.value.length ? `；${importFailures.value.length} 个班导入失败` : '') + '。'
      : '未发现班级材料。请把班长导出的“××班综合测评材料.zip”放在当前工作区根目录，然后点击刷新。'
  } catch (problem) {
    message.value = (problem as DOMException)?.name === 'AbortError' ? '已取消本次工作区扫描；已经提交的班级快照不受影响。' : problem instanceof Error ? problem.message : '辅导员审核工作区扫描失败。'
  } finally {
    busy.value = false
    progress.value.active = false
    refreshController = null
  }
}

function cancelRefresh() {
  refreshController?.abort()
}

async function replaceClassArchive(classKey: string, archive: File) {
  if (!directory.value || !workspace.value) return
  const target = workspace.value.classes[classKey]
  if (!target) throw new Error('要替换的班级不存在。')
  busy.value = true
  progress.value = { active: true, detail: `正在检查 ${target.class_name} 的替换包…`, current: 0, total: 1 }
  try {
    const discovered = await discoverCounselorClassArchive(archive)
    if (discovered.class_name && discovered.class_name !== target.class_name) throw new Error(`替换包属于 ${discovered.class_name}，与当前 ${target.class_name} 不一致。`)
    if (discovered.term && target.term && discovered.term !== target.term) throw new Error(`替换包统计学期为 ${discovered.term}，与当前 ${target.term} 不一致。`)
    discovered.directory_name = target.directory_name
    const response = await auditArchives(discovered.students.map((student) => student.archive), undefined, 'counselor', discovered.table2)
    const results = response.results.map((result) => ({
      ...result,
      ...(result.student ? { student: { ...result.student, advisor: result.student.advisor || discovered.advisor } } : {}),
    }))
    await commitCounselorClass(directory.value, workspace.value, discovered, results)
    progress.value = { active: true, detail: `正在自动解压 ${target.class_name} 的替换包…`, current: 0.8, total: 1 }
    await materializeCounselorClassArchive(directory.value, archive, target.directory_name)
    students.value = await loadCounselorStudents(directory.value, workspace.value)
    message.value = `${target.class_name} 已自动解压并建立新提交版本；未变化记录保留裁决，变化记录已进入复审。`
  } finally {
    busy.value = false
    progress.value.active = false
  }
}

async function exportAppealFeedback(student: CounselorLoadedStudent) {
  if (!schema.value) return
  await exportCounselorAppealFeedback(student, schema.value, resolveProof)
  message.value = `已导出 ${student.revision.result.student?.name || '该学生'} 的申诉修改项目。学生解压后可直接用填写助手打开文件夹。`
}

async function importAppealArchive(archive: File) {
  if (!directory.value || !workspace.value) return
  busy.value = true
  progress.value = { active: true, detail: `正在解析申诉包 ${archive.name}…`, current: 0, total: 1 }
  try {
    const manifest = parseCounselorAppealManifest(await readAuditArchive(archive))
    const response = await auditArchives([archive])
    const result = response.results[0]
    if (!result || result.status === 'invalid') throw new Error(result?.issues?.[0] || '申诉包中的表1无法识别。')
    const loaded = await commitCounselorAppealStudent(directory.value, workspace.value, archive, result, manifest)
    students.value = students.value.map((student) => student.state.student_key === loaded.state.student_key ? loaded : student)
    selectStudent(loaded.state.student_key)
    message.value = `${loaded.revision.result.student?.name || '学生'}的申诉新版本已导入，变化记录已进入辅导员复审。`
    const record = loaded.revision.result.items?.find((item) => counselorRecordStatus(item.record_id, loaded.adjudications) === 'pending')
    if (record) await router.push({ name: 'counselor-audit-review', params: { studentKey: loaded.state.student_key, recordId: record.record_id } })
  } finally {
    busy.value = false
    progress.value.active = false
  }
}

async function chooseAppealArchive(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try { await importAppealArchive(file) }
  catch (problem) { message.value = problem instanceof Error ? problem.message : '学生申诉包导入失败。' }
}

async function resolveProof(student: CounselorLoadedStudent, path: string): Promise<File> {
  if (!directory.value) throw new Error('辅导员审核工作区未打开。')
  const hash = counselorProofHash(student, path)
  if (!hash) throw new Error('证明材料历史索引缺失。')
  const source = await readCounselorObject(directory.value, hash)
  return counselorProofFile(source, path)
}

async function adjudicateProfile(student: CounselorLoadedStudent, input: CounselorDecisionInput): Promise<void> {
  if (!directory.value || !workspace.value) return
  if (!['accept', 'amend'].includes(input.action)) throw new Error('基本信息仅支持通过原信息或由辅导员直接修正。')
  const now = new Date().toISOString()
  const decision: CounselorAdjudication = {
    schema_version: 1, adjudication_id: crypto.randomUUID(), command_id: crypto.randomUUID(),
    student_key: student.state.student_key, source_revision_id: student.revision.revision_id,
    source_record_id: COUNSELOR_PROFILE_RECORD_ID, source_record_hash: await counselorProfileHash(student.revision.result), action: input.action,
    field_patches: input.action === 'amend' ? input.field_patches || [] : [], reason: input.reason.trim(),
    status: 'final',
    created_at: now, updated_at: now, actor_id: 'local-counselor', actor_role: 'counselor', visibility: 'student',
  }
  const issues = validateCounselorAdjudication(decision)
  if (issues.length) throw new Error(issues[0])
  const next = (student.revision.result.items || []).find((item) => counselorRecordStatus(item.record_id, student.adjudications) === 'pending')
  const previousRecordId = selectedRecordId.value
  if (next) {
    selectedRecordId.value = next.record_id
    await router.replace({ name: 'counselor-audit-review', params: { studentKey: student.state.student_key, recordId: next.record_id } })
  } else {
    await router.push({ name: 'counselor-audit-student', params: { studentKey: student.state.student_key } })
  }
  try {
    await saveCounselorAdjudication(directory.value, workspace.value, student, decision, workspace.value.revision)
    message.value = next ? '基本信息已处理，继续审核第一条综测记录。' : `${student.revision.result.student?.name || '该学生'}的基本信息已处理完成。`
  } catch (problem) {
    selectedRecordId.value = previousRecordId
    await router.replace({ name: 'counselor-audit-review', params: { studentKey: student.state.student_key, recordId: previousRecordId } })
    throw problem
  }
}

async function adjudicateGroup(student: CounselorLoadedStudent, items: AuditItem[], input: CounselorDecisionInput): Promise<void> {
  if (!directory.value || !workspace.value) return
  if (!items.length) return
  if (items.length > 1 && input.action === 'amend') throw new Error('联合记录修改时需分别确认字段；通过、排除或退回可一并处理。')
  const now = new Date().toISOString()
  const decisions: CounselorAdjudication[] = await Promise.all(items.map(async (item) => ({
    schema_version: 1, adjudication_id: crypto.randomUUID(), command_id: crypto.randomUUID(),
    student_key: student.state.student_key, source_revision_id: student.revision.revision_id,
    source_record_id: item.record_id, source_record_hash: await counselorSourceRecordHash(item, student.revision.result), action: input.action,
    field_patches: input.field_patches || [], ...(input.target_category_key ? { target_category_key: input.target_category_key } : {}),
    reason: input.reason.trim(), ...(input.appeal_policy ? { appeal_policy: input.appeal_policy } : {}),
    status: input.action !== 'accept' && input.appeal_policy === 'allowed' ? 'awaiting_appeal' : 'final',
    created_at: now, updated_at: now, actor_id: 'local-counselor', actor_role: 'counselor', visibility: 'student',
  })))
  for (const decision of decisions) {
    const issues = validateCounselorAdjudication(decision)
    if (issues.length) throw new Error(issues[0])
  }
  const records = student.revision.result.items || []
  const handledIds = new Set(items.map((item) => item.record_id))
  const index = Math.max(...items.map((item) => records.findIndex((record) => record.record_id === item.record_id)))
  const next = records.slice(index + 1).find((record) => !handledIds.has(record.record_id) && counselorRecordStatus(record.record_id, student.adjudications) === 'pending')
    || records.find((record) => !handledIds.has(record.record_id) && counselorRecordStatus(record.record_id, student.adjudications) === 'pending')
  const nextRecordId = next?.record_id
    || (counselorRecordStatus(COUNSELOR_PROFILE_RECORD_ID, student.adjudications) === 'pending' ? COUNSELOR_PROFILE_RECORD_ID : '')
  const previousRecordId = selectedRecordId.value
  if (nextRecordId) {
    selectedRecordId.value = nextRecordId
    await router.replace({ name: 'counselor-audit-review', params: { studentKey: student.state.student_key, recordId: nextRecordId } })
  } else {
    await router.push({ name: 'counselor-audit-student', params: { studentKey: student.state.student_key } })
  }
  try {
    for (const decision of decisions) await saveCounselorAdjudication(directory.value, workspace.value, student, decision, workspace.value.revision)
    if (!nextRecordId) message.value = `${student.revision.result.student?.name || '该学生'}的记录已处理完成。`
    else if (items.length > 1) message.value = `已联合处理 ${items.length} 条 B1/B2 关联记录。`
  } catch (problem) {
    selectedRecordId.value = previousRecordId
    await router.replace({ name: 'counselor-audit-review', params: { studentKey: student.state.student_key, recordId: previousRecordId } })
    throw problem
  }
}

async function adjudicate(student: CounselorLoadedStudent, item: AuditItem, input: CounselorDecisionInput): Promise<void> {
  return adjudicateGroup(student, [item], input)
}

async function revokeAdjudication(student: CounselorLoadedStudent, recordId: string) {
  if (!directory.value || !workspace.value) return
  await revokeCounselorAdjudication(directory.value, workspace.value, student, recordId, workspace.value.revision)
  message.value = '已撤销本条当前裁决，记录重新进入待审核。'
}

async function exportPublication(classKeys?: string[]) {
  if (!workspace.value || !schema.value) return
  const keys = new Set(classKeys?.length ? classKeys : classes.value.map((item) => item.class_key))
  const selected = students.value.filter((student) => keys.has(student.state.class_key))
  if (!selected.length) return
  const pendingReviewCount = selected.reduce((total, student) => total + [
    counselorRecordStatus(COUNSELOR_PROFILE_RECORD_ID, student.adjudications),
    ...(student.revision.result.items || []).map((item) => counselorRecordStatus(item.record_id, student.adjudications)),
  ].filter((status) => status === 'pending').length, 0)
  if (pendingReviewCount && !window.confirm(
    `所选范围仍有 ${pendingReviewCount} 项待审核。\n\n未审核项目将按学生提交的原记录和原分数导出；是否继续生成公示表2？`,
  )) {
    message.value = '已取消导出，现有审核进度不受影响。'
    return
  }
  const awaitingAppealCount = selected.filter((student) => student.state.status === 'awaiting_appeal').length
  busy.value = true
  try {
    const response = await fetch('/api/v1/counselor/publication', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ schema_version: 1, sort_by: publicationSort.value, students: selected.map((student) => ({ result: student.revision.result, adjudications: student.adjudications })) }),
    })
    if (!response.ok) throw new Error((await response.json().catch(() => null))?.message || '公示表2生成失败。')
    const blob = await response.blob()
    if (directory.value) await saveCounselorPublicationSnapshot(directory.value, workspace.value, blob, [...keys], selected, schema.value.rule_version, publicationSort.value)
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = keys.size === 1 ? `${workspace.value.classes[[...keys][0]].class_name}综测公示表2.xlsx` : '辅导员全部班级综测公示表2.xlsx'
    link.click()
    URL.revokeObjectURL(link.href)
    message.value = awaitingAppealCount
      ? `已生成 ${selected.length} 名学生的公示表2；${awaitingAppealCount} 名待申诉学生按放弃申诉处理。`
      : `已生成 ${selected.length} 名学生的公示表2。`
  } catch (problem) {
    message.value = problem instanceof Error ? problem.message : '公示表2生成失败。'
  } finally { busy.value = false }
}

provide(counselorAuditContextKey, {
    directory, workspace, schema, students, busy, message, progress, emptyDirectories, importFailures, sidebarOpen, search, statusFilter, publicationSort,
  selectedClassKey, selectedStudentKey, selectedRecordId, classes, selectedClass, classStudents, selectedStudent, selectedRecord, selectedIsProfile,
  effectiveResult, recordStatus, openWorkspace, chooseWorkspace, exitWorkspace, refreshWorkspace, cancelRefresh, selectClass, selectStudent,
  selectRecord, resolveProof, adjudicate, adjudicateGroup, adjudicateProfile, revokeAdjudication, exportPublication,
  replaceClassArchive,
  exportAppealFeedback, importAppealArchive,
})
</script>

<template>
  <div class="counselor-audit-frame">
    <header v-if="directory" class="counselor-commandbar">
      <button class="counselor-menu-button" type="button" :aria-expanded="sidebarOpen" aria-label="展开班级功能栏" @click="toggleSidebar">☰</button>
      <div><strong>{{ directory.name }}</strong><span>辅导员本地审核</span></div>
      <p role="status" aria-live="polite">{{ message }}</p>
      <nav><label class="secondary-action counselor-import-appeal">导入学生申诉包<input type="file" accept=".zip,application/zip" :disabled="busy" @change="chooseAppealArchive"></label><button type="button" :disabled="busy" @click="refreshWorkspace">{{ busy ? '正在扫描…' : '刷新' }}</button><button class="secondary-action" type="button" @click="chooseWorkspace">更换工作区</button><button class="text-button" type="button" @click="exitWorkspace">退出</button></nav>
    </header>
    <section v-if="progress.active" class="counselor-progress" role="status"><div><strong>{{ progress.detail }}</strong><span>{{ progress.current }} / {{ progress.total }}</span></div><i><b :style="{ width: `${progress.total ? progress.current / progress.total * 100 : 12}%` }"></b></i><button class="text-button" type="button" @click="cancelRefresh">取消</button></section>

    <div v-if="restoring" class="audit-restore-screen"><span></span><strong>正在恢复辅导员审核工作区</strong></div>
    <main v-else-if="!directory" class="counselor-entry workspace-page">
      <p class="eyebrow">辅导员本地审核</p><h1>选择多班级审核工作区</h1><p>选择包含班级文件夹或班级 ZIP 的根目录，审核状态只保存在该目录。</p>
      <button type="button" @click="chooseWorkspace">选择辅导员审核文件夹</button>
      <p v-if="!supportsCounselorWorkspace()" class="inline-warning">当前浏览器不支持持续写入文件夹，请使用桌面版 Edge 或 Chrome。</p>
      <p v-if="message" class="feedback">{{ message }}</p>
    </main>
    <div v-else class="counselor-shell" :class="{ 'sidebar-open': sidebarOpen }">
      <aside class="counselor-scope-sidebar">
        <header><strong>审核范围</strong><button type="button" aria-label="收起功能栏" @click="toggleSidebar">×</button></header>
        <RouterLink :to="{ name: 'counselor-audit-overview' }">全部班级 <span>{{ classes.length }}</span></RouterLink>
        <section v-for="group in classGroups" :key="group">
          <strong>{{ group }}</strong>
          <RouterLink v-for="item in classes.filter((candidate) => `${candidate.term} · ${candidate.grade}` === group)" :key="item.class_key" :to="{ name: 'counselor-audit-class', params: { classKey: item.class_key } }" @click="selectClass(item.class_key)"><span>{{ item.class_name }}</span><small>{{ item.status === 'publishable' ? '可公示' : item.status === 'awaiting_appeal' ? '待申诉' : item.status === 'invalid' ? '异常' : '审核中' }}</small></RouterLink>
        </section>
      </aside>
      <RouterView />
    </div>
  </div>
</template>
