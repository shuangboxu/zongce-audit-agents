<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import CategoryEditor from '../components/CategoryEditor.vue'
import GenerationPanel from '../components/GenerationPanel.vue'
import { inspectTemplateSet, loadAssistantBootstrap } from '../api/assistant-api'
import type { AssistantManifest, AssistantSchema, CatalogEvent, CategoryKey, FillProject, ProjectTemplateSelection, TemplateSetInspection, WorkspaceMode } from '../types/assistant'
import {
  chooseProjectDirectory,
  createProject,
  downloadJson,
  ensureWritePermission,
  forgetRememberedDirectory,
  loadProject,
  migrateProjectTemplateSelection,
  parseStudentDirectoryName,
  rememberedDirectory,
  rememberDirectory,
  saveProject,
  schemaForProject,
  supportsFolderWorkspace,
  workspaceLabel,
} from '../services/local-project'
import { categoryScore, refreshValidationStatus, validateProject } from '../services/project-scoring'
import {
  acceptModifiedProof,
  adoptUntrackedProof,
  inspectProofWorkspace,
  recoverProofRename,
  removeMissingProofReference,
  removeUntrackedProof,
  restoreMissingProofFile,
  type ProofWorkspaceIssue,
} from '../services/proof-manager'
import { saveCustomTemplateSet } from '../services/template-manager'

type StepKey = 'profile' | CategoryKey | 'generate'
type TemplateProfileKey = 'term' | 'grade' | 'class_name' | 'major' | 'advisor'

const templateProfileFields: Array<{ key: TemplateProfileKey; label: string; required: boolean }> = [
  { key: 'term', label: '统计学期', required: true },
  { key: 'grade', label: '年级', required: true },
  { key: 'class_name', label: '行政班级', required: true },
  { key: 'major', label: '专业', required: true },
  { key: 'advisor', label: '辅导员', required: false },
]

const loading = ref(true)
const error = ref('')
const notice = ref('')
const schema = ref<AssistantSchema | null>(null)
const manifest = ref<AssistantManifest | null>(null)
const events = ref<CatalogEvent[]>([])
const catalogVersion = ref('')
const project = ref<FillProject | null>(null)
const directory = ref<FileSystemDirectoryHandle | null>(null)
const remembered = ref<FileSystemDirectoryHandle | null>(null)
const mode = ref<WorkspaceMode>('folder')
const active = ref<StepKey>('profile')
const saveState = ref('尚未保存')
const saving = ref(false)
const recovered = ref(false)
const materialIssues = ref<ProofWorkspaceIssue[]>([])
const showMaterialRecovery = ref(false)
const repairingMaterial = ref('')
const newProjectSetup = ref(false)
const customTemplateMode = ref(false)
const customTable1 = ref<File | null>(null)
const customTable2 = ref<File | null>(null)
const customInspection = ref<TemplateSetInspection | null>(null)
const templateChecking = ref(false)
const templateStatus = ref('')
const templateChangeOpen = ref(false)
const templateChangeSaving = ref(false)
const templateResolutions = ref<Record<TemplateProfileKey, string>>({
  term: '', grade: '', class_name: '', major: '', advisor: '',
})
const focusRequest = ref<{ path: string; token: number } | null>(null)
let saveTimer: number | null = null
let suppressSave = false

const effectiveSchema = computed(() => schema.value ? schemaForProject(schema.value, project.value) : null)
const steps = computed<Array<{ key: StepKey; label: string }>>(() => [
  { key: 'profile', label: '基本信息' },
  ...(effectiveSchema.value?.categories.map((item) => ({ key: item.key as StepKey, label: item.short_label })) || []),
  { key: 'generate', label: '检查与生成' },
])
const currentCategory = computed(() => effectiveSchema.value?.categories.find((item) => item.key === active.value) || null)
const folderSupported = supportsFolderWorkspace()
const totalProblems = computed(() => project.value && effectiveSchema.value ? validateProject(effectiveSchema.value, project.value).length : 0)
const recommendedFolder = computed(() => project.value?.student.name && project.value?.student.student_id
  ? `${project.value.student.name}+${project.value.student.student_id}` : '')
