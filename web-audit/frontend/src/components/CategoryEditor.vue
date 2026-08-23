<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import type { AssistantCategory, CatalogEvent, FillProject, ProjectEntry, ProofReference } from '../types/assistant'
import { removeEntryProofs, reuseProofFiles, synchronizeProofNames } from '../services/proof-manager'
import { b1LinkCandidates, entryScore, eventMatches, exactEvent, validateProject } from '../services/project-scoring'
import ProofDropZone from './ProofDropZone.vue'

const props = defineProps<{
  category: AssistantCategory
  categories: AssistantCategory[]
  project: FillProject
  events: CatalogEvent[]
  directory: FileSystemDirectoryHandle | null
  focusRequest?: { path: string; token: number } | null
}>()
const emit = defineEmits<{ changed: []; error: [message: string] }>()
const selectedId = ref('')
const linkTarget = ref('')
const catalogQuery = ref('')
const catalogEditing = ref(false)
const showUnlistedPrompt = ref(false)
const showB1Choices = ref(false)
const showB1Start = ref(false)
const b1StartTarget = ref('')
const showBlankB2Warning = ref(false)
const proofHashSnapshot = ref<string[]>([])
const initializingLinkedProofs = ref(false)
const entryListElement = ref<HTMLElement | null>(null)
const entryEditorElement = ref<HTMLElement | null>(null)

const entries = computed(() => props.project.entries[props.category.key])
const b1Entries = computed(() => props.project.entries.b1)
const b1StartEntries = computed(() => b1Entries.value.filter((entry) => !entry.excluded_from_scoring))
const c3Entries = computed(() => props.project.entries.c3)
const selected = computed(() => entries.value.find((item) => item.id === selectedId.value) || entries.value[0] || null)
const selectedIndex = computed(() => selected.value ? entries.value.indexOf(selected.value) : -1)
const categoryProblems = computed(() => validateProject({
  schema_version: props.project.schema_version,
  template_version: props.project.template_version,
  rule_version: props.project.rule_version,
  project_filename: '', proof_directory: '', supported_browsers: [], categories: [props.category],
}, props.project).filter((item) => item.path.startsWith(`entries.${props.category.key}`)))
const currentEntryProblems = computed(() => categoryProblems.value.filter((item) => item.path.startsWith(`entries.${props.category.key}.${selectedIndex.value}.`)))
const currentProblemLabels = computed(() => [...new Set(currentEntryProblems.value.map((problem) => {
  const required = problem.message.match(/请填写(.+)$/)?.[1]
  if (required) return required
  if (problem.path.endsWith('.catalog_event_id')) return '对应名单赛事'
  return problem.message.replace(/^.*?：/, '')
}))])

watch(() => props.category.key, () => {
  selectedId.value = entries.value[0]?.id || ''
  linkTarget.value = ''
  catalogQuery.value = ''
  catalogEditing.value = false
  showUnlistedPrompt.value = false
  showB1Choices.value = false
  showB1Start.value = false
  showBlankB2Warning.value = false
  b1StartTarget.value = props.category.key === 'b2' ? b1StartEntries.value[0]?.id || '' : ''
}, { immediate: true })
watch(
  () => b1StartEntries.value.map((entry) => entry.id).join('|'),
  () => {
    if (props.category.key !== 'b2') return
    if (!b1StartEntries.value.some((entry) => entry.id === b1StartTarget.value)) {
      b1StartTarget.value = b1StartEntries.value[0]?.id || ''
    }
  },
)
watch(entries, () => {
  if (!entries.value.some((item) => item.id === selectedId.value)) selectedId.value = entries.value[0]?.id || ''
}, { deep: false })
watch(selectedId, async () => {
  catalogQuery.value = ''
  catalogEditing.value = false
  showUnlistedPrompt.value = false
  showB1Choices.value = false
  proofHashSnapshot.value = selected.value?.proofs.map((proof) => proof.sha256) || []
  await nextTick()
  entryEditorElement.value?.scrollTo?.({ top: 0 })
  entryListElement.value?.querySelector<HTMLElement>('button.active')?.scrollIntoView?.({ block: 'nearest' })
}, { immediate: true })
watch(() => props.focusRequest?.token, async () => {
  const path = props.focusRequest?.path || ''
  const matched = path.match(new RegExp(`^entries\\.${props.category.key}(?:\\.(\\d+))?(?:\\.(.+))?$`))
  if (!matched) return
  const index = matched[1] === undefined ? 0 : Number(matched[1])
  if (entries.value[index]) selectedId.value = entries.value[index].id
  await nextTick()
  const suffix = matched[2] || ''
  let target = 'category'
  const field = suffix.match(/^values\.([a-z0-9_]+)/)?.[1]
  if (field) target = field
  else if (suffix === 'catalog_event_id') target = 'catalog_event'
  else if (suffix === 'b1_resolution') target = 'b1_resolution'
  else if (suffix === 'proofs') target = 'proofs'
  const root = document.querySelector<HTMLElement>(`.category-workspace[data-category-key="${props.category.key}"]`)
  const element = root?.querySelector<HTMLElement>(`[data-problem-target="${target}"]`) || root
  if (!element) return
  element.scrollIntoView({ behavior: 'smooth', block: 'center' })
  element.classList.remove('problem-target-flash')
  void element.offsetWidth
  element.classList.add('problem-target-flash')
  const control = element.matches('input,select,button')
    ? element : element.querySelector<HTMLElement>('input,select,button')
  control?.focus({ preventScroll: true })
  window.setTimeout(() => element.classList.remove('problem-target-flash'), 1800)
})

