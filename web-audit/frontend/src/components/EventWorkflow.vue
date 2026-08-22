<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  finalizeRepairSession,
  getB1Participation,
  getC3Conversion,
  RequestError,
  searchRepairEvents,
  skipRepairEvents,
  undoRepairAction,
  updateEventConsistency,
  updateRepairEvent,
} from '../api/table2-api'
import type { B1Participation, C3Conversion, EventCatalogOption, EventLocation, RepairSession } from '../types/api'

const props = defineProps<{ session: RepairSession }>()
const emit = defineEmits<{
  update: [session: RepairSession]
  finalized: [session: RepairSession]
  cancel: []
}>()

const busy = ref(false)
const searching = ref(false)
const error = ref('')
const query = ref('')
const searchResults = ref<EventCatalogOption[]>([])
const searchAttempted = ref(false)
const selectedId = ref('')
const writeNames = ref<Record<string, string>>({})
const c3Plan = ref<C3Conversion | null>(null)
const c3Values = ref<Record<string, string>>({})
const b1Plan = ref<B1Participation | null>(null)
const b1Values = ref<Record<string, string>>({})
const participationAction = ref<'' | 'create_b1' | 'link_existing' | 'previous_year' | 'keep_missing'>('')
const participationMode = ref<'' | 'create_b1' | 'link_existing' | 'no_b1'>('')
const linkedB1Id = ref('')
const consistencyValue = ref('')
let searchTimer: ReturnType<typeof setTimeout> | undefined
const OTHER_EVENT_ID = '__other_event__'

const item = computed(() => props.session.event_workflow.current)
const consistency = computed(() => props.session.consistency.current)
const recordCounts = computed(() => {
  if (item.value?.record_counts) return item.value.record_counts
  const locations = item.value?.locations ?? []
  return {
    b1: locations.filter(location => location.section === 'B1实践创新参与').length,
    b2: locations.filter(location => location.section === 'B2创新成果').length,
    total: locations.length,
    allows_multiple: true,
  }
})
const hasMultipleScoringRecords = computed(() => recordCounts.value.b1 > 1 || recordCounts.value.b2 > 1)
function uniqueOptions(options: Array<EventCatalogOption | null | undefined>): EventCatalogOption[] {
  const seen = new Set<string>()
  const result: EventCatalogOption[] = []
  for (const option of options) {
    if (option && !seen.has(option.event_id)) {
      seen.add(option.event_id)
      result.push(option)
    }
  }
  return result
}
const suggestedCandidates = computed(() => uniqueOptions([item.value?.recommended, ...(item.value?.alternatives ?? [])]))
const visibleCandidates = computed(() => suggestedCandidates.value.slice(0, 3))
const selected = computed(() => uniqueOptions([...suggestedCandidates.value, ...searchResults.value]).find(option => option.event_id === selectedId.value) ?? null)
const otherSearchOpen = computed(() => selectedId.value === OTHER_EVENT_ID || searchResults.value.length > 0)
function originalLocationName(location: EventLocation): string {
  return location.original_title
    || location.preview.columns.find(column => column.target)?.value
    || item.value?.original_title
    || ''
}
function suggestedLocationName(location: EventLocation): string {
  const canonicalName = selected.value?.canonical_name ?? ''
  if (!canonicalName) return originalLocationName(location)
  if (location.preserve_original_name) return originalLocationName(location)
  const qualifier = location.name_qualifier?.trim()
  return qualifier && !canonicalName.includes(qualifier) ? `${canonicalName}（${qualifier}）` : canonicalName
}
function resetWriteNames() {
  writeNames.value = Object.fromEntries((item.value?.locations ?? []).map(location => [location.cell, suggestedLocationName(location)]))
}
function applyStandardNameToAll() {
  const canonicalName = selected.value?.canonical_name ?? ''
  writeNames.value = Object.fromEntries((item.value?.locations ?? []).map(location => [location.cell, canonicalName]))
}
function shortSection(section: string): string {
  if (section.startsWith('B1')) return 'B1'
  if (section.startsWith('B2')) return 'B2'
  return section
}
const primaryWriteName = computed(() => {
  const first = item.value?.locations[0]
  return first ? writeNames.value[first.cell] ?? '' : ''
})
const normalizationDisabled = computed(() => {
  if (busy.value || !selectedId.value || item.value?.locations.some(location => !writeNames.value[location.cell]?.trim())) return true
  if (item.value?.pairing_status !== 'b2_only' || selected.value?.classification !== 'b_event') return false
  if (!participationAction.value) return true
  if (participationAction.value === 'link_existing') return !linkedB1Id.value
  if (participationAction.value === 'create_b1') {
    return !b1Plan.value?.available || Boolean(b1Plan.value.fields?.some(field => !b1Values.value[field.key]?.trim()))
  }
  return false
})
const workflowProcessed = computed(() => {
  if (props.session.status === 'normalize_event_names') return props.session.event_workflow.counts.processed
  return props.session.consistency.counts.processed
})
const workflowTotal = computed(() => {
  if (props.session.status === 'normalize_event_names') return props.session.event_workflow.counts.total
  return props.session.consistency.counts.total
})
const progress = computed(() => workflowTotal.value ? Math.round(workflowProcessed.value / workflowTotal.value * 100) : 100)

