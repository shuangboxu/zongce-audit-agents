<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { catalogFieldAdvice, type CatalogFieldAdvice } from '../services/audit-catalog-guidance'
import { applyCounselorAdjudications, auditItemScore } from '../services/counselor-adjudication'
import type { AssistantSchema, AuditItem, CategoryKey } from '../types/assistant'
import type { CounselorDecisionInput } from '../types/counselor-audit-context'
import type { CounselorAdjudication, CounselorEffectiveResult, CounselorLoadedStudent } from '../types/counselor-audit'

const props = defineProps<{
  student: CounselorLoadedStudent
  item: AuditItem
  schema: AssistantSchema
  effective: CounselorEffectiveResult
  resolveProof: (student: CounselorLoadedStudent, path: string) => Promise<File>
  saving?: boolean
}>()

const emit = defineEmits<{ submit: [input: CounselorDecisionInput] }>()
const action = ref<CounselorDecisionInput['action'] | ''>('')
const reason = ref('')
const appealPolicy = ref<'allowed' | 'denied' | ''>('allowed')
const targetCategory = ref<CategoryKey>(props.item.category_key)
const draftValues = ref<Record<string, string>>({})
const previewUrl = ref('')
const previewName = ref('')
const previewError = ref('')
const heading = ref<HTMLElement | null>(null)
const decisionDock = ref<HTMLElement | null>(null)
const decisionDockHeight = ref(84)
let decisionDockObserver: ResizeObserver | null = null

const category = computed(() => props.schema.categories.find((entry) => entry.key === targetCategory.value) || props.schema.categories[0])
const currentDecision = computed(() => props.student.adjudications.reduce<(typeof props.student.adjudications)[number] | null>((latest, decision) => {
  if (decision.source_record_id !== props.item.record_id || ['superseded', 'conflicted'].includes(decision.status)) return latest
  if (!latest || latest.updated_at.localeCompare(decision.updated_at) <= 0) return decision
  return latest
}, null))
const proofNames = computed(() => props.item.proof_files || [])
const imagePattern = /\.(?:jpe?g|png|webp|gif|bmp)$/i
const scoreBefore = computed(() => props.effective.original_item_scores[props.item.record_id] || 0)
const previewItem = computed<AuditItem>(() => ({
  ...props.item,
  category_key: targetCategory.value,
  category: category.value?.short_label || targetCategory.value.toUpperCase(),
  category_label: category.value?.label || props.item.category_label,
  fields: (category.value?.fields || []).map((field) => ({ key: field.key, label: field.label, value: draftValues.value[field.key] || '' })),
}))
const scoreAfter = computed(() => {
  if (action.value === 'exclude') return 0
  if (action.value !== 'amend') return scoreBefore.value
  try { return auditItemScore(props.schema, previewItem.value) } catch { return 0 }
})
const scoreDelta = computed(() => Math.round((scoreAfter.value - scoreBefore.value) * 100) / 100)
const catalogReviewAdvices = computed<Array<{ fieldLabel: string } & CatalogFieldAdvice>>(() => props.item.fields.flatMap((field) => {
  const advice = catalogFieldAdvice(props.item, field.key)
  return advice && advice.kind !== 'matching' ? [{ fieldLabel: field.label, ...advice }] : []
}))
const patches = computed(() => (category.value?.fields || []).flatMap((field) => {
  const before = props.item.fields.find((entry) => entry.key === field.key)?.value || ''
  const after = draftValues.value[field.key] || ''
  return before === after ? [] : [{ field_key: field.key, label: field.label, before, after }]
}))
const projectedTotals = computed(() => {
  if (!action.value) return { b: props.effective.b_total, c: props.effective.c_total }
  const draftDecision: CounselorAdjudication = {
    schema_version: 1,
    adjudication_id: '__preview__',
    command_id: '__preview__',
    student_key: props.student.state.student_key,
    source_revision_id: props.student.revision.revision_id,
    source_record_id: props.item.record_id,
    source_record_hash: '__preview__',
    action: action.value,
    field_patches: action.value === 'amend' ? patches.value : [],
    ...(action.value === 'amend' && targetCategory.value !== props.item.category_key ? { target_category_key: targetCategory.value } : {}),
    reason: reason.value,
    ...(action.value === 'accept' ? {} : { appeal_policy: appealPolicy.value || 'allowed' }),
    status: 'final',
    created_at: '9999-12-31T23:59:59.999Z',
    updated_at: '9999-12-31T23:59:59.999Z',
    actor_id: 'preview',
    actor_role: 'counselor',
    visibility: 'student',
  }
  const preview = applyCounselorAdjudications(
    props.student.revision.result,
    props.schema,
    [...props.student.adjudications, draftDecision],
  )
  return { b: preview.b_total, c: preview.c_total }
})
const validationMessage = computed(() => {
  if (!action.value) return '请先选择一种认定方式。'
  if (action.value === 'amend' && !patches.value.length && targetCategory.value === props.item.category_key) return '请至少修改一个字段或类别。'
  if (action.value !== 'accept' && !appealPolicy.value) return '请明确是否允许学生申诉。'
  if (action.value === 'return_for_appeal' && appealPolicy.value !== 'allowed') return '退回学生修改必须选择允许申诉。'
  return ''
})