const folderIdentity = computed(() => directory.value ? parseStudentDirectoryName(directory.value.name) : null)
const profileRules = computed(() => effectiveSchema.value?.profile_rules?.items || [])
const profileOptions = (key: 'term' | 'grade' | 'class_name' | 'major' | 'advisor') => effectiveSchema.value?.profile_fields?.[key]?.options || []
const defaultTerms = computed(() => schema.value?.profile_fields?.term?.options || [])
const defaultGrades = computed(() => schema.value?.profile_fields?.grade?.options || [])
const advisorNames = computed(() => {
  const rule = profileRules.value.find((item) => item.class_name === project.value?.student.class_name)
  return rule?.advisor ? [rule.advisor] : profileOptions('advisor')
})
const templateDifferences = computed(() => {
  if (!project.value || !customInspection.value) return []
  return templateProfileFields.map((field) => {
    const before = profileOptions(field.key)
    const after = inspectionProfileOptions(customInspection.value!, field.key)
    const current = String(project.value!.student[field.key] || '')
    const resolution = templateResolutions.value[field.key]
    return {
      ...field, before, after, current, resolution,
      optionsChanged: [...before].sort().join('\u0000') !== [...after].sort().join('\u0000'),
      currentValid: (!current && !field.required) || after.includes(current),
    }
  }).filter((item) => item.optionsChanged || !item.currentValid)
})
const templateChangeReady = computed(() => Boolean(customInspection.value) && templateProfileFields.every((field) => {
  const options = inspectionProfileOptions(customInspection.value!, field.key)
  const value = templateResolutions.value[field.key]
  return field.required ? Boolean(value) && options.includes(value) : !value || options.includes(value)
}))

onMounted(async () => {
  try {
    const bootstrap = await loadAssistantBootstrap()
    schema.value = bootstrap.schema
    manifest.value = bootstrap.manifest
    events.value = bootstrap.events
    catalogVersion.value = bootstrap.catalogVersion
    if (folderSupported) {
      remembered.value = await rememberedDirectory()
      if (remembered.value && await ensureWritePermission(remembered.value, false)) {
        await openDirectory(remembered.value, false)
      }
    }
  } catch (problem) {
    error.value = problem instanceof Error ? problem.message : '填写助手初始化失败。'
  } finally {
    loading.value = false
  }
})

watch(project, () => {
  if (!project.value || suppressSave) return
  scheduleSave()
}, { deep: true })

onBeforeUnmount(() => {
  if (saveTimer !== null) window.clearTimeout(saveTimer)
})

function scheduleSave() {
  if (saveTimer !== null) window.clearTimeout(saveTimer)
  saveState.value = mode.value === 'folder' ? '正在等待保存…' : '有更改，请导出项目JSON'
  if (mode.value === 'folder') saveTimer = window.setTimeout(saveNow, 650)
}

async function saveNow() {
  if (!project.value || !directory.value || !schema.value || saving.value) return
  const currentProject = project.value
  const currentDirectory = directory.value
  saving.value = true
  saveState.value = '正在保存到本地…'
  try {
    refreshValidationStatus(effectiveSchema.value || schema.value, currentProject)
    const saved = await saveProject(currentDirectory, currentProject, schema.value.project_filename)
    if (project.value !== currentProject) return
    suppressSave = true
    currentProject.updated_at = saved.updated_at
    currentProject.checksum = saved.checksum
    saveState.value = `已保存到本地 · ${new Date(saved.updated_at).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`
    await nextTick()
  } catch (problem) {
    saveState.value = '保存失败'
    error.value = problem instanceof Error ? problem.message : '本地保存失败。'
  } finally {
    suppressSave = false
    saving.value = false
  }
}

function beginNewProject() {
  error.value = ''
  newProjectSetup.value = true
  customTemplateMode.value = false
  resetTemplatePicker()
}

function resetTemplatePicker() {
  customTable1.value = null
  customTable2.value = null
  customInspection.value = null
  templateStatus.value = ''
}

function cancelNewProject() {
  newProjectSetup.value = false
  customTemplateMode.value = false
  resetTemplatePicker()
}

async function beginTemplateChange() {
  if (!directory.value) return handleError('更换模板需要从本地项目文件夹进行。')
  resetTemplatePicker()
  templateChangeOpen.value = true
  await nextTick()
  document.querySelector<HTMLElement>('.template-change')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function cancelTemplateChange() {
  if (templateChangeSaving.value) return
  templateChangeOpen.value = false
  resetTemplatePicker()
}

function customTemplatePicked(kind: 'table1' | 'table2', event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0] || null
  if (kind === 'table1') customTable1.value = file
  else customTable2.value = file
  customInspection.value = null
  templateStatus.value = ''
}