function message(caught: unknown): string {
  return caught instanceof RequestError ? caught.body.message : '网络连接失败，请稍后重试。'
}

function classification(option: EventCatalogOption): string {
  if (option.classification === 'c3') return 'C3 文体活动'
  if (option.classification === 'no_credit') return '目前不加综测'
  return 'B 类赛事'
}

async function loadC3Plan() {
  if (!item.value || selected.value?.classification !== 'c3') {
    c3Plan.value = null
    c3Values.value = {}
    return
  }
  try {
    c3Plan.value = await getC3Conversion(props.session.session_id, item.value.event_item_id, selected.value.event_id)
    c3Values.value = Object.fromEntries((c3Plan.value.fields ?? []).map(field => [field.key, field.value]))
  } catch (caught) {
    error.value = message(caught)
  }
}

async function loadB1Plan() {
  if (
    !item.value
    || item.value.pairing_status !== 'b2_only'
    || selected.value?.classification !== 'b_event'
    || participationAction.value !== 'create_b1'
  ) {
    b1Plan.value = null
    b1Values.value = {}
    return
  }
  try {
    b1Plan.value = await getB1Participation(
      props.session.session_id,
      item.value.event_item_id,
      selected.value.event_id,
      primaryWriteName.value,
    )
    b1Values.value = Object.fromEntries((b1Plan.value.fields ?? []).map(field => [field.key, field.value]))
    b1Values.value.name = primaryWriteName.value
  } catch (caught) {
    error.value = message(caught)
  }
}

watch(
  () => item.value?.event_item_id,
  () => {
    query.value = item.value?.original_title ?? ''
    searchResults.value = []
    searchAttempted.value = false
    selectedId.value = item.value?.recommended?.event_id ?? ''
    writeNames.value = {}
    c3Plan.value = null
    b1Plan.value = null
    b1Values.value = {}
    participationMode.value = ''
    participationAction.value = ''
    linkedB1Id.value = ''
    error.value = ''
    resetWriteNames()
  },
  { immediate: true },
)
watch(selectedId, () => {
  if (selectedId.value !== OTHER_EVENT_ID && suggestedCandidates.value.some(option => option.event_id === selectedId.value)) {
    searchResults.value = []
    searchAttempted.value = false
  }
  resetWriteNames()
  participationMode.value = ''
  participationAction.value = ''
  linkedB1Id.value = ''
  void loadC3Plan()
}, { immediate: true })
watch(participationMode, mode => {
  if (mode === 'create_b1' || mode === 'link_existing') {
    participationAction.value = mode
  } else if (mode === 'no_b1') {
    if (participationAction.value !== 'previous_year' && participationAction.value !== 'keep_missing') participationAction.value = ''
  } else {
    participationAction.value = ''
  }
})
watch(participationAction, () => { void loadB1Plan() })
watch(primaryWriteName, value => {
  if (b1Plan.value?.available) b1Values.value.name = value
})
watch(
  () => consistency.value?.issue_id,
  () => { consistencyValue.value = consistency.value?.expected_values[0] ?? ''; error.value = '' },
  { immediate: true },
)

function scheduleSearch() {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => { void runSearch() }, 180)
}

async function runSearch() {
  if (!item.value) return
  searching.value = true
  error.value = ''
  try {
    searchResults.value = await searchRepairEvents(props.session.session_id, query.value)
    searchAttempted.value = true
  } catch (caught) {
    error.value = message(caught)
  } finally {
    searching.value = false
  }
}