function optionValue(option: string | { value: string }): string {
  return typeof option === 'string' ? option : option.value
}

function reset() {
  const decision = currentDecision.value
  action.value = decision?.action || ''
  reason.value = decision?.reason || ''
  appealPolicy.value = decision?.appeal_policy || 'allowed'
  targetCategory.value = decision?.target_category_key || props.item.category_key
  const savedPatches = new Map((decision?.action === 'amend' ? decision.field_patches : []).map((patch) => [patch.field_key, patch.after]))
  const target = props.schema.categories.find((entry) => entry.key === targetCategory.value)
  draftValues.value = Object.fromEntries((target?.fields || props.item.fields).map((field) => [
    field.key,
    savedPatches.get(field.key) ?? props.item.fields.find((source) => source.key === field.key)?.value ?? '',
  ]))
  void nextTick(() => heading.value?.focus())
}

function closePreview() {
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = ''
  previewName.value = ''
}

async function openProof(name: string) {
  closePreview()
  previewError.value = ''
  try {
    const file = await props.resolveProof(props.student, name)
    previewUrl.value = URL.createObjectURL(file)
    previewName.value = name
  } catch (problem) {
    previewError.value = problem instanceof Error ? problem.message : '证明材料无法打开。'
  }
}

function submit() {
  if (validationMessage.value || props.saving) return
  emit('submit', {
    action: action.value as CounselorDecisionInput['action'],
    reason: reason.value,
    ...(action.value === 'accept' ? {} : { appeal_policy: appealPolicy.value as 'allowed' | 'denied' }),
    ...(action.value === 'amend' ? {
      field_patches: patches.value,
      ...(targetCategory.value !== props.item.category_key ? { target_category_key: targetCategory.value } : {}),
    } : {}),
  })
}

watch(() => [props.item.record_id, currentDecision.value?.adjudication_id || '', currentDecision.value?.updated_at || ''], () => {
  closePreview()
  reset()
  const preferred = proofNames.value.find((name) => imagePattern.test(name)) || proofNames.value[0]
  if (preferred) void openProof(preferred)
}, { immediate: true })

watch(action, (value) => {
  if (value === 'return_for_appeal') appealPolicy.value = 'allowed'
  else if (value !== 'accept' && !appealPolicy.value) appealPolicy.value = 'allowed'
})

// 操作项切换后底栏高度会变化，实时为审核内容保留空间，避免固定栏遮挡最后一段材料。
onMounted(() => {
  if (typeof ResizeObserver === 'undefined' || !decisionDock.value) return
  decisionDockObserver = new ResizeObserver(() => {
    decisionDockHeight.value = Math.ceil(decisionDock.value?.getBoundingClientRect().height || 84)
  })
  decisionDockObserver.observe(decisionDock.value)
})

onBeforeUnmount(() => {
  decisionDockObserver?.disconnect()
  closePreview()
})
</script>