async function inspectCustomTemplateSet() {
  if (!customTable1.value || !customTable2.value || templateChecking.value) return
  templateChecking.value = true
  templateStatus.value = '正在临时上传并检查模板…'
  try {
    customInspection.value = await inspectTemplateSet(customTable1.value, customTable2.value)
    if (templateChangeOpen.value) {
      initializeTemplateResolutions(customInspection.value)
      templateStatus.value = '模板结构兼容，只需确认与当前模板不同的内容。'
    } else {
      templateStatus.value = '模板结构兼容，请确认下方适用范围。'
    }
  } catch (problem) {
    customInspection.value = null
    templateStatus.value = problem instanceof Error ? problem.message : '模板检查失败。'
  } finally {
    templateChecking.value = false
  }
}

function customTemplateSelection(inspection: TemplateSetInspection): ProjectTemplateSelection {
  return {
    source: 'custom',
    confirmed_at: new Date().toISOString(),
    terms: [...inspection.profile.terms],
    grades: [...inspection.profile.grades],
    class_names: [...inspection.profile.class_names],
    majors: [...inspection.profile.majors],
    advisors: [...inspection.profile.advisors],
    profile_rules: JSON.parse(JSON.stringify(inspection.profile.profile_rules)) as ProjectTemplateSelection['profile_rules'],
  }
}

function inspectionProfileOptions(inspection: TemplateSetInspection, key: TemplateProfileKey): string[] {
  if (key === 'term') return inspection.profile.terms
  if (key === 'grade') return inspection.profile.grades
  if (key === 'class_name') return inspection.profile.class_names
  if (key === 'major') return inspection.profile.majors
  return inspection.profile.advisors
}

function initializeTemplateResolutions(inspection: TemplateSetInspection) {
  if (!project.value) return
  const next = { term: '', grade: '', class_name: '', major: '', advisor: '' }
  for (const field of templateProfileFields) {
    const options = inspectionProfileOptions(inspection, field.key)
    const current = String(project.value.student[field.key] || '')
    next[field.key] = options.includes(current) ? current : options.length === 1 ? options[0] : ''
  }
  const rule = inspection.profile.profile_rules.find((item) => item.class_name === next.class_name)
  if (!next.major && rule?.major && inspection.profile.majors.includes(rule.major)) next.major = rule.major
  if (!next.advisor && rule?.advisor && inspection.profile.advisors.includes(rule.advisor)) next.advisor = rule.advisor
  templateResolutions.value = next
}

function templateResolutionChanged(key: TemplateProfileKey) {
  if (key !== 'class_name' || !customInspection.value) return
  const rule = customInspection.value.profile.profile_rules.find(
    (item) => item.class_name === templateResolutions.value.class_name,
  )
  if (rule?.major && customInspection.value.profile.majors.includes(rule.major)) {
    templateResolutions.value.major = rule.major
  }
  if (rule?.advisor && customInspection.value.profile.advisors.includes(rule.advisor)) {
    templateResolutions.value.advisor = rule.advisor
  }
}

async function confirmTemplateChange() {
  if (!project.value || !directory.value || !customInspection.value || !customTable1.value || !customTable2.value
    || !templateChangeReady.value || templateChangeSaving.value) return
  templateChangeSaving.value = true
  try {
    const inspection = customInspection.value
    const saved = await saveCustomTemplateSet(
      directory.value,
      { table1: customTable1.value, table2: customTable2.value },
      inspection,
    )
    const changedValues: string[] = []
    for (const field of templateProfileFields) {
      const next = templateResolutions.value[field.key]
      const current = String(project.value.student[field.key] || '')
      if (current !== next) {
        project.value.student[field.key] = next
        changedValues.push(field.label)
      }
    }
    project.value.template_selection = customTemplateSelection(inspection)
    project.value.custom_templates = saved
    project.value.template_hashes.table1 = inspection.templates.table1.sha256
    project.value.template_hashes.table2 = inspection.templates.table2.sha256
    delete project.value.generation
    templateChangeOpen.value = false
    resetTemplatePicker()
    notice.value = changedValues.length
      ? `模板已更换，仅更新了不再适用的${changedValues.join('、')}。其余填写内容保持不变。`
      : '模板已更换，当前填写内容在新模板中仍然有效，未修改已有信息。'
    await saveNow()
  } catch (problem) {
    handleError(problem instanceof Error ? problem.message : '模板更换失败。')
  } finally {
    templateChangeSaving.value = false
  }
}