async function decide(action: 'keep' | 'normalize' | 'move_to_c3' | 'delete' | 'separate') {
  if (!item.value) return
  busy.value = true
  error.value = ''
  try {
    emit('update', await updateRepairEvent(
      props.session.session_id,
      item.value.event_item_id,
      action,
      action === 'keep' ? undefined : selectedId.value,
      action === 'move_to_c3'
        ? c3Values.value
        : action === 'normalize' && participationAction.value === 'create_b1'
          ? b1Values.value
          : undefined,
      action === 'normalize' && selected.value?.classification === 'b_event' ? primaryWriteName.value : undefined,
      action === 'normalize' && item.value.pairing_status === 'b2_only' && selected.value?.classification === 'b_event'
        ? participationAction.value || undefined
        : undefined,
      action === 'normalize' && participationAction.value === 'link_existing' ? linkedB1Id.value : undefined,
      action === 'normalize' && selected.value?.classification === 'b_event' ? writeNames.value : undefined,
    ))
  } catch (caught) {
    error.value = message(caught)
  } finally {
    busy.value = false
  }
}

async function skipAll() {
  busy.value = true
  error.value = ''
  try { emit('update', await skipRepairEvents(props.session.session_id)) }
  catch (caught) { error.value = message(caught) }
  finally { busy.value = false }
}

async function check(action: 'set' | 'keep') {
  if (!consistency.value) return
  busy.value = true
  error.value = ''
  try {
    emit('update', await updateEventConsistency(
      props.session.session_id,
      consistency.value.issue_id,
      action,
      action === 'set' ? consistencyValue.value : undefined,
    ))
  } catch (caught) { error.value = message(caught) }
  finally { busy.value = false }
}

async function undo() {
  busy.value = true
  error.value = ''
  try { emit('update', await undoRepairAction(props.session.session_id)) }
  catch (caught) { error.value = message(caught) }
  finally { busy.value = false }
}

async function finalize() {
  busy.value = true
  error.value = ''
  try { emit('finalized', await finalizeRepairSession(props.session.session_id)) }
  catch (caught) { error.value = message(caught) }
  finally { busy.value = false }
}
</script>