function entryProblems(index: number) {
  return categoryProblems.value.filter((item) => item.path.startsWith(`entries.${props.category.key}.${index}.`))
}

function entryState(index: number): '待关联' | '待填写' | '完成' {
  const problems = entryProblems(index)
  if (problems.some((item) => item.path.endsWith('.catalog_event_id'))) return '待关联'
  return problems.length ? '待填写' : '完成'
}

function optionValue(option: string | { value: string }): string {
  return typeof option === 'string' ? option : option.value
}

function monthYear(fieldKey: string): string {
  return String(selected.value?.values[fieldKey] || '').split('-')[0].replace(/\D/g, '').slice(0, 4)
}

function monthNumber(fieldKey: string): string {
  return String(selected.value?.values[fieldKey] || '').match(/-(0[1-9]|1[0-2])$/)?.[1] || ''
}

function updateMonthField(fieldKey: string, part: 'year' | 'month', event: Event) {
  if (!selected.value) return
  const control = event.currentTarget as HTMLInputElement | HTMLSelectElement
  const year = part === 'year' ? control.value.replace(/\D/g, '').slice(0, 4) : monthYear(fieldKey)
  const month = part === 'month' ? control.value : monthNumber(fieldKey)
  if (part === 'year') control.value = year
  selected.value.values[fieldKey] = year && month ? `${year}-${month}` : year || (month ? `-${month}` : '')
  fieldChanged(fieldKey)
}

function blankEntry(): ProjectEntry {
  const values: ProjectEntry['values'] = {}
  props.category.fields.forEach((field) => {
    if (field.key === 'proof_status') values[field.key] = '尚未开出证明'
    else if (field.key === 'participation_score') values[field.key] = 0
    else values[field.key] = ''
  })
  if (props.category.key === 'c2') values.award = '仅参与，无获奖'
  if (props.category.key === 'c3') {
    values.team = '个人/系数1'
    values.award = '仅参与，无获奖'
  }
  return {
    id: crypto.randomUUID(), values, proofs: [], catalog_event_id: '', catalog_event_name: '',
    event_match_status: '', unlisted_event_acknowledged: false, b1_resolution: '', validation_status: 'draft',
  }
}

function appendBlankEntry() {
  const entry = blankEntry()
  entries.value.push(entry)
  selectedId.value = entry.id
  emit('changed')
}

function addEntry() {
  if (entries.value.length >= props.category.capacity) {
    emit('error', `${props.category.short_label}模板最多填写 ${props.category.capacity} 项。`)
    return
  }
  if (props.category.key === 'b2') {
    showBlankB2Warning.value = true
    return
  }
  appendBlankEntry()
}

function confirmBlankB2() {
  showBlankB2Warning.value = false
  if (entries.value.length >= props.category.capacity) {
    emit('error', `B2模板最多填写 ${props.category.capacity} 项。`)
    return
  }
  appendBlankEntry()
}

function useLinkedB2Creation() {
  showBlankB2Warning.value = false
  showB1Start.value = true
  if (!b1StartEntries.value.some((entry) => entry.id === b1StartTarget.value)) {
    b1StartTarget.value = b1StartEntries.value[0]?.id || ''
  }
}

function toggleB1Start() {
  showB1Start.value = !showB1Start.value
  if (showB1Start.value && !b1StartEntries.value.some((entry) => entry.id === b1StartTarget.value)) {
    b1StartTarget.value = b1StartEntries.value[0]?.id || ''
  }
}

async function createB2FromB1() {
  if (props.category.key !== 'b2' || !b1StartTarget.value) return
  if (entries.value.length >= props.category.capacity) return emit('error', `B2模板最多填写 ${props.category.capacity} 项。`)
  const b1 = b1Entries.value.find((entry) => entry.id === b1StartTarget.value)
  if (!b1) return
  const entry = blankEntry()
  entry.catalog_event_id = b1.catalog_event_id
  entry.catalog_event_name = b1.catalog_event_name
  entry.event_match_status = b1.event_match_status
  entry.unlisted_event_acknowledged = b1.unlisted_event_acknowledged
  entry.linked_b1_id = b1.id
  entry.b1_resolution = 'linked'
  entry.reuse_linked_b1_proofs = true
  entry.linked_proofs_initialized = false
  entry.values.name = b1.values.name || ''
  entry.values.date = b1.values.date || ''
  if ('proof_status' in entry.values) entry.values.proof_status = b1.values.proof_status || '尚未开出证明'
  const event = props.events.find((item) => item.event_id === b1.catalog_event_id)
  if ('level' in entry.values && event?.expected_b2_level) entry.values.level = event.expected_b2_level
  entries.value.push(entry)
  selectedId.value = entry.id
  linkTarget.value = b1.id
  showB1Start.value = false
  emit('changed')
  await initializeLinkedProofs(b1, entry)
}