async function startNew(useCustomTemplates = false) {
  if (!schema.value || !manifest.value) return
  if (useCustomTemplates && (!customTable1.value || !customTable2.value || !customInspection.value)) return
  error.value = ''
  try {
    const handle = await chooseProjectDirectory()
    const next = createProject(schema.value, manifest.value, catalogVersion.value)
    if (useCustomTemplates && customTable1.value && customTable2.value && customInspection.value) {
      next.template_selection = customTemplateSelection(customInspection.value)
      next.custom_templates = await saveCustomTemplateSet(
        handle,
        { table1: customTable1.value, table2: customTable2.value },
        customInspection.value,
      )
      next.template_hashes.table1 = customInspection.value.templates.table1.sha256
      next.template_hashes.table2 = customInspection.value.templates.table2.sha256
      next.student.term = next.template_selection.terms.length === 1 ? next.template_selection.terms[0] : ''
      next.student.grade = next.template_selection.grades.length === 1 ? next.template_selection.grades[0] : ''
    }
    const identity = parseStudentDirectoryName(handle.name)
    if (identity) Object.assign(next.student, identity)
    await handle.getDirectoryHandle(schema.value.proof_directory, { create: true })
    directory.value = handle
    mode.value = 'folder'
    project.value = next
    remembered.value = handle
    active.value = 'profile'
    cancelNewProject()
    await saveNow()
  } catch (problem) {
    if ((problem as DOMException)?.name !== 'AbortError') error.value = problem instanceof Error ? problem.message : '无法新建本地项目。'
  }
}

async function openDirectory(handle?: FileSystemDirectoryHandle | null, requestPermission = true) {
  if (!schema.value) return
  error.value = ''
  try {
    const selected = handle || await chooseProjectDirectory()
    if (!await ensureWritePermission(selected, requestPermission)) throw new Error('未获得本地文件夹读写权限。')
    const loaded = await loadProject(selected, schema.value.project_filename)
    if (loaded.project.schema_version !== schema.value.schema_version) throw new Error('项目版本与当前填写助手不兼容。')
    const templateMigrated = migrateProjectTemplateSelection(schema.value, loaded.project)
    const identity = parseStudentDirectoryName(selected.name)
    const identityChanged = Boolean(identity && (
      loaded.project.student.name !== identity.name || loaded.project.student.student_id !== identity.student_id
    ))
    if (identity) Object.assign(loaded.project.student, identity)
    await rememberDirectory(selected)
    const proofDirectory = await selected.getDirectoryHandle(schema.value.proof_directory, { create: true })
    const renameRecovery = await recoverProofRename(proofDirectory, loaded.project)
    directory.value = selected
    mode.value = 'folder'
    recovered.value = loaded.recovered
    project.value = loaded.project
    active.value = 'profile'
    materialIssues.value = await inspectProofWorkspace(selected, loaded.project)
    showMaterialRecovery.value = materialIssues.value.length > 0
    const recoveryParts: string[] = []
    if (renameRecovery.recovered) recoveryParts.push(`已恢复 ${renameRecovery.recovered} 份中断的材料重命名`)
    if (renameRecovery.cleaned) recoveryParts.push(`已清理 ${renameRecovery.cleaned} 个过期事务文件`)
    if (materialIssues.value.length) recoveryParts.push(`还有 ${materialIssues.value.length} 个材料变化可处理`)
    notice.value = recoveryParts.length ? `${recoveryParts.join('，')}。` : ''
    saveState.value = loaded.recovered ? '已从本地备份恢复，等待保存主文件' : `已从本地恢复 · ${new Date(loaded.project.updated_at).toLocaleString('zh-CN')}`
    if (loaded.recovered || renameRecovery.changed || identityChanged || templateMigrated) await saveNow()
  } catch (problem) {
    if ((problem as DOMException)?.name !== 'AbortError') error.value = problem instanceof Error ? problem.message : '无法打开本地项目。'
  }
}

function exportProject() {
  if (project.value && schema.value) {
    refreshValidationStatus(schema.value, project.value)
    downloadJson(project.value, schema.value.project_filename)
  }
}

