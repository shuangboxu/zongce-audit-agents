<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { CounselorDecisionInput } from '../types/counselor-audit-context'
import type { CounselorLoadedStudent } from '../types/counselor-audit'
import type { AssistantSchema, ProjectStudent } from '../types/assistant'

const props = defineProps<{
  student: CounselorLoadedStudent
  schema: AssistantSchema
  saving?: boolean
}>()

const emit = defineEmits<{ submit: [input: CounselorDecisionInput] }>()
const action = ref<'accept' | 'amend' | ''>('')
const draft = ref<ProjectStudent>({ term: '', name: '', student_id: '', grade: '', class_name: '', major: '', advisor: '' })
const heading = ref<HTMLElement | null>(null)
const decisionDock = ref<HTMLElement | null>(null)
const decisionDockHeight = ref(84)
let decisionDockObserver: ResizeObserver | null = null

const profileLabels: Array<[keyof ProjectStudent, string]> = [
  ['term', '统计学期'], ['name', '姓名'], ['student_id', '学号'], ['grade', '年级'],
  ['class_name', '行政班级'], ['major', '专业'], ['advisor', '辅导员'],
]
const requiredKeys = new Set<keyof ProjectStudent>(['term', 'name', 'student_id', 'grade', 'class_name', 'major'])
const sourceProfile = computed<ProjectStudent>(() => Object.fromEntries(profileLabels.map(([key]) => [
  key, String(props.student.revision.result.student?.[key] || ''),
])) as unknown as ProjectStudent)
const currentDecision = computed(() => [...props.student.adjudications].reverse().find((decision) => (
  decision.source_record_id === 'profile' && !['superseded', 'conflicted'].includes(decision.status)
)))
const profileRows = computed(() => profileLabels.map(([key, label]) => ({ key, label, value: sourceProfile.value[key] })))
const changedFields = computed(() => profileLabels.flatMap(([key, label]) => {
  const before = sourceProfile.value[key].trim()
  const after = draft.value[key].trim()
  return before === after ? [] : [{ field_key: key, label, before, after }]
}))
const currentPatches = computed(() => currentDecision.value?.action === 'amend' ? currentDecision.value.field_patches : [])
const validationMessage = computed(() => {
  if (!action.value) return '请选择基本信息审核结果。'
  if (action.value === 'amend') {
    const missing = profileLabels.find(([key]) => requiredKeys.has(key) && !draft.value[key].trim())
    if (missing) return `请填写${missing[1]}。`
    if (!/^\d{6,20}$/.test(draft.value.student_id.trim())) return '学号应为 6 至 20 位数字。'
    if (!changedFields.value.length) return '请至少修改一项基本信息。'
  }
  return ''
})

function effectiveProfile(): ProjectStudent {
  const result = { ...sourceProfile.value }
  if (currentDecision.value?.action === 'amend') {
    for (const patch of currentDecision.value.field_patches) {
      if (patch.field_key in result) result[patch.field_key as keyof ProjectStudent] = patch.after
    }
  }
  return result
}

function optionsFor(key: keyof ProjectStudent): string[] {
  if (props.schema.profile_fields?.[key]?.type !== 'select') return []
  const configured = props.schema.profile_fields?.[key]?.options || []
  const fromRules = key === 'class_name'
    ? props.schema.profile_rules?.class_names || []
    : key === 'advisor' ? props.schema.profile_rules?.advisors || [] : []
  return [...new Set([...configured, ...fromRules, sourceProfile.value[key], draft.value[key]].filter(Boolean))]
}

function profileFieldChanged(key: keyof ProjectStudent) {
  return sourceProfile.value[key].trim() !== draft.value[key].trim()
}

function applyClassRule() {
  const rule = props.schema.profile_rules?.items.find((item) => item.class_name === draft.value.class_name)
  if (rule?.advisor) draft.value.advisor = rule.advisor
}

function reset() {
  action.value = ''
  draft.value = effectiveProfile()
  void nextTick(() => heading.value?.focus())
}

function submit() {
  if (!action.value || validationMessage.value || props.saving) return
  emit('submit', {
    action: action.value,
    reason: '',
    ...(action.value === 'amend' ? { field_patches: changedFields.value } : {}),
  })
}

watch(() => [
  props.student.revision.revision_id,
  props.student.adjudications.map((decision) => `${decision.adjudication_id}:${decision.status}:${decision.updated_at}`).join('|'),
], reset, { immediate: true })

onMounted(() => {
  if (typeof ResizeObserver === 'undefined' || !decisionDock.value) return
  decisionDockObserver = new ResizeObserver(() => {
    decisionDockHeight.value = Math.ceil(decisionDock.value?.getBoundingClientRect().height || 84)
  })
  decisionDockObserver.observe(decisionDock.value)
})

onBeforeUnmount(() => decisionDockObserver?.disconnect())
</script>

<template>
  <section class="counselor-adjudication counselor-profile-adjudication" :style="{ '--counselor-decision-dock-height': `${decisionDockHeight}px` }">
    <div class="counselor-profile-scroll">
      <header ref="heading" tabindex="-1">
        <p>基本信息 · 审核第一项</p>
        <h1>{{ student.revision.result.student?.name || '姓名未识别' }}</h1>
        <span>信息有误时可由辅导员直接修正，提交后立即生效，不进入申诉。</span>
      </header>
      <section class="counselor-profile-fields" aria-label="学生基本信息">
        <h2>{{ action === 'amend' ? '修正基本信息' : '学生原始内容' }}</h2>
        <div v-if="currentPatches.length && action !== 'amend'" class="counselor-profile-current-changes"><strong>当前有效修正</strong><span v-for="patch in currentPatches" :key="patch.field_key">{{ patch.label }}：{{ patch.before || '未填写' }} → {{ patch.after || '未填写' }}</span></div>
        <div v-if="action === 'amend'" class="counselor-profile-edit-grid">
          <label v-for="row in profileRows" :key="row.key" :class="{ changed: profileFieldChanged(row.key) }">
            <span>{{ row.label }}<small v-if="profileFieldChanged(row.key)">原：{{ row.value || '未填写' }}</small></span>
            <select v-if="optionsFor(row.key).length" v-model="draft[row.key]" :aria-label="`修正${row.label}`" @change="row.key === 'class_name' && applyClassRule()"><option v-for="option in optionsFor(row.key)" :key="option" :value="option">{{ option }}</option></select>
            <input v-else v-model="draft[row.key]" type="text" :maxlength="schema.profile_fields?.[row.key]?.maximum_length || 100" :aria-label="`修正${row.label}`">
          </label>
        </div>
        <dl v-else><div v-for="row in profileRows" :key="row.key"><dt>{{ row.label }}</dt><dd :class="{ missing: !row.value }">{{ row.value || '未填写' }}</dd></div></dl>
      </section>
    </div>

    <footer ref="decisionDock" class="counselor-decision-dock counselor-profile-decision-dock">
      <div class="counselor-action-choice" role="radiogroup" aria-label="基本信息审核结果">
        <label><input v-model="action" type="radio" value="accept"><span>通过原信息</span></label>
        <label><input v-model="action" type="radio" value="amend"><span>辅导员直接修正</span></label>
      </div>
      <p v-if="validationMessage" class="counselor-decision-error">{{ validationMessage }}</p>
      <button class="counselor-submit-action" type="button" :aria-busy="saving" :disabled="Boolean(validationMessage) || saving" @click="submit">提交</button>
    </footer>
  </section>
</template>