async function duplicateEntry() {
  if (!selected.value) return
  if (entries.value.length >= props.category.capacity) return emit('error', `${props.category.short_label}已达到模板容量。`)
  const copy = structuredClone(selected.value)
  copy.id = crypto.randomUUID()
  copy.proofs = []
  copy.linked_b1_id = undefined
  copy.b1_resolution = ''
  copy.reuse_linked_b1_proofs = false
  copy.linked_proofs_initialized = false
  entries.value.splice(selectedIndex.value + 1, 0, copy)
  selectedId.value = copy.id
  emit('changed')
}

async function syncNames() {
  if (!props.directory) return
  const directory = await props.directory.getDirectoryHandle('证明材料', { create: true })
  await synchronizeProofNames(directory, props.project)
}

async function removeEntry() {
  if (!selected.value) return
  const removedId = selected.value.id
  const names = selected.value.proofs.map((item) => item.name).join('、')
  const message = names ? `删除本项会同时删除材料：${names}。继续吗？` : '删除这一项？'
  if (!window.confirm(message)) return
  try {
    if (props.directory) await removeEntryProofs(props.directory, selected.value)
    entries.value.splice(selectedIndex.value, 1)
    if (props.category.key === 'b1') {
      props.project.entries.b2.forEach((entry) => {
        if (entry.linked_b1_id !== removedId) return
        entry.linked_b1_id = undefined
        entry.b1_resolution = ''
        entry.reuse_linked_b1_proofs = false
        entry.linked_proofs_initialized = false
      })
    }
    await syncNames()
    emit('changed')
  } catch (error) {
    emit('error', error instanceof Error ? error.message : '删除项目失败。')
  }
}

async function moveEntry(direction: -1 | 1) {
  if (!selected.value) return
  const index = selectedIndex.value
  const target = index + direction
  if (target < 0 || target >= entries.value.length) return
  entries.value.splice(target, 0, entries.value.splice(index, 1)[0])
  try { await syncNames(); emit('changed') } catch (error) { emit('error', error instanceof Error ? error.message : '材料重排失败。') }
}

function fieldChanged(fieldKey: string) {
  if (!selected.value) return
  if (fieldKey === 'name' && ['b1', 'b2'].includes(props.category.key)) {
    if (!selected.value.catalog_event_id) {
      const match = exactEvent(String(selected.value.values.name || ''), props.events)
      if (match) selectCatalogEvent(match)
      else {
        selected.value.catalog_event_name = ''
        selected.value.event_match_status = ''
        selected.value.unlisted_event_acknowledged = false
        selected.value.excluded_from_scoring = false
      }
    }
  }
  emit('changed')
}

const suggestions = computed(() => {
  if (!selected.value || !['b1', 'b2'].includes(props.category.key)) return []
  if (selected.value.catalog_event_id && !catalogEditing.value) return []
  return eventMatches(catalogQuery.value || String(selected.value.values.name || ''), props.events, 5)
})

const catalogEvent = computed(() => props.events.find((item) => item.event_id === selected.value?.catalog_event_id) || null)
const catalogEventName = computed(() => catalogEvent.value?.canonical_name || selected.value?.catalog_event_name || '')
const catalogClassificationLabel = computed(() => {
  if (!catalogEvent.value) return '已关联名单赛事'
  if (catalogEvent.value.classification === 'b_event') return 'B 类赛事'
  if (catalogEvent.value.classification === 'c3') return '应计入 C3'
  return '目前不加综测'
})
const isBEventCategory = computed(() => ['b1', 'b2'].includes(props.category.key))

watch(
  () => [selected.value?.id, selected.value?.catalog_event_id, props.events.length],
  () => {
    if (!selected.value?.catalog_event_id) return
    const event = props.events.find((item) => item.event_id === selected.value?.catalog_event_id)
    if (!event || (selected.value.catalog_event_name === event.canonical_name && selected.value.event_match_status === 'matched')) return
    selected.value.catalog_event_name = event.canonical_name
    selected.value.event_match_status = 'matched'
    selected.value.unlisted_event_acknowledged = false
    emit('changed')
  },
  { immediate: true },
)

function associateEntry(entry: ProjectEntry, event: CatalogEvent) {
  entry.catalog_event_id = event.event_id
  entry.catalog_event_name = event.canonical_name
  entry.event_match_status = 'matched'
  entry.unlisted_event_acknowledged = false
  entry.excluded_from_scoring = event.classification === 'no_credit'
}

function selectCatalogEvent(event: CatalogEvent) {
  if (!selected.value) return
  if (props.category.key === 'b2') {
    const linked = b1Entries.value.find((entry) => entry.id === selected.value?.linked_b1_id)
    if (linked?.catalog_event_id && linked.catalog_event_id !== event.event_id) {
      selected.value.linked_b1_id = undefined
      selected.value.b1_resolution = ''
      selected.value.reuse_linked_b1_proofs = false
      selected.value.linked_proofs_initialized = false
    } else if (linked) {
      associateEntry(linked, event)
    }
  }
  associateEntry(selected.value, event)
  catalogQuery.value = ''
  catalogEditing.value = false
  showUnlistedPrompt.value = false
  emit('changed')
}

function fillCatalogName() {
  if (!selected.value || !catalogEventName.value) return
  selected.value.values.name = catalogEventName.value
  emit('changed')
}