async function closeProject() {
  if (mode.value === 'fallback' && project.value && !window.confirm('临时模式的数据只有导出JSON后才能恢复。仍要返回吗？')) return
  if (saving.value) return
  if (mode.value === 'folder') {
    if (saveTimer !== null) {
      window.clearTimeout(saveTimer)
      saveTimer = null
    }
    await saveNow()
    try {
      await forgetRememberedDirectory()
    } catch (problem) {
      handleError(problem instanceof Error ? problem.message : '无法清除上次文件夹记录。')
      return
    }
  }
  project.value = null
  directory.value = null
  remembered.value = null
  active.value = 'profile'
  notice.value = ''
  materialIssues.value = []
  showMaterialRecovery.value = false
}

function handleChanged() {
  notice.value = ''
}

function handleError(message: string) {
  error.value = message
  window.setTimeout(() => { if (error.value === message) error.value = '' }, 7000)
}

async function refreshMaterialIssues() {
  if (!directory.value || !project.value) return
  materialIssues.value = await inspectProofWorkspace(directory.value, project.value)
  if (!materialIssues.value.length) {
    notice.value = '证明材料记录已与本地文件同步。'
    showMaterialRecovery.value = false
  } else {
    notice.value = `还有 ${materialIssues.value.length} 个材料变化可处理。`
  }
}

async function repairMaterialIssue(issue: ProofWorkspaceIssue) {
  if (!directory.value || !project.value || repairingMaterial.value) return
  if (issue.kind === 'missing' && !issue.recoverySourceName
    && !window.confirm(`确认从项目记录中移除 ${issue.name}？如果文件只是临时移走，可先放回后点击“重新检查”。`)) return
  if (issue.kind === 'untracked' && !issue.targetEntryId && !window.confirm(`删除未关联文件 ${issue.name}？此操作会删除电脑中的该文件。`)) return
  repairingMaterial.value = issue.id
  try {
    if (issue.kind === 'modified') await acceptModifiedProof(directory.value, project.value, issue)
    else if (issue.kind === 'missing' && issue.recoverySourceName) await restoreMissingProofFile(directory.value, project.value, issue)
    else if (issue.kind === 'missing') await removeMissingProofReference(directory.value, project.value, issue)
    else if (issue.targetEntryId) await adoptUntrackedProof(directory.value, project.value, issue)
    else await removeUntrackedProof(directory.value, issue)
    await refreshMaterialIssues()
    await saveNow()
  } catch (problem) {
    handleError(problem instanceof Error ? problem.message : '材料修复失败。')
  } finally {
    repairingMaterial.value = ''
  }
}

function applyProfileRule() {
  if (!project.value) return
  const rule = profileRules.value.find((item) => item.class_name === project.value?.student.class_name)
  project.value.student.advisor = rule?.advisor || ''
  notice.value = rule?.advisor ? '已按所选行政班级带入辅导员。' : ''
}

function flashProblemTarget(element: HTMLElement | null) {
  if (!element) return
  element.scrollIntoView({ behavior: 'smooth', block: 'center' })
  element.classList.remove('problem-target-flash')
  void element.offsetWidth
  element.classList.add('problem-target-flash')
  const control = element.matches('input,select,button')
    ? element : element.querySelector<HTMLElement>('input,select,button')
  control?.focus({ preventScroll: true })
  window.setTimeout(() => element.classList.remove('problem-target-flash'), 1800)
}

async function navigateToProblem(path: string) {
  if (path === 'materials') {
    await refreshMaterialIssues()
    showMaterialRecovery.value = true
    await nextTick()
    flashProblemTarget(document.querySelector<HTMLElement>('.material-recovery'))
    return
  }
  const profile = path.match(/^student\.([a-z_]+)$/)
  if (profile) {
    active.value = 'profile'
    await nextTick()
    flashProblemTarget(document.querySelector<HTMLElement>(`.profile-panel [data-problem-target="${profile[1]}"]`))
    return
  }
  const entry = path.match(/^entries\.([a-z0-9_]+)(?:\.(\d+))?/)
  if (!entry) return
  active.value = entry[1] as StepKey
  focusRequest.value = { path, token: Date.now() + Math.random() }
}

function stepMeta(key: StepKey): string {
  if (!project.value || !schema.value) return ''
  if (key === 'profile') return Object.values(project.value.student).filter(Boolean).length >= 6 ? '完成' : '待填写'
  if (key === 'generate') return totalProblems.value ? `${totalProblems.value}项` : '可生成'
  const category = schema.value.categories.find((item) => item.key === key)
  return category ? `${project.value.entries[key].length}项 · ${categoryScore(schema.value, project.value, key).toFixed(1)}分` : ''
}
</script>