<template>
  <section class="repair-workspace event-workspace" aria-labelledby="event-workflow-title">
    <ol class="workflow-steps" aria-label="处理进度">
      <li class="done">补漏填</li>
      <li :class="{ active: session.status === 'normalize_event_names', done: session.status !== 'normalize_event_names' }">规范赛事</li>
      <li :class="{ active: session.status === 'review_event_fields', done: session.status === 'ready_to_finalize' }">核对类型与级别</li>
      <li :class="{ active: session.status === 'ready_to_finalize' }">生成文件</li>
    </ol>

    <template v-if="session.status !== 'ready_to_finalize'">
      <div class="repair-heading">
        <h2 id="event-workflow-title">{{ session.status === 'normalize_event_names' ? '规范赛事' : '核对类型与级别' }}</h2>
        <p class="repair-count">{{ workflowProcessed }} / {{ workflowTotal }}</p>
      </div>
      <div class="progress-track" aria-hidden="true"><span :style="{ width: `${progress}%` }" /></div>
    </template>

    <Transition name="issue" mode="out-in">
      <article v-if="session.status === 'normalize_event_names' && item" :key="item.event_item_id" class="repair-issue">
        <div class="source-records">
          <div class="source-records-body">
            <div v-for="location in item.locations" :key="location.section + location.row" class="repair-table-wrap" tabindex="0" :aria-label="`${location.section} 原表1行预览`">
              <table class="repair-table">
                <thead><tr><th v-for="column in location.preview.columns" :key="column.column" :colspan="column.span ?? 1" :class="{ target: column.target }">{{ column.header }}</th></tr></thead>
                <tbody><tr><td v-for="column in location.preview.columns" :key="column.column" :colspan="column.span ?? 1" :class="{ target: column.target }">{{ column.value || '未填写' }}</td></tr></tbody>
              </table>
            </div>
          </div>
        </div>

        <aside v-if="item.pairing_status === 'possible_pair'" class="classification-notice related-records-note" role="note">
          <template v-if="hasMultipleScoringRecords">
            <strong>{{ recordCounts.b1 }} 条 B1、{{ recordCounts.b2 }} 条 B2 将分别保留</strong>
          </template>
          <template v-else>
            <strong>发现名称相近的 B1、B2 记录</strong>
          </template>
          <p>按同一赛事处理不会合并或删除记录。</p>
        </aside>

        <div class="event-choice">
          <p class="event-choice-label">选择标准赛事名称</p>
          <div id="event-options" class="event-options" role="listbox" aria-label="推荐赛事选项">
            <div v-for="(option, index) in visibleCandidates" :key="option.event_id" class="event-option-row" :class="{ selected: option.event_id === selectedId }">
              <label>
                <input v-model="selectedId" type="radio" name="event-option" :value="option.event_id" />
                <span><strong>{{ option.display_name }} <em v-if="index === 0" class="option-badge">推荐</em></strong><small>{{ classification(option) }}</small></span>
              </label>
              <button v-if="option.event_id === selectedId && option.classification === 'b_event'" class="fill-event-name" type="button" :disabled="busy" @click="applyStandardNameToAll">填入</button>
            </div>
            <label class="other-event-option" :class="{ selected: selectedId === OTHER_EVENT_ID }">
              <input v-model="selectedId" type="radio" name="event-option" :value="OTHER_EVENT_ID" />
              <span><strong>其他</strong><small>搜索完整名单</small></span>
            </label>
          </div>

          <section v-if="otherSearchOpen" class="event-search" aria-labelledby="event-search-label">
            <label id="event-search-label" for="event-search-input">搜索标准赛事名称</label>
            <div class="search-row">
              <input
                id="event-search-input"
                v-model="query"
                role="combobox"
                aria-controls="event-search-results"
                :aria-expanded="Boolean(searchResults.length)"
                autocomplete="off"
                @input="scheduleSearch"
                @keydown.enter.prevent="runSearch"
              />
              <button class="secondary" type="button" :disabled="searching" @click="runSearch">{{ searching ? '搜索中…' : '搜索' }}</button>
            </div>
            <div v-if="searchResults.length" id="event-search-results" class="event-options search-event-options" role="listbox" aria-label="赛事名单搜索结果">
              <div v-for="option in searchResults" :key="option.event_id" class="event-option-row" :class="{ selected: option.event_id === selectedId }">
                <label>
                  <input v-model="selectedId" type="radio" name="event-search-option" :value="option.event_id" />
                  <span><strong>{{ option.display_name }}</strong><small>{{ classification(option) }}</small></span>
                </label>
                <button v-if="option.event_id === selectedId && option.classification === 'b_event'" class="fill-event-name" type="button" :disabled="busy" @click="applyStandardNameToAll">填入</button>
              </div>
            </div>
            <p v-else-if="searchAttempted && !searching" class="event-search-empty">没有找到匹配项，可以换一个关键词继续搜索。</p>
          </section>

          <section v-if="selected?.classification === 'b_event'" class="event-write-names" aria-labelledby="event-write-names-title">
            <div class="write-names-heading">
              <h4 id="event-write-names-title">{{ item.locations.length > 1 ? '分别写回表 1' : '写回表 1 的名称' }}</h4>
              <div v-if="item.locations.length > 1" class="write-name-tools">
                <button class="secondary" type="button" :disabled="busy" @click="resetWriteNames">恢复建议</button>
                <button class="secondary" type="button" :disabled="busy" @click="applyStandardNameToAll">使用标准名称</button>
              </div>
            </div>
            <div class="write-name-list" :class="{ single: item.locations.length === 1 }">
              <label v-for="(location, index) in item.locations" :key="location.cell" class="write-name-row">
                <span v-if="item.locations.length > 1" class="write-name-location">{{ shortSection(location.section) }} 记录 {{ index + 1 }}</span>
                <span v-if="item.locations.length > 1" class="write-name-original" :title="originalLocationName(location)">{{ originalLocationName(location) }}</span>
                <span v-if="item.locations.length > 1" class="write-name-arrow" aria-hidden="true">→</span>
                <input
                  :id="index === 0 ? 'event-write-name-input' : `event-write-name-${location.cell}`"
                  v-model="writeNames[location.cell]"
                  maxlength="200"
                  autocomplete="off"
                  :aria-label="`${location.section} 第 ${location.row} 行写入名称`"
                />
              </label>
            </div>
          </section>
        </div>

        <section v-if="item.pairing_status === 'b2_only' && selected?.classification === 'b_event'" class="b1-participation" aria-labelledby="b1-participation-title">
          <h4 id="b1-participation-title">B2 未找到对应的 B1 参与记录</h4>
          <div class="participation-options">
            <label>
              <input v-model="participationMode" type="radio" value="create_b1" />
              <span><strong>补录 B1 <em class="option-badge">推荐</em></strong></span>
            </label>
            <label :class="{ disabled: !(item.b1_link_candidates?.length) }">
              <input v-model="participationMode" type="radio" value="link_existing" :disabled="!(item.b1_link_candidates?.length)" />
              <span><strong>关联已有 B1</strong><small v-if="!(item.b1_link_candidates?.length)">无可关联记录</small></span>
            </label>
            <label>
              <input v-model="participationMode" type="radio" value="no_b1" />
              <span><strong>不补录 B1</strong></span>
            </label>
          </div>

          <div v-if="participationMode === 'no_b1'" class="b1-no-record-reasons" role="group" aria-label="不补录 B1 的原因">
            <label><input v-model="participationAction" type="radio" value="previous_year" />参与分已在往年计入</label>
            <label><input v-model="participationAction" type="radio" value="keep_missing" />暂不处理</label>
          </div>

          <label v-if="participationAction === 'link_existing'" class="b1-link-select">
            <span>选择已有 B1 记录</span>
            <select v-model="linkedB1Id">
              <option value="" disabled hidden>请选择</option>
              <option v-for="candidate in item.b1_link_candidates" :key="candidate.event_item_id" :value="candidate.event_item_id">
                {{ candidate.title }}
              </option>
            </select>
          </label>

          <div v-if="participationAction === 'create_b1' && b1Plan" class="b1-fill-plan">
            <template v-if="b1Plan.available">
              <h5>补录 B1 内容</h5>
              <div class="conversion-fields">
                <label v-for="field in b1Plan.fields" :key="field.key">
                  <span>{{ field.label }}</span>
                  <select v-if="field.editor.type === 'select'" v-model="b1Values[field.key]" :disabled="busy || !field.editor.editable">
                    <option value="" disabled hidden>请选择</option>
                    <option v-for="option in field.editor.options" :key="option" :value="option">{{ option }}</option>
                  </select>
                  <input
                    v-else
                    v-model="b1Values[field.key]"
                    :type="field.editor.type === 'date' ? 'date' : field.editor.type === 'number' ? 'number' : 'text'"
                    :disabled="busy || !field.editor.editable || field.key === 'name'"
                  />
                </label>
              </div>
            </template>
            <p v-else class="status error">{{ b1Plan.reason }}</p>
          </div>
        </section>

        <aside v-if="selected?.classification === 'c3'" class="classification-notice warning" role="note">
          <strong>该项目在名单中计入 C3</strong>
          <p>建议移入 C3 文体活动。也可以只统一名称但仍留在 B 类，系统不会继续检查它的 B1/B2 字段。</p>
        </aside>
        <aside v-else-if="selected?.classification === 'no_credit'" class="classification-notice warning" role="note">
          <strong>该项目目前不加综测</strong>
          <p>可以从 B 类安全删除该项目的输入内容，或保留原表不变。</p>
        </aside>

        <section v-if="selected?.classification === 'c3' && c3Plan" class="c3-conversion" aria-labelledby="c3-conversion-title">
          <template v-if="c3Plan.available">
            <h4 id="c3-conversion-title">移入 C3 第 {{ c3Plan.target_row }} 行前请确认</h4>
            <p v-if="c3Plan.target_mode === 'existing'" class="editor-note">已找到同名 C3 行，将合并到该行并保留公式。</p>
            <div class="conversion-fields">
              <label v-for="field in c3Plan.fields" :key="field.key">
                <span>{{ field.label }} · {{ field.cell }}</span>
                <select v-if="field.editor.type === 'select'" v-model="c3Values[field.key]" :disabled="busy || !field.editor.editable">
                  <option value="" disabled hidden>请选择</option>
                  <option v-for="option in field.editor.options" :key="option" :value="option">{{ option }}</option>
                </select>
                <input
                  v-else
                  v-model="c3Values[field.key]"
                  :type="field.editor.type === 'date' ? 'date' : field.editor.type === 'number' ? 'number' : 'text'"
                  :disabled="busy || !field.editor.editable"
                />
              </label>
            </div>
          </template>
          <p v-else class="status error">{{ c3Plan.reason }}</p>
        </section>

        <p v-if="error" class="status error" role="alert">{{ error }}</p>
        <div class="workflow-actionbar">
          <details class="more-actions">
            <summary>更多操作</summary>
            <div>
              <button class="secondary" type="button" :disabled="busy" @click="emit('cancel')">返回上传</button>
              <button v-if="item.pairing_status === 'possible_pair'" class="secondary" type="button" :disabled="busy" @click="decide('separate')">分别规范名称</button>
              <button class="secondary" type="button" :disabled="busy" @click="skipAll">跳过全部规范化</button>
            </div>
          </details>
          <div class="workflow-main-actions">
            <button v-if="session.can_undo" class="secondary" type="button" :disabled="busy" @click="undo">返回上一步</button>
            <button class="secondary" type="button" :disabled="busy" @click="decide('keep')">保留原名</button>
            <button
              v-if="selected?.classification === 'c3'"
              class="secondary"
              type="button"
              :disabled="busy || !selectedId"
              @click="decide('normalize')"
            >
              留在 B 类
            </button>
            <button
              v-if="selected?.classification === 'c3'"
              type="button"
              :disabled="busy || !c3Plan?.available || c3Plan.fields?.some(field => !c3Values[field.key])"
              @click="decide('move_to_c3')"
            >
              确认移入 C3
            </button>
            <button
              v-else-if="selected?.classification === 'no_credit'"
              type="button"
              :disabled="busy || !selectedId"
              @click="decide('delete')"
            >
              从 B 类删除
            </button>
            <button v-else type="button" :disabled="normalizationDisabled" @click="decide('normalize')">确认并继续</button>
          </div>
        </div>
      </article>

      <article v-else-if="session.status === 'review_event_fields' && consistency" :key="consistency.issue_id" class="repair-issue">
        <header class="issue-context">
          <h3>{{ consistency.event_name }}</h3>
          <p>{{ consistency.field_label }}与名单不一致</p>
        </header>
        <div class="source-records">
          <div class="repair-table-wrap" tabindex="0" aria-label="原表1当前行预览">
            <table class="repair-table">
              <thead><tr><th v-for="column in consistency.preview.columns" :key="column.column" :colspan="column.span ?? 1" :class="{ target: column.target }">{{ column.header }}</th></tr></thead>
              <tbody><tr><td v-for="column in consistency.preview.columns" :key="column.column" :colspan="column.span ?? 1" :class="{ target: column.target }">{{ column.value || '未填写' }}</td></tr></tbody>
            </table>
          </div>
        </div>
        <div class="repair-editor">
          <label for="consistency-value">名单建议：{{ consistency.expected_labels.join(' 或 ') }}</label>
          <select id="consistency-value" v-model="consistencyValue">
            <option v-for="option in consistency.expected_values" :key="option" :value="option">{{ option }}</option>
          </select>
          <p>表 1 当前填写：{{ consistency.current_value || '未填写' }}</p>
        </div>
        <p v-if="error" class="status error" role="alert">{{ error }}</p>
        <div class="workflow-actionbar">
          <details class="more-actions">
            <summary>更多操作</summary>
            <div>
              <button class="secondary" type="button" :disabled="busy" @click="emit('cancel')">返回上传</button>
              <button class="secondary" type="button" :disabled="busy" @click="skipAll">跳过剩余核对</button>
            </div>
          </details>
          <div class="workflow-main-actions">
            <button v-if="session.can_undo" class="secondary" type="button" :disabled="busy" @click="undo">返回上一步</button>
            <button class="secondary" type="button" :disabled="busy" @click="check('keep')">保持原填写</button>
            <button type="button" :disabled="busy || !consistencyValue" @click="check('set')">修改并继续</button>
          </div>
        </div>
      </article>

      <section v-else-if="session.status === 'ready_to_finalize'" class="repair-finish">
        <p class="eyebrow">校对完成</p>
        <h2 id="event-workflow-title">可以生成最终文件</h2>
        <p>系统将重新计算表 1 公式，再据此生成表 2。请下载后自行核对最终结果。</p>
        <p v-if="error" class="status error" role="alert">{{ error }}</p>
        <div class="repair-actions">
          <button class="secondary" type="button" :disabled="busy" @click="emit('cancel')">返回上传</button>
          <span />
          <button v-if="session.can_undo" class="secondary" type="button" :disabled="busy" @click="undo">返回上一步</button>
          <button type="button" :disabled="busy" @click="finalize">{{ busy ? '正在重新计算…' : '生成最终文件' }}</button>
        </div>
      </section>
    </Transition>
  </section>
</template>