function startCatalogSearch() {
  catalogEditing.value = true
  catalogQuery.value = ''
  showUnlistedPrompt.value = false
}

function cancelCatalogSearch() {
  catalogEditing.value = false
  catalogQuery.value = ''
  showUnlistedPrompt.value = false
}

function startUnlistedApplication() {
  showUnlistedPrompt.value = true
}

function acknowledgeUnlistedEvent() {
  if (!selected.value) return
  selected.value.catalog_event_id = ''
  selected.value.catalog_event_name = ''
  selected.value.event_match_status = 'unlisted'
  selected.value.unlisted_event_acknowledged = true
  selected.value.excluded_from_scoring = false
  catalogEditing.value = false
  showUnlistedPrompt.value = false
  emit('changed')
}

const explicitLinkedB1 = computed(() => props.category.key === 'b2' && selected.value?.linked_b1_id
  ? b1Entries.value.find((entry) => entry.id === selected.value?.linked_b1_id) || null
  : null)
const linkCandidates = computed(() => props.category.key === 'b2' && selected.value
  ? b1LinkCandidates(props.project, selected.value)
  : [])
const linkOptions = computed(() => {
  const recommended = new Set(linkCandidates.value.map((candidate) => candidate.entry.id))
  return [
    ...linkCandidates.value.map((candidate) => ({ entry: candidate.entry, recommended: true, reasons: candidate.reasons })),
    ...b1Entries.value.filter((entry) => !recommended.has(entry.id)).map((entry) => ({ entry, recommended: false, reasons: [] })),
  ]
})
watch(
  () => [selected.value?.id, showB1Choices.value, linkOptions.value.map((option) => option.entry.id).join('|')],
  () => {
    if (props.category.key !== 'b2') return
    const available = linkOptions.value.map((option) => option.entry.id)
    if (!available.includes(linkTarget.value)) linkTarget.value = explicitLinkedB1.value?.id || available[0] || ''
  },
  { immediate: true },
)
const showB1Linking = computed(() => props.category.key === 'b2' && selected.value && catalogEvent.value?.classification === 'b_event')
const linkedB1Index = computed(() => explicitLinkedB1.value ? b1Entries.value.indexOf(explicitLinkedB1.value) + 1 : 0)
function b1OptionLabel(entry: ProjectEntry): string {
  const index = b1Entries.value.indexOf(entry) + 1
  const details = [entry.values.date, entry.values.contest_type].filter(Boolean).join(' · ')
  return `B1-${index} · ${entry.values.name || '未命名B1'}${details ? ` · ${details}` : ''} · ${entry.proofs.length}份材料`
}

function updateProofSnapshot() {
  proofHashSnapshot.value = selected.value?.proofs.map((proof) => proof.sha256) || []
}

function projectEntry(entry: ProjectEntry): ProjectEntry {
  return Object.values(props.project.entries).flat().find((item) => item.id === entry.id) || entry
}

async function copyLinkedProofs(source: ProjectEntry, target: ProjectEntry, proofs?: ProofReference[]): Promise<boolean> {
  if (!props.directory) return false
  try {
    const currentSource = projectEntry(source)
    const currentTarget = projectEntry(target)
    const sourceProofs = proofs ?? currentSource.proofs
    if (!sourceProofs.length) return true
    const count = await reuseProofFiles(props.directory, props.project, currentSource, currentTarget, sourceProofs)
    if (count) emit('changed')
    return true
  } catch (error) {
    emit('error', error instanceof Error ? error.message : '复用证明材料失败。')
    return false
  }
}

async function initializeLinkedProofs(source: ProjectEntry, target: ProjectEntry) {
  if (initializingLinkedProofs.value) return
  initializingLinkedProofs.value = true
  try {
    const copiedForward = await copyLinkedProofs(source, target)
    const copiedBackward = await copyLinkedProofs(target, source)
    if (copiedForward && copiedBackward) {
      const b2 = props.project.entries.b2.find((entry) => entry.id === source.id || entry.id === target.id)
      if (b2) {
        b2.reuse_linked_b1_proofs = true
        b2.linked_proofs_initialized = true
      }
      updateProofSnapshot()
      emit('changed')
    }
  } finally {
    initializingLinkedProofs.value = false
  }
}

async function setB1Link(target: ProjectEntry, automatic = false) {
  if (!selected.value) return
  selected.value.linked_b1_id = target.id
  selected.value.b1_resolution = 'linked'
  selected.value.reuse_linked_b1_proofs = true
  selected.value.linked_proofs_initialized = false
  linkTarget.value = target.id
  showB1Choices.value = false
  if (selected.value.catalog_event_id && catalogEvent.value) associateEntry(target, catalogEvent.value)
  emit('changed')
  await initializeLinkedProofs(target, selected.value)
  if (!automatic) emit('changed')
}

watch(
  () => [selected.value?.id, selected.value?.catalog_event_id, b1Entries.value.map((entry) => `${entry.id}:${entry.catalog_event_id}:${entry.values.name}:${entry.values.date}`).join('|')],
  () => {
    if (!showB1Linking.value || showB1Choices.value || !selected.value || selected.value.linked_b1_id || selected.value.b1_resolution) return
    if (linkCandidates.value.length === 1) void setB1Link(linkCandidates.value[0].entry, true)
  },
  { immediate: true },
)

