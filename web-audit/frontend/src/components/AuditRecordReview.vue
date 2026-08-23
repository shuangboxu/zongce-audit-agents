<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { AuditReviewTarget, RecordAuditDecision } from '../types/audit-workspace'

const props = defineProps<{
  target: AuditReviewTarget
  relatedTargets?: AuditReviewTarget[]
  decision?: RecordAuditDecision
  decisions?: Record<string, RecordAuditDecision>
  revisionId: string
  fileFingerprints?: Record<string, string>
  resolveProof: (name: string, previous: boolean) => Promise<File>
}>()

const emit = defineEmits<{
  decide: [decision: RecordAuditDecision]
  decideGroup: [entries: Array<{ targetId: string; decision: RecordAuditDecision }>]
}>()

const note = ref('')
const rejecting = ref(false)
const rejectingTargetId = ref('')
const error = ref('')
const previewUrl = ref('')
const previewName = ref('')
const scrollArea = ref<HTMLElement | null>(null)
let previewRequest = 0
const imageProofPattern = /\.(?:jpe?g|png|webp|gif|bmp)$/i

const profileLabels: Record<string, string> = {
  term: '统计学期',
  name: '姓名',
  student_id: '学号',
  grade: '年级',
  class_name: '行政班级',
  major: '专业',
  advisor: '辅导员',
}

const groupTargets = computed(() => props.relatedTargets?.length ? props.relatedTargets : [props.target])
const linkedGroup = computed(() => groupTargets.value.length > 1)
const displayedItem = computed(() => props.target.item || props.target.previous_item)
const proofEntries = computed(() => {
  const entries = new Map<string, { key: string; name: string; labels: string[] }>()
  for (const target of groupTargets.value) {
    for (const name of (target.item || target.previous_item)?.proof_files || []) {
      const key = props.fileFingerprints?.[name] || name
      const current = entries.get(key) || { key, name, labels: [] }
      if (!current.labels.includes(target.label)) current.labels.push(target.label)
      entries.set(key, current)
    }
  }
  return [...entries.values()]
})
const previousProofNames = computed(() => [...new Set(groupTargets.value.flatMap((target) => target.change?.proof_removed || []))])
const decisionLabel = computed(() => ({ pending: '待审核', approved: '已通过', rejected: '已驳回' }[props.decision?.status || 'pending']))

type CatalogLevelAdviceKind = 'mismatch' | 'matching' | 'proof' | 'unspecified' | 'unavailable'
interface CatalogLevelAdvice {
  kind: CatalogLevelAdviceKind
  note: string
  suggestion: string
}

function displayedItemFor(target: AuditReviewTarget) {
  return target.item || target.previous_item
}

function decisionFor(target: AuditReviewTarget): RecordAuditDecision | undefined {
  return props.decisions?.[target.id] || (target.id === props.target.id ? props.decision : undefined)
}

function decisionText(target: AuditReviewTarget): string {
  return { pending: '待审核', approved: '已通过', rejected: '已驳回' }[decisionFor(target)?.status || 'pending']
}

function isEventNameField(target: AuditReviewTarget, fieldKey: string): boolean {
  return fieldKey === 'name' && Boolean(displayedItemFor(target)?.event_reference)
}

function fieldLabel(target: AuditReviewTarget, field: { key: string; label: string }): string {
  return isEventNameField(target, field.key) ? '对应名单赛事' : field.label
}

function fieldValue(target: AuditReviewTarget, field: { key: string; value: string }): string {
  return isEventNameField(target, field.key)
    ? displayedItemFor(target)?.event_reference?.catalog_event_name || '未记录'
    : field.value || '未填写'
}

function fieldChanged(target: AuditReviewTarget, fieldKey: string): boolean {
  if (isEventNameField(target, fieldKey)) {
    const previous = target.change?.previous_item?.event_reference?.catalog_event_name
    return previous !== undefined && previous !== displayedItemFor(target)?.event_reference?.catalog_event_name
  }
  return Boolean(target.change?.changed_fields.includes(fieldKey))
}

function previousFieldValue(target: AuditReviewTarget, fieldKey: string): string | undefined {
  if (isEventNameField(target, fieldKey)) return target.change?.previous_item?.event_reference?.catalog_event_name
  return target.change?.previous_item?.fields.find((field) => field.key === fieldKey)?.value
}