<template>
  <section class="counselor-adjudication" :style="{ '--counselor-decision-dock-height': `${decisionDockHeight}px` }">
    <div class="counselor-record-scroll">
      <section class="counselor-record-detail">
        <header ref="heading" tabindex="-1">
          <p>{{ item.category }} · 第 {{ item.index }} 项</p>
          <h1>{{ item.fields.find((field) => ['name', 'activity', 'organization'].includes(field.key))?.value || item.category_label }}</h1>
          <span>原始 {{ scoreBefore }} 分</span>
        </header>
        <div class="counselor-comparison">
          <section>
            <h2>学生原记录</h2>
            <dl><div v-for="field in item.fields" :key="field.key"><dt>{{ field.label }}</dt><dd>{{ field.value || '未填写' }}</dd></div></dl>
          </section>
          <section :class="{ editing: action === 'amend' }">
            <h2>辅导员认定</h2>
            <label v-if="action === 'amend'" class="counselor-field"><span>计分类别</span><select v-model="targetCategory"><option v-for="entry in schema.categories" :key="entry.key" :value="entry.key">{{ entry.short_label }} · {{ entry.label }}</option></select></label>
            <template v-if="action === 'amend'">
              <label v-for="field in category?.fields" :key="field.key" class="counselor-field"><span>{{ field.label }}</span>
                <select v-if="field.options?.length" v-model="draftValues[field.key]"><option value="">请选择</option><option v-for="option in field.options" :key="optionValue(option)" :value="optionValue(option)">{{ optionValue(option) }}</option></select>
                <input v-else v-model="draftValues[field.key]" :type="field.type === 'month' ? 'month' : field.type === 'number' ? 'number' : 'text'">
              </label>
              <p class="counselor-effective-note amend">将按以上修改后的字段重新计算并认定成绩。</p>
            </template>
            <p v-else :class="['counselor-effective-note', action || 'unselected']">{{ action === 'exclude' ? '本条保留在历史中，但不计入最终成绩。' : action === 'return_for_appeal' ? '暂不形成最终值，等待学生提交新版本。' : action === 'accept' ? '已按学生提交的原字段和原分数认定。' : '请先在页面底部选择一种认定方式。' }}</p>
            <div v-if="action === 'amend' || action === 'exclude'" :class="['counselor-score-change', action]"><span>单项分数</span><strong>{{ scoreBefore }} → {{ scoreAfter }}</strong><em v-if="scoreDelta !== 0" :class="{ negative: scoreDelta < 0, positive: scoreDelta > 0 }">{{ scoreDelta > 0 ? '+' : '' }}{{ scoreDelta }}</em><span>B / C 类总分预览</span><strong>{{ projectedTotals.b }} / {{ projectedTotals.c }}</strong></div>
          </section>
        </div>
        <aside v-if="catalogReviewAdvices.length" class="counselor-catalog-alert" role="alert">
          <strong>赛事名单提示，请重点核对</strong>
          <p v-for="advice in catalogReviewAdvices" :key="`${advice.fieldLabel}-${advice.suggestion}`" :class="advice.kind"><b>{{ advice.fieldLabel }}</b><span>{{ advice.suggestion }}</span><small v-if="advice.note">名单备注：{{ advice.note }}</small></p>
        </aside>
      </section>

      <aside class="counselor-proof-pane">
        <header><h2>证明材料</h2><span>{{ proofNames.length }} 份</span></header>
        <p v-if="!proofNames.length" class="audit-empty">没有找到对应材料。</p>
        <div v-else class="counselor-proof-tabs"><button v-for="name in proofNames" :key="name" type="button" :class="{ active: previewName === name }" @click="openProof(name)">{{ name.replace('证明材料/', '') }}</button></div>
        <p v-if="previewError" class="inline-warning">{{ previewError }}</p>
        <div v-if="previewUrl" class="counselor-proof-preview"><img v-if="imagePattern.test(previewName)" :src="previewUrl" alt="证明材料"><iframe v-else-if="previewName.toLowerCase().endsWith('.pdf')" :src="previewUrl" title="PDF证明材料"></iframe><a v-else :href="previewUrl" :download="previewName">下载查看此材料</a></div>
      </aside>
    </div>

    <footer ref="decisionDock" class="counselor-decision-dock">
      <div class="counselor-action-choice" role="radiogroup" aria-label="裁决动作">
        <label><input v-model="action" type="radio" value="accept"><span>通过原记录</span></label>
        <label><input v-model="action" type="radio" value="amend"><span>修改后认定</span></label>
        <label><input v-model="action" type="radio" value="exclude"><span>排除计分</span></label>
        <label><input v-model="action" type="radio" value="return_for_appeal"><span>退回学生修改</span></label>
      </div>
      <label v-if="action !== 'accept'" class="counselor-reason"><span>审核原因（选填）</span><input v-model="reason" placeholder="可填写学生可见的中文原因"></label>
      <fieldset v-if="action !== 'accept'" class="counselor-appeal-policy"><legend>学生是否可以申诉</legend><label><input v-model="appealPolicy" type="radio" value="allowed" :disabled="action === 'return_for_appeal'">允许申诉</label><label><input v-model="appealPolicy" type="radio" value="denied" :disabled="action === 'return_for_appeal'">不允许申诉</label></fieldset>
      <p v-if="validationMessage" class="counselor-decision-error">{{ validationMessage }}</p>
      <button class="counselor-submit-action" type="button" :aria-busy="saving" :disabled="Boolean(validationMessage) || saving" @click="submit">提交</button>
    </footer>
  </section>
</template>