watch(
  () => [selected.value?.id, selected.value?.linked_b1_id, selected.value?.reuse_linked_b1_proofs, selected.value?.linked_proofs_initialized, props.directory],
  () => {
    if (props.category.key !== 'b2' || !selected.value?.linked_b1_id || !explicitLinkedB1.value) return
    if (selected.value.reuse_linked_b1_proofs === undefined) selected.value.reuse_linked_b1_proofs = true
    if (selected.value.reuse_linked_b1_proofs && selected.value.linked_proofs_initialized !== true) {
      void initializeLinkedProofs(explicitLinkedB1.value, selected.value)
    }
  },
  { immediate: true },
)

async function createB1() {
  if (!selected.value) return
  const category = props.category.key === 'b2' ? props.category : null
  if (!category) return
  const b1Capacity = props.categories.find((item) => item.key === 'b1')?.capacity || 0
  if (b1Entries.value.length >= b1Capacity) return emit('error', `B1模板最多填写 ${b1Capacity} 项。`)
  const event = catalogEvent.value
  const b1: ProjectEntry = {
    id: crypto.randomUUID(), catalog_event_id: selected.value.catalog_event_id,
    catalog_event_name: selected.value.catalog_event_name, event_match_status: selected.value.event_match_status,
    unlisted_event_acknowledged: selected.value.unlisted_event_acknowledged,
    linked_b1_id: '', proofs: [], reuse_linked_b1_proofs: true,
    values: {
      name: selected.value.values.name,
      date: selected.value.values.date,
      contest_type: event?.allowed_b1_types?.[0] || '',
      completion: '统计学期内 参与且完成',
      proof_status: selected.value.values.proof_status || '尚未开出证明',
    },
  }
  b1Entries.value.push(b1)
  selected.value.linked_b1_id = b1.id
  selected.value.b1_resolution = 'create'
  selected.value.reuse_linked_b1_proofs = true
  selected.value.linked_proofs_initialized = false
  showB1Choices.value = false
  await initializeLinkedProofs(selected.value, b1)
  emit('changed')
}

async function linkExistingB1() {
  if (!selected.value || !linkTarget.value) return
  const target = props.project.entries.b1.find((item) => item.id === linkTarget.value)
  if (!target) return
  await setB1Link(target)
}

function resolveB1(value: 'previous_year' | 'keep') {
  if (!selected.value) return
  selected.value.linked_b1_id = undefined
  selected.value.b1_resolution = value
  selected.value.reuse_linked_b1_proofs = false
  selected.value.linked_proofs_initialized = false
  showB1Choices.value = false
  emit('changed')
}

function reconsiderB1() {
  if (!selected.value) return
  selected.value.linked_b1_id = undefined
  selected.value.b1_resolution = ''
  selected.value.reuse_linked_b1_proofs = false
  selected.value.linked_proofs_initialized = false
  linkTarget.value = ''
  showB1Choices.value = true
  emit('changed')
}

function unlinkB1() {
  if (!selected.value) return
  selected.value.linked_b1_id = undefined
  selected.value.b1_resolution = 'keep'
  selected.value.reuse_linked_b1_proofs = false
  selected.value.linked_proofs_initialized = false
  linkTarget.value = ''
  showB1Choices.value = false
  emit('changed')
}

async function proofChanged() {
  emit('changed')
  if (!selected.value) return
  const previous = new Set(proofHashSnapshot.value)
  const added = selected.value.proofs.filter((proof) => !previous.has(proof.sha256))
  updateProofSnapshot()
  if (!added.length) return
  if (props.category.key === 'b2' && selected.value.reuse_linked_b1_proofs && explicitLinkedB1.value) {
    await copyLinkedProofs(selected.value, explicitLinkedB1.value, added)
  }
  if (props.category.key === 'b1') {
    for (const b2 of props.project.entries.b2.filter((entry) => entry.linked_b1_id === selected.value?.id && entry.reuse_linked_b1_proofs !== false)) {
      if (b2.reuse_linked_b1_proofs === undefined) b2.reuse_linked_b1_proofs = true
      await copyLinkedProofs(selected.value, b2, added)
    }
  }
}

async function proofReuseChanged() {
  if (!selected.value || !explicitLinkedB1.value) return
  emit('changed')
  if (!selected.value.reuse_linked_b1_proofs) return
  selected.value.linked_proofs_initialized = false
  await initializeLinkedProofs(explicitLinkedB1.value, selected.value)
}

async function moveToC3() {
  const c3Capacity = props.categories.find((item) => item.key === 'c3')?.capacity || 0
  if (!selected.value || c3Entries.value.length >= c3Capacity) return emit('error', 'C3已达到模板容量。')
  const moved: ProjectEntry = {
    id: crypto.randomUUID(), catalog_event_id: selected.value.catalog_event_id,
    catalog_event_name: selected.value.catalog_event_name, event_match_status: selected.value.event_match_status,
    unlisted_event_acknowledged: selected.value.unlisted_event_acknowledged, proofs: selected.value.proofs,
    values: {
      name: selected.value.values.name,
      date: selected.value.values.date,
      participation_score: 0,
      team: '个人/系数1',
      award: '仅参与，无获奖',
      proof_status: selected.value.values.proof_status || '尚未开出证明',
    },
  }
  selected.value.proofs = []
  c3Entries.value.push(moved)
  entries.value.splice(selectedIndex.value, 1)
  try { await syncNames(); emit('changed') } catch (error) { emit('error', error instanceof Error ? error.message : '移动材料失败。') }
}