function canonicalLevel(value: string): string {
  return value.trim() === '校级' ? '学校级' : value.trim()
}

function catalogLevelAdvice(target: AuditReviewTarget, fieldKey: string): CatalogLevelAdvice | null {
  const item = displayedItemFor(target)
  const reference = item?.event_reference
  if (fieldKey !== 'level' || item?.category_key !== 'b2' || !reference) return null
  if (reference.status !== 'matched') {
    return { kind: 'unavailable', note: '', suggestion: '当前记录未关联名单赛事，无法自动校验级别。' }
  }
  const current = item.fields.find((field) => field.key === 'level')?.value || '未填写'
  if (reference.level_policy === 'explicit' && reference.expected_b2_level) {
    const matching = canonicalLevel(current) === canonicalLevel(reference.expected_b2_level)
    return {
      kind: matching ? 'matching' : 'mismatch',
      note: reference.catalog_note || '',
      suggestion: matching
        ? `当前填写“${current}”，与名单建议一致。`
        : `表中填写“${current}”，名单建议“${reference.expected_b2_level}”，请重点核对。`,
    }
  }
  if (reference.level_policy === 'proof_required') {
    return {
      kind: 'proof', note: reference.catalog_note || '',
      suggestion: '请以右侧奖状或证明材料中的实际级别为准。',
    }
  }
  if (reference.level_policy === 'unknown') {
    return {
      kind: 'unspecified', note: reference.catalog_note || '',
      suggestion: '名单未规定固定级别，请人工核对右侧证明材料。',
    }
  }
  return null
}

function isImageProof(name: string): boolean {
  return imageProofPattern.test(name)
}

function closePreview() {
  previewRequest += 1
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = ''
  previewName.value = ''
}

async function openProof(name: string, previous = false) {
  closePreview()
  const request = previewRequest
  try {
    const file = await props.resolveProof(name, previous)
    if (request !== previewRequest) return
    previewUrl.value = URL.createObjectURL(file)
    previewName.value = name
  } catch (problem) {
    error.value = problem instanceof Error ? problem.message : '证明材料无法读取。'
  }
}

function approve() {
  rejecting.value = false
  error.value = ''
  emit('decide', { status: 'approved', note: '', revision_id: props.revisionId, reviewed_at: new Date().toISOString() })
}

function groupedDecision(targetId: string, status: RecordAuditDecision['status'], decisionNote = '') {
  emit('decideGroup', [{
    targetId,
    decision: {
      status, note: decisionNote, revision_id: props.revisionId,
      ...(status === 'pending' ? {} : { reviewed_at: new Date().toISOString() }),
    },
  }])
  rejectingTargetId.value = ''
  note.value = ''
  error.value = ''
}

function approveGroup() {
  const remaining = groupTargets.value.filter((target) => decisionFor(target)?.status !== 'approved')
  const targets = remaining.length ? remaining : groupTargets.value
  emit('decideGroup', targets.map((target) => ({
    targetId: target.id,
    decision: { status: 'approved', note: '', revision_id: props.revisionId, reviewed_at: new Date().toISOString() },
  })))
  rejectingTargetId.value = ''
  note.value = ''
  error.value = ''
}

function openGroupedReject(targetId: string) {
  rejectingTargetId.value = rejectingTargetId.value === targetId ? '' : targetId
  note.value = ''
}

function rejectGrouped() {
  if (rejectingTargetId.value) groupedDecision(rejectingTargetId.value, 'rejected', note.value.trim())
}

function pending() {
  rejecting.value = false
  error.value = ''
  emit('decide', { status: 'pending', note: '', revision_id: props.revisionId })
}

function reject() {
  emit('decide', {
    status: 'rejected', note: note.value.trim(),
    revision_id: props.revisionId, reviewed_at: new Date().toISOString(),
  })
  rejecting.value = false
  error.value = ''
}

watch(() => groupTargets.value.map((target) => target.id).join('|'), () => {
  if (scrollArea.value) scrollArea.value.scrollTop = 0
  closePreview()
  rejecting.value = false
  rejectingTargetId.value = ''
  note.value = ''
  error.value = ''
  const preferred = proofEntries.value.find((entry) => isImageProof(entry.name)) || proofEntries.value[0]
  if (preferred) void openProof(preferred.name, props.target.kind === 'removed')
}, { immediate: true })
onBeforeUnmount(closePreview)
</script>