<template>
  <div class="fill-assistant">
    <div v-if="loading" class="assistant-loading">正在加载填写规则和模板版本…</div>
    <div v-else-if="!project" class="assistant-landing">
      <div class="landing-copy"><p class="eyebrow">综测表格填写助手</p><h1>从项目开始，而不是从空白 Excel 开始</h1><p>填写进度和证明材料长期保存在你选择的电脑文件夹。关闭网页或浏览器后，重新选择同一文件夹即可继续。</p></div>
      <div v-if="error" class="status error" role="alert">{{ error }}</div>
      <div v-if="!newProjectSetup" class="landing-actions">
        <button type="button" :disabled="!folderSupported" @click="beginNewProject"><strong>新建填写项目</strong><span>先确认年级和统计学期，再选择本地文件夹</span></button>
        <button type="button" :disabled="!folderSupported" @click="openDirectory()"><strong>继续已有项目</strong><span>读取文件夹中的“综测填写进度.zc.json”</span></button>
        <button v-if="remembered" type="button" @click="openDirectory(remembered)"><strong>继续上次文件夹</strong><span>{{ remembered.name }} · 需要时重新授权</span></button>
      </div>
      <section v-else class="template-onboarding" aria-labelledby="template-onboarding-title">
        <header><p class="section-kicker">新建项目</p><h2 id="template-onboarding-title">确认模板适用范围</h2><p>年级和统计学期来自表1下拉选项，不会在页面中写死。</p></header>
        <template v-if="!customTemplateMode">
          <dl class="template-scope">
            <div><dt>当前模板</dt><dd>{{ manifest?.template_version || '默认模板' }}</dd></div>
            <div><dt>适用年级</dt><dd>{{ defaultGrades.join('、') || '未读取到' }}</dd></div>
            <div><dt>统计学期</dt><dd>{{ defaultTerms.join('、') || '未读取到' }}</dd></div>
          </dl>
          <p class="template-caution">请确认与你本次需要填写的综测表一致。</p>
          <div class="template-onboarding-actions"><button class="text-action" type="button" @click="cancelNewProject">返回</button><button class="secondary-action" type="button" @click="customTemplateMode = true">不符合，更换模板</button><button type="button" :disabled="!defaultGrades.length || !defaultTerms.length" @click="startNew(false)">符合，继续新建</button></div>
        </template>
        <template v-else>
          <div class="template-pair-fields">
            <label><span>表1模板 (.xlsx)</span><input type="file" accept=".xlsx" @change="customTemplatePicked('table1', $event)"><small>{{ customTable1?.name || '请选择表1' }}</small></label>
            <label><span>表2模板 (.xlsx)</span><input type="file" accept=".xlsx" @change="customTemplatePicked('table2', $event)"><small>{{ customTable2?.name || '请选择配套表2' }}</small></label>
          </div>
          <button class="secondary-action template-inspect" type="button" :disabled="!customTable1 || !customTable2 || templateChecking" @click="inspectCustomTemplateSet">{{ templateChecking ? '正在检查…' : '检查这套模板' }}</button>
          <p v-if="templateStatus" :class="['template-status', { ready: customInspection }]" role="status">{{ templateStatus }}</p>
          <dl v-if="customInspection" class="template-scope">
            <div><dt>适用年级</dt><dd>{{ customInspection.profile.grades.join('、') }}</dd></div>
            <div><dt>统计学期</dt><dd>{{ customInspection.profile.terms.join('、') }}</dd></div>
            <div><dt>行政班级</dt><dd>{{ customInspection.profile.class_names.length }} 个可选班级</dd></div>
          </dl>
          <p class="template-privacy">模板只会临时上传检查，响应完成前删除；确认后的副本保存在你选择的项目文件夹。</p>
          <div class="template-onboarding-actions"><button class="text-action" type="button" @click="customTemplateMode = false">返回默认模板</button><button type="button" :disabled="!customInspection" @click="startNew(true)">确认这套模板并新建</button></div>
        </template>
      </section>
    </div>

    <template v-else-if="effectiveSchema">
      <header class="project-bar">
        <div><button class="back-link" type="button" :disabled="saving" @click="closeProject">← 退出当前项目</button><strong>{{ project.student.name || '未命名项目' }}<span v-if="project.student.student_id"> · {{ project.student.student_id }}</span></strong><small>{{ directory?.name || '临时项目' }} · {{ workspaceLabel(mode) }}</small></div>
        <div class="save-tools"><span :class="{ saving }">{{ saveState }}</span><button v-if="mode === 'folder'" class="secondary-action" type="button" :disabled="saving" @click="beginTemplateChange">更换模板</button><button class="secondary-action" type="button" @click="exportProject">导出项目JSON</button><button v-if="mode === 'folder'" class="secondary-action" type="button" @click="saveNow">立即保存</button></div>
      </header>
      <div v-if="recovered" class="recovery-banner">主进度文件校验失败，已从本地备份恢复并重写主文件。</div>
      <div v-if="notice" class="recovery-banner material-change-banner"><span>{{ notice }}</span><button v-if="materialIssues.length" type="button" @click="showMaterialRecovery = !showMaterialRecovery">{{ showMaterialRecovery ? '收起处理' : '处理材料变化' }}</button></div>
      <div v-if="error" class="floating-error" role="alert">{{ error }}<button type="button" aria-label="关闭" @click="error = ''">×</button></div>
      <section v-if="templateChangeOpen" class="template-change" aria-labelledby="template-change-title">
        <header><div><p class="section-kicker">项目模板</p><h2 id="template-change-title">更换表1、表2模板</h2><p>已有项目和材料保持不变，只处理新旧模板之间不兼容的信息。</p></div><button class="text-action" type="button" :disabled="templateChangeSaving" @click="cancelTemplateChange">关闭</button></header>
        <div class="template-pair-fields">
          <label><span>新表1模板 (.xlsx)</span><input type="file" accept=".xlsx" :disabled="templateChangeSaving" @change="customTemplatePicked('table1', $event)"><small>{{ customTable1?.name || '请选择表1' }}</small></label>
          <label><span>配套表2模板 (.xlsx)</span><input type="file" accept=".xlsx" :disabled="templateChangeSaving" @change="customTemplatePicked('table2', $event)"><small>{{ customTable2?.name || '请选择表2' }}</small></label>
        </div>
        <button class="secondary-action template-inspect" type="button" :disabled="!customTable1 || !customTable2 || templateChecking || templateChangeSaving" @click="inspectCustomTemplateSet">{{ templateChecking ? '正在检查…' : '检查新模板' }}</button>
        <p v-if="templateStatus" :class="['template-status', { ready: customInspection }]" role="status">{{ templateStatus }}</p>
        <div v-if="customInspection" class="template-differences">
          <p v-if="!templateDifferences.length" class="check-success">适用信息与当前模板一致，已有填写内容不会改变。</p>
          <template v-else>
            <article v-for="item in templateDifferences" :key="item.key">
              <div><strong>{{ item.label }}</strong><span>当前：{{ item.current || '未填写' }}</span></div>
              <span aria-hidden="true">→</span>
              <strong v-if="item.currentValid">保持不变</strong>
              <strong v-else-if="item.after.length === 1">{{ item.resolution }}</strong>
              <select v-else v-model="templateResolutions[item.key]" :aria-label="`新模板${item.label}`" @change="templateResolutionChanged(item.key)">
                <option v-if="item.required" value="" disabled hidden>请选择</option>
                <option v-else value="">不填写</option>
                <option v-for="option in item.after" :key="option" :value="option">{{ option }}</option>
              </select>
            </article>
          </template>
          <small>未列出的信息及所有 B1、B2、C 类项目不会修改。</small>
        </div>
        <div class="template-change-actions"><button class="text-action" type="button" :disabled="templateChangeSaving" @click="cancelTemplateChange">取消</button><button type="button" :disabled="!templateChangeReady || templateChangeSaving" @click="confirmTemplateChange">{{ templateChangeSaving ? '正在保存模板…' : '确认差异并更换模板' }}</button></div>
      </section>
      <section v-if="showMaterialRecovery && materialIssues.length" class="material-recovery" aria-labelledby="material-recovery-title">
        <header><div><strong id="material-recovery-title">处理本地材料变化</strong><span>项目可以继续打开；逐项确认后再生成文件。</span></div><button class="secondary-action" type="button" :disabled="Boolean(repairingMaterial)" @click="refreshMaterialIssues">重新检查</button></header>
        <div class="material-recovery-list">
          <article v-for="issue in materialIssues" :key="issue.id">
            <div><strong>{{ issue.name }}</strong><span>{{ issue.message }}</span></div>
            <button v-if="issue.kind === 'modified'" type="button" :disabled="Boolean(repairingMaterial)" @click="repairMaterialIssue(issue)">采用当前文件</button>
            <button v-else-if="issue.kind === 'missing' && issue.recoverySourceName" type="button" :disabled="Boolean(repairingMaterial)" @click="repairMaterialIssue(issue)">恢复原文件名</button>
            <button v-else-if="issue.kind === 'missing'" class="secondary-action" type="button" :disabled="Boolean(repairingMaterial)" @click="repairMaterialIssue(issue)">移除失效记录</button>
            <button v-else-if="issue.targetEntryId" type="button" :disabled="Boolean(repairingMaterial)" @click="repairMaterialIssue(issue)">恢复关联到{{ issue.targetLabel }}</button>
            <button v-else class="danger-text" type="button" :disabled="Boolean(repairingMaterial)" @click="repairMaterialIssue(issue)">删除未关联文件</button>
          </article>
        </div>
      </section>
      <div class="assistant-shell">
        <nav class="task-nav" aria-label="填写步骤">
          <p>填写任务</p>
          <button v-for="step in steps" :key="step.key" type="button" :class="{ active: active === step.key }" @click="active = step.key"><span>{{ step.label }}</span><small>{{ stepMeta(step.key) }}</small></button>
        </nav>
        <main class="assistant-content">
          <section v-if="active === 'profile'" class="profile-panel">
            <header class="category-heading"><div><p class="section-kicker">项目信息</p><h2>基本信息</h2><p>这些内容会写入表1、表2和最终文件名。</p></div></header>
            <div class="profile-grid">
              <label data-problem-target="term"><span>统计学期<em>{{ profileOptions('term').length === 1 ? '来自模板' : '必填' }}</em></span><input v-if="profileOptions('term').length === 1" :value="project.student.term" type="text" readonly><select v-else v-model="project.student.term"><option disabled hidden value="">请选择统计学期</option><option v-for="name in profileOptions('term')" :key="name" :value="name">{{ name }}</option></select></label>
              <label data-problem-target="name"><span>姓名<em>{{ folderIdentity ? '来自文件夹' : '必填' }}</em></span><input v-model.trim="project.student.name" type="text" maxlength="40" :readonly="Boolean(folderIdentity)"></label>
              <label data-problem-target="student_id"><span>学号<em>{{ folderIdentity ? '来自文件夹' : '必填' }}</em></span><input v-model.trim="project.student.student_id" type="text" inputmode="numeric" maxlength="20" :readonly="Boolean(folderIdentity)"></label>
              <label data-problem-target="grade"><span>年级<em>{{ profileOptions('grade').length === 1 ? '来自模板' : '必填' }}</em></span><input v-if="profileOptions('grade').length === 1" :value="project.student.grade" type="text" readonly><select v-else v-model="project.student.grade"><option disabled hidden value="">请选择年级</option><option v-for="name in profileOptions('grade')" :key="name" :value="name">{{ name }}</option></select></label>
              <label data-problem-target="class_name"><span>行政班级<em>必填</em></span><select v-model="project.student.class_name" @change="applyProfileRule"><option disabled hidden value="">请选择行政班级</option><option v-for="name in profileOptions('class_name')" :key="name" :value="name">{{ name }}</option></select></label>
              <label data-problem-target="major"><span>专业<em>必填</em></span><select v-model="project.student.major"><option disabled hidden value="">请选择专业</option><option v-for="name in profileOptions('major')" :key="name" :value="name">{{ name }}</option></select></label>
              <label data-problem-target="advisor"><span>辅导员</span><select v-model="project.student.advisor"><option value="">不填写</option><option v-for="name in advisorNames" :key="name" :value="name">{{ name }}</option></select></label>
            </div>
            <p v-if="directory && recommendedFolder && directory.name !== recommendedFolder" class="inline-warning">建议项目文件夹命名为“{{ recommendedFolder }}”。浏览器不能自动重命名顶层文件夹，你可以在关闭项目后手动调整。</p>
            <div class="profile-next"><button type="button" @click="active = 'b1'">继续填写 B1 →</button></div>
          </section>
          <CategoryEditor v-else-if="currentCategory" :category="currentCategory" :categories="effectiveSchema.categories" :project="project" :events="events" :directory="directory" :focus-request="focusRequest" @changed="handleChanged" @error="handleError" />
          <GenerationPanel v-else-if="active === 'generate'" :schema="effectiveSchema" :project="project" :directory="directory" :mode="mode" @changed="handleChanged" @error="handleError" @navigate="navigateToProblem" @change-template="beginTemplateChange" />
        </main>
      </div>
    </template>
  </div>
</template>