function applyExpected(field: string, value: string) {
  if (!selected.value) return
  selected.value.values[field] = value
  emit('changed')
}

function keepAsCustomScoredEntry() {
  acknowledgeUnlistedEvent()
}

function c1Maximum(): number | null {
  if (!selected.value || props.category.key !== 'c1') return null
  const position = props.category.fields.find((item) => item.key === 'position')?.options?.find((item) => optionValue(item) === selected.value?.values.position)
  const role = props.category.fields.find((item) => item.key === 'role')?.options?.find((item) => optionValue(item) === selected.value?.values.role)
  if (!position || typeof position === 'string') return null
  const coefficient = role && typeof role !== 'string' ? role.coefficient || 1 : 1
  return Math.round((position.maximum_score || 40) * coefficient * 10) / 10
}
</script>

<template>
  <section class="category-workspace" :data-category-key="category.key" data-problem-target="category">
    <header class="category-heading">
      <div><p class="section-kicker">{{ category.short_label }}</p><h2>{{ category.label }}</h2><p>{{ entries.length }} / {{ category.capacity }} 项 · 当前 {{ entries.reduce((sum, item) => sum + entryScore(category, item), 0).toFixed(1) }} 分 · 上限 {{ category.score_cap }} 分</p></div>
      <div class="category-heading-actions"><button v-if="category.key === 'b2' && b1StartEntries.length" class="secondary-action" type="button" :disabled="entries.length >= category.capacity" @click="toggleB1Start">从B1创建B2</button><button type="button" :disabled="entries.length >= category.capacity" @click="addEntry">{{ category.key === 'b2' ? '新增空白B2' : '新增一项' }}</button></div>
    </header>
    <section v-if="category.key === 'b2' && b1StartEntries.length && (showB1Start || !entries.length)" class="b2-start-link" aria-label="从B1创建B2">
      <div><strong>从已有 B1 创建并关联</strong><span>名称、年月、名单赛事和证明材料会自动带入B2。</span></div>
      <select v-model="b1StartTarget" aria-label="选择对应的B1记录"><option v-for="entry in b1StartEntries" :key="entry.id" :value="entry.id">{{ b1OptionLabel(entry) }}</option></select>
      <button type="button" :disabled="!b1StartTarget" @click="createB2FromB1">创建并关联B2</button>
      <button v-if="entries.length" class="text-action" type="button" @click="showB1Start = false">取消</button>
    </section>
    <div v-if="!entries.length" class="empty-category"><strong>{{ category.key === 'b2' && b1StartEntries.length ? '也可以新增空白B2' : '本类暂无项目' }}</strong><span>{{ category.key === 'b2' && b1StartEntries.length ? '仅在往年已计参与分等特殊情况下使用，稍后仍可手动关联。' : '有内容时再新增，不需要为没有参与的类别创建空行。' }}</span><button :class="{ 'secondary-action': category.key === 'b2' && b1StartEntries.length }" type="button" @click="addEntry">{{ category.key === 'b2' ? '新增空白B2' : '新增第一项' }}</button></div>
    <div v-else class="entry-layout">
      <aside ref="entryListElement" class="entry-list" aria-label="项目列表">
        <button v-for="(entry, index) in entries" :key="entry.id" type="button" :class="{ active: selected?.id === entry.id }" @click="selectedId = entry.id">
          <span>{{ category.key === 'academic' ? 'B2' : category.short_label.replace('赛事', '') }}-{{ index + 1 }}</span>
          <strong>{{ entry.values.name || entry.values.organization || '未命名项目' }}</strong>
          <small>{{ entryState(index) }} · {{ entryScore(category, entry).toFixed(1) }} 分 · {{ entry.proofs.length }} 份材料</small>
        </button>
      </aside>
      <div v-if="selected" ref="entryEditorElement" class="entry-editor">
        <div class="entry-tools">
          <span>第 {{ selectedIndex + 1 }} 项</span>
          <button class="text-action" type="button" :disabled="selectedIndex <= 0" @click="moveEntry(-1)">上移</button>
          <button class="text-action" type="button" :disabled="selectedIndex >= entries.length - 1" @click="moveEntry(1)">下移</button>
          <button class="text-action" type="button" @click="duplicateEntry">复制</button>
          <button class="danger-text" type="button" @click="removeEntry">删除</button>
        </div>
        <p v-if="currentProblemLabels.length" class="entry-problems"><strong>还差：</strong>{{ currentProblemLabels.join('、') }}</p>

        <section v-if="isBEventCategory" class="event-identity" data-problem-target="catalog_event" aria-label="赛事名称与名单对应关系">
          <div class="event-identity-heading">
            <span>对应名单赛事</span>
          </div>

          <div v-if="catalogEventName && !catalogEditing" class="catalog-selection">
            <strong>{{ catalogEventName }}</strong><span>{{ catalogClassificationLabel }}</span><button class="text-action" type="button" @click="startCatalogSearch">更换</button>
          </div>
          <div v-else-if="selected.unlisted_event_acknowledged && !catalogEditing" class="catalog-selection unlisted-selection">
            <strong>{{ selected.values.name }}</strong><span>申请新增</span><button class="text-action" type="button" @click="startCatalogSearch">更换</button>
          </div>
          <div v-else-if="!selected.unlisted_event_acknowledged || catalogEditing" class="catalog-search">
            <div class="catalog-search-heading"><label><span>搜索赛事名单</span><input v-model.trim="catalogQuery" type="search" :placeholder="String(selected.values.name || '输入赛事名称')"></label><button v-if="catalogEventName || selected.unlisted_event_acknowledged" class="text-action" type="button" @click="cancelCatalogSearch">取消</button></div>
            <div v-if="suggestions.length" class="event-suggestions">
              <p>{{ catalogQuery ? '搜索结果' : '根据表1填写名称推荐' }}</p>
              <button v-for="event in suggestions" :key="event.event_id" type="button" @click="selectCatalogEvent(event)">
                <strong>{{ event.display_name }}</strong><span>{{ event.classification === 'b_event' ? 'B 类赛事' : event.classification === 'c3' ? '应计入 C3' : '目前不加综测' }}</span>
              </button>
            </div>
            <p v-else-if="catalogQuery" class="catalog-empty">没有找到匹配赛事，可调整关键词。</p>
            <button class="unlisted-trigger" type="button" @click="startUnlistedApplication">名单中没有</button>
          </div>

          <label class="written-event-name" data-problem-target="name">
            <span>表1填写名称<em>必填</em></span>
            <div><input v-model.trim="selected.values.name" type="text" maxlength="160" @input="fieldChanged('name')"><button v-if="catalogEventName && selected.values.name !== catalogEventName" class="secondary-action" type="button" @click="fillCatalogName">使用标准名称</button></div>
          </label>

          <div v-if="(showUnlistedPrompt || selected.unlisted_event_acknowledged) && selected.values.name" class="unlisted-event-warning">
            <strong>B 类赛事以《睿信书院B 类综测赛事名单》为准，如需增加赛事，请向辅导员提交赛事综测加分证明。</strong>
            <div class="resolution-actions">
              <a class="secondary-action attachment-link" href="/api/v1/assistant/attachments/event-score-proof">下载赛事综测加分证明</a>
              <button v-if="!selected.unlisted_event_acknowledged" type="button" @click="acknowledgeUnlistedEvent">确认暂未收录，申请新增</button>
              <span v-else class="unlisted-confirmed">已标记为“未收录，申请新增”</span>
            </div>
          </div>
        </section>

        <div class="field-grid">
          <label v-for="field in category.fields.filter((item) => !isBEventCategory || !item.event_name)" :key="field.key" :class="{ wide: field.type === 'text' }" :data-problem-target="field.key">
            <span>{{ field.label }}<em v-if="field.required">必填</em></span>
            <select v-if="field.type === 'select'" v-model="selected.values[field.key]" @change="fieldChanged(field.key)">
              <option value="" disabled hidden>请选择</option>
              <option v-for="item in field.options" :key="optionValue(item)" :value="optionValue(item)">{{ optionValue(item) }}</option>
            </select>
            <input v-else-if="field.type === 'number'" v-model.number="selected.values[field.key]" type="number" :min="field.minimum" :max="field.maximum" :step="field.step || 1" @input="fieldChanged(field.key)">
            <div v-else-if="field.type === 'month'" class="month-input">
              <input :value="monthYear(field.key)" type="text" inputmode="numeric" pattern="[0-9]{4}" maxlength="4" :aria-label="`${field.label}年份`" placeholder="YYYY" @input="updateMonthField(field.key, 'year', $event)">
              <select :value="monthNumber(field.key)" :aria-label="`${field.label}月份`" :disabled="monthYear(field.key).length !== 4" @change="updateMonthField(field.key, 'month', $event)">
                <option value="" disabled hidden>月份</option>
                <option v-for="month in 12" :key="month" :value="String(month).padStart(2, '0')">{{ month }} 月</option>
              </select>
            </div>
            <input v-else v-model.trim="selected.values[field.key]" type="text" :maxlength="field.maximum_length" @input="fieldChanged(field.key)">
            <small v-if="field.key === 'score' && c1Maximum() !== null">按当前职务与正副职，建议不超过 {{ c1Maximum() }} 分</small>
            <small v-if="field.key === 'contest_type' && catalogEvent && category.key === 'b1' && catalogEvent.allowed_b1_types.length && !catalogEvent.allowed_b1_types.includes(String(selected.values.contest_type || ''))" class="field-advice">名单建议：{{ catalogEvent.allowed_b1_types.join(' 或 ') }}<button type="button" @click.prevent="applyExpected('contest_type', catalogEvent.allowed_b1_types[0])">采用</button></small>
            <small v-if="field.key === 'level' && catalogEvent && category.key === 'b2' && catalogEvent.expected_b2_level && catalogEvent.level_policy === 'explicit' && selected.values.level !== catalogEvent.expected_b2_level" class="field-advice">名单建议：{{ catalogEvent.expected_b2_level }}<button type="button" @click.prevent="applyExpected('level', catalogEvent.expected_b2_level)">采用</button></small>
          </label>
        </div>

        <div v-if="catalogEvent?.classification === 'c3'" class="rule-notice warning-block">
          <div><strong>这项内容在名单中计入 C3</strong><p>可将名称、时间、证明状态和材料一起移动到C3，再补充C3计分字段。</p></div>
          <button type="button" @click="moveToC3">移动到 C3</button>
        </div>
        <div v-else-if="catalogEvent?.classification === 'no_credit'" class="rule-notice warning-block">
          <div><strong>名单标记为目前不加综测，当前按0分草稿保留</strong><p>{{ catalogEvent.note || '本项不会写入表1、表2或最终ZIP，可删除，也可取消名单关联后按自定义项目继续核对。' }}</p></div>
          <div class="resolution-actions"><button class="secondary-action" type="button" @click="keepAsCustomScoredEntry">改为自定义项目</button><button class="danger-button" type="button" @click="removeEntry">删除草稿</button></div>
        </div>
        <section v-if="showB1Linking" class="b1-linking" data-problem-target="b1_resolution" aria-label="关联B1参与记录">
          <div class="b1-linking-heading"><strong>关联 B1 参与记录</strong><span>B2获奖通常同时具有B1参与分</span></div>

          <div v-if="explicitLinkedB1 && !showB1Choices" class="b1-linked-row">
            <div>
              <strong>B1-{{ linkedB1Index }} · {{ explicitLinkedB1.values.name || '未命名B1' }}</strong>
              <span>{{ explicitLinkedB1.values.date || '时间未填' }} · {{ explicitLinkedB1.values.contest_type || '类型未填' }} · {{ explicitLinkedB1.proofs.length }}份材料</span>
            </div>
            <span class="link-status">{{ selected.b1_resolution === 'create' ? '已同步创建' : '已关联' }}</span>
            <span class="b1-link-actions"><button class="text-action" type="button" @click="showB1Choices = true">更换</button><button class="text-action" type="button" @click="unlinkB1">解除关联</button></span>
          </div>

          <div v-else-if="selected.b1_resolution === 'previous_year' && !showB1Choices" class="b1-exception-row">
            <div><strong>参与分已在往年计入</strong><span>本学年只保留这条B2获奖记录。</span></div><button class="text-action" type="button" @click="reconsiderB1">重新选择</button>
          </div>
          <div v-else-if="selected.b1_resolution === 'keep' && !showB1Choices" class="b1-exception-row">
            <div><strong>暂不关联B1</strong><span>生成前仍会作为需要确认的例外保留。</span></div><button class="text-action" type="button" @click="reconsiderB1">重新选择</button>
          </div>

          <div v-else class="b1-link-choices">
            <p v-if="linkCandidates.length">找到 {{ linkCandidates.length }} 条可能对应的B1，请核对具体项目。</p>
            <p v-else>没有找到对应记录，可同时创建B1，名称、时间、类型和已有材料会自动带入。</p>
            <label v-if="linkOptions.length" class="b1-link-select">
              <span>选择已有B1</span>
              <select v-model="linkTarget">
                <option v-for="option in linkOptions" :key="option.entry.id" :value="option.entry.id">{{ option.recommended ? '推荐 · ' : '' }}{{ b1OptionLabel(option.entry) }}</option>
              </select>
              <button type="button" :disabled="!linkTarget" @click="linkExistingB1">关联并复用材料</button>
            </label>
            <div class="b1-create-row"><button type="button" @click="createB1">同时创建 B1</button><span>自动带入当前B2信息和已有证明材料</span></div>
            <details class="b1-exceptions"><summary>其他情况</summary><div><button class="secondary-action" type="button" @click="resolveB1('previous_year')">参与分已在往年计入</button><button class="secondary-action" type="button" @click="resolveB1('keep')">暂不关联B1</button></div></details>
          </div>

          <label v-if="explicitLinkedB1 && !showB1Choices" class="proof-reuse-toggle"><input v-model="selected.reuse_linked_b1_proofs" type="checkbox" @change="proofReuseChanged"><span>B1或B2新增材料时，自动复制到另一方</span></label>
        </section>

        <div data-problem-target="proofs"><ProofDropZone :project="project" :entry="selected" :directory="directory" @changed="proofChanged" @error="emit('error', $event)" /></div>
      </div>
    </div>
    <div v-if="showBlankB2Warning" class="dialog-backdrop" role="presentation" @click.self="showBlankB2Warning = false">
      <section class="blank-b2-dialog" role="dialog" aria-modal="true" aria-labelledby="blank-b2-title">
        <p class="section-kicker">新增空白 B2</p>
        <h3 id="blank-b2-title">先确认是否已有对应的 B1</h3>
        <p>B2 获奖通常也有一条 B1 参与记录。如果本学年已经填写对应 B1，建议通过关联方式创建，名称、时间和证明材料会自动带入。</p>
        <p class="blank-b2-exception">参与分已在往年计入等特殊情况，可以继续单独创建 B2，系统不会阻止。</p>
        <div class="blank-b2-actions">
          <button class="secondary-action" type="button" @click="confirmBlankB2">仍然单独创建 B2</button>
          <button v-if="b1StartEntries.length" type="button" @click="useLinkedB2Creation">改用关联创建</button>
          <button v-else type="button" @click="confirmBlankB2">继续创建</button>
        </div>
      </section>
    </div>
  </section>
</template>