<template>
  <section class="audit-record-review">
    <div ref="scrollArea" class="audit-record-scroll">
      <header class="audit-record-heading">
        <div><span>{{ linkedGroup ? groupTargets.map((item) => item.label).join(' + ') : target.label }}</span><h3 v-if="!displayedItem?.event_reference">{{ target.title }}</h3></div>
        <span v-if="!linkedGroup" :class="['record-decision-status', decision?.status || 'pending']">{{ decisionLabel }}</span>
        <span v-else class="record-decision-status linked">联合审核 · {{ groupTargets.length }} 条记录</span>
      </header>

      <p v-if="decision?.revision_state === 'addressed'" class="audit-change-note success">原驳回内容已发生修改，请重新核对。</p>
      <p v-else-if="decision?.revision_state === 'unaddressed'" class="audit-change-note warning">学生修改了其他内容，但原驳回位置没有变化。</p>
      <p v-else-if="target.change" class="audit-change-note">{{ target.change.summary }}</p>

      <section v-if="target.kind === 'profile'" class="audit-field-section">
        <h4>基本信息</h4>
        <dl class="audit-profile-list">
          <div v-for="(value, key) in target.student" :key="key"><dt>{{ profileLabels[String(key)] || key }}</dt><dd>{{ value || '未填写' }}</dd></div>
        </dl>
      </section>

      <section v-else-if="target.kind === 'system'" class="audit-system-section">
        <h4>自动检查</h4>
        <ul><li v-for="issue in target.issues" :key="issue">{{ issue }}</li></ul>
        <p>自动检查仅辅助定位问题，仍需人工确认。</p>
      </section>

      <template v-else-if="displayedItem">
        <section v-if="displayedItem.event_reference && !linkedGroup" class="audit-event-reference">
          <div class="event-written-name"><dt>表中填写名称</dt><dd>{{ displayedItem.event_reference.written_name || '未填写' }}</dd></div>
        </section>

        <div class="audit-record-columns">
          <section class="audit-field-section">
            <h4>{{ linkedGroup ? 'B1 与关联 B2 记录' : target.kind === 'removed' ? '上一版本记录' : '表1记录' }}</h4>
            <article v-for="recordTarget in groupTargets" :key="recordTarget.id" :class="['audit-linked-record', { grouped: linkedGroup }]">
              <header v-if="linkedGroup">
                <div><span>{{ recordTarget.label }}</span><strong v-if="!displayedItemFor(recordTarget)?.event_reference">{{ recordTarget.title }}</strong></div>
                <span :class="['record-decision-status', decisionFor(recordTarget)?.status || 'pending']">{{ decisionText(recordTarget) }}</span>
              </header>
              <section v-if="linkedGroup && displayedItemFor(recordTarget)?.event_reference" class="audit-event-reference compact">
                <div class="event-written-name"><dt>表中填写名称</dt><dd>{{ displayedItemFor(recordTarget)?.event_reference?.written_name || '未填写' }}</dd></div>
              </section>
              <table>
                <tbody>
                  <tr v-for="field in displayedItemFor(recordTarget)?.fields || []" :key="field.key" :class="{ changed: fieldChanged(recordTarget, field.key), 'catalog-event-row': isEventNameField(recordTarget, field.key) }">
                    <th>{{ fieldLabel(recordTarget, field) }}</th>
                    <td><del v-if="fieldChanged(recordTarget, field.key) && previousFieldValue(recordTarget, field.key) !== undefined">{{ previousFieldValue(recordTarget, field.key) || '未填写' }}</del><span>{{ fieldValue(recordTarget, field) }}</span><div v-if="catalogLevelAdvice(recordTarget, field.key)" :class="['catalog-level-advice', catalogLevelAdvice(recordTarget, field.key)?.kind]"><p v-if="catalogLevelAdvice(recordTarget, field.key)?.note"><b>名单备注</b><span>{{ catalogLevelAdvice(recordTarget, field.key)?.note }}</span></p><p><b>审核建议</b><span>{{ catalogLevelAdvice(recordTarget, field.key)?.suggestion }}</span></p></div></td>
                  </tr>
                </tbody>
              </table>
            </article>
          </section>

          <section class="audit-proof-section">
            <h4>证明材料 <small v-if="linkedGroup">已合并相同文件</small></h4>
            <p v-if="!proofEntries.length" class="inline-warning">没有找到对应材料。</p>
            <div class="audit-proof-list"><button v-for="entry in proofEntries" :key="entry.key" type="button" :class="{ active: previewName === entry.name }" @click="openProof(entry.name, target.kind === 'removed')"><span>{{ entry.name.replace('证明材料/', '') }}</span><small v-if="linkedGroup">{{ entry.labels.length > 1 ? entry.labels.join(' / ') + ' 共用' : '仅 ' + entry.labels[0] }}</small></button></div>
            <div v-if="previousProofNames.length" class="previous-proofs"><span>上一版本已移除</span><button v-for="name in previousProofNames" :key="name" type="button" @click="openProof(name, true)">{{ name.replace('证明材料/', '') }}</button></div>
            <div v-if="previewUrl" class="audit-preview"><header><span>{{ previewName }}</span><button type="button" @click="closePreview">关闭预览</button></header><img v-if="isImageProof(previewName)" :src="previewUrl" alt="证明材料"><iframe v-else-if="previewName.toLowerCase().endsWith('.pdf')" :src="previewUrl" title="PDF证明材料"></iframe><a v-else :href="previewUrl" download>下载查看</a></div>
          </section>
        </div>
      </template>
    </div>

    <section class="audit-decision-panel">
      <p v-if="!linkedGroup && decision?.status === 'rejected' && decision.note" class="audit-existing-reason">上次理由：{{ decision.note }}</p>
      <p v-if="error" class="inline-error" role="alert">{{ error }}</p>
      <div v-if="linkedGroup" class="audit-linked-decisions">
        <article v-for="recordTarget in groupTargets" :key="recordTarget.id">
          <div><span>{{ recordTarget.label }}</span><strong>{{ recordTarget.title }}</strong><small v-if="decisionFor(recordTarget)?.status === 'rejected' && decisionFor(recordTarget)?.note">上次理由：{{ decisionFor(recordTarget)?.note }}</small></div>
          <span :class="['target-decision', decisionFor(recordTarget)?.status || 'pending']">{{ decisionText(recordTarget) }}</span>
          <button class="approve-action row-action" type="button" @click="groupedDecision(recordTarget.id, 'approved')">通过</button>
          <button class="secondary-action reject-action row-action" type="button" @click="openGroupedReject(recordTarget.id)">驳回</button>
          <button class="text-button pending-action" type="button" @click="groupedDecision(recordTarget.id, 'pending')">待审核</button>
        </article>
      </div>
      <div v-if="linkedGroup && rejectingTargetId" class="audit-reject-form">
        <label class="audit-reject-note"><span>退回 {{ groupTargets.find((item) => item.id === rejectingTargetId)?.label }}（选填）</span><textarea v-model="note" rows="3" placeholder="可选：填写需要修改的内容"></textarea></label>
        <button class="reject-confirm-action" type="button" @click="rejectGrouped">确认驳回</button>
      </div>
      <div v-else-if="!linkedGroup && rejecting" class="audit-reject-form">
        <label class="audit-reject-note"><span>退回理由（选填）</span><textarea v-model="note" rows="3" placeholder="可选：填写需要修改的内容"></textarea></label>
        <button class="reject-confirm-action" type="button" @click="reject">确认驳回</button>
      </div>
      <div v-if="linkedGroup" class="audit-decision-actions">
        <button class="approve-action" type="button" @click="approveGroup">全部通过并进入下一组</button>
        <span>{{ groupTargets.filter((item) => decisionFor(item)?.status === 'approved').length }} / {{ groupTargets.length }} 条已通过</span>
      </div>
      <div v-else class="audit-decision-actions">
        <button class="approve-action" type="button" @click="approve">通过本项</button>
        <button class="secondary-action reject-action" type="button" @click="rejecting = !rejecting">驳回本项</button>
        <button class="text-button pending-action" type="button" @click="pending">设为待审核</button>
      </div>
    </section>
  </section>
</template>
