<script setup lang="ts">
import { computed, inject, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import CounselorProfileAdjudication from '../../components/CounselorProfileAdjudication.vue'
import CounselorRecordAdjudication from '../../components/CounselorRecordAdjudication.vue'
import { COUNSELOR_PROFILE_RECORD_ID } from '../../services/counselor-adjudication'
import { counselorAuditContextKey, type CounselorDecisionInput } from '../../types/counselor-audit-context'

const context = inject(counselorAuditContextKey)
if (!context) throw new Error('辅导员审核工作区上下文未初始化。')
const audit = context
const route = useRoute()
const router = useRouter()
const saving = ref(false)
const error = ref('')

watch(() => [String(route.params.studentKey || ''), String(route.params.recordId || '')] as const, ([studentKey, recordId]) => {
  if (studentKey) audit.selectStudent(studentKey)
  if (recordId) audit.selectRecord(recordId)
}, { immediate: true })

const records = computed(() => audit.selectedStudent.value?.revision.result.items || [])
const effective = computed(() => audit.selectedStudent.value ? audit.effectiveResult(audit.selectedStudent.value) : null)
const profileStatus = computed(() => audit.selectedStudent.value ? audit.recordStatus(audit.selectedStudent.value, COUNSELOR_PROFILE_RECORD_ID) : 'pending')
const pendingCount = computed(() => (profileStatus.value === 'pending' ? 1 : 0)
  + records.value.filter((item) => audit.recordStatus(audit.selectedStudent.value!, item.record_id) === 'pending').length)
const currentPosition = computed(() => audit.selectedIsProfile.value
  ? 1
  : records.value.findIndex((item) => item.record_id === audit.selectedRecord.value?.record_id) + 2)
const linkedRecords = computed(() => {
  const selected = audit.selectedRecord.value
  const groupId = selected?.event_reference?.link_group_id
  if (!selected || !groupId) return selected ? [selected] : []
  return records.value.filter((item) => item.event_reference?.link_group_id === groupId)
})
const statusLabels: Record<string, string> = { pending: '待审核', accepted: '已通过', amended: '已修改', excluded: '已排除', awaiting_appeal: '待申诉' }

async function submit(input: CounselorDecisionInput) {
  const student = audit.selectedStudent.value
  const record = audit.selectedRecord.value
  if (!student || (!audit.selectedIsProfile.value && !record)) return
  saving.value = true
  error.value = ''
  try {
    if (audit.selectedIsProfile.value) await audit.adjudicateProfile(student, input)
    else if (linkedRecords.value.length > 1 && input.action !== 'amend') await audit.adjudicateGroup(student, linkedRecords.value, input)
    else if (record) await audit.adjudicate(student, record, input)
  }
  catch (problem) { error.value = problem instanceof Error ? problem.message : '裁决保存失败，请重试。' }
  finally { saving.value = false }
}

function choose(recordId: string) {
  if (!audit.selectedStudent.value) return
  void router.replace({ name: 'counselor-audit-review', params: { studentKey: audit.selectedStudent.value.state.student_key, recordId } })
}

async function revoke() {
  if (!audit.selectedStudent.value || !audit.selectedRecordId.value) return
  if (!window.confirm('撤销本条当前裁决并重新审核吗？历史操作仍会保留。')) return
  try { await audit.revokeAdjudication(audit.selectedStudent.value, audit.selectedRecordId.value) }
  catch (problem) { error.value = problem instanceof Error ? problem.message : '撤销裁决失败。' }
}
</script>

<template>
  <main v-if="audit.selectedStudent.value && (audit.selectedIsProfile.value || audit.selectedRecord.value) && audit.schema.value && effective" class="counselor-review-page">
    <header class="counselor-review-topbar"><nav><RouterLink :to="{ name: 'counselor-audit-class', params: { classKey: audit.selectedStudent.value.state.class_key } }">{{ audit.workspace.value?.classes[audit.selectedStudent.value.state.class_key]?.class_name }}</RouterLink><span>/</span><RouterLink :to="{ name: 'counselor-audit-student', params: { studentKey: audit.selectedStudent.value.state.student_key } }">{{ effective.result.student?.name }}</RouterLink></nav><strong>逐条裁决</strong><div><button v-if="audit.recordStatus(audit.selectedStudent.value, audit.selectedRecordId.value) !== 'pending'" class="text-button" type="button" @click="revoke">撤销本条裁决</button><span>{{ currentPosition }} / {{ records.length + 1 }}</span></div></header>
    <p v-if="error" class="counselor-review-error" role="alert">{{ error }}</p>
    <div class="counselor-review-workspace">
      <aside class="counselor-record-queue"><header><strong>审核队列</strong><span>{{ pendingCount }} 项待审核</span></header><button type="button" :class="[profileStatus, { active: audit.selectedIsProfile.value }]" @click="choose(COUNSELOR_PROFILE_RECORD_ID)"><span>信息</span><strong>学生基本信息</strong><small>{{ statusLabels[profileStatus] }}</small></button><button v-for="item in records" :key="item.record_id" type="button" :class="[audit.recordStatus(audit.selectedStudent.value!, item.record_id), { active: item.record_id === audit.selectedRecord.value?.record_id }]" @click="choose(item.record_id)"><span>{{ item.category }}</span><strong>{{ item.fields.find((field) => ['name', 'activity', 'organization'].includes(field.key))?.value || item.category_label }}</strong><small>{{ statusLabels[audit.recordStatus(audit.selectedStudent.value!, item.record_id)] }}</small></button></aside>
      <div class="counselor-adjudication-wrap"><CounselorProfileAdjudication v-if="audit.selectedIsProfile.value" :student="audit.selectedStudent.value" :schema="audit.schema.value" :saving="saving" @submit="submit" /><template v-else-if="audit.selectedRecord.value"><p v-if="linkedRecords.length > 1" class="counselor-linked-notice"><strong>B1 / B2 联合审核</strong><span>本组共 {{ linkedRecords.length }} 条关联记录。通过、排除或退回学生修改会一次处理整组；修改字段时仍逐条确认。</span></p><CounselorRecordAdjudication :student="audit.selectedStudent.value" :item="audit.selectedRecord.value" :schema="audit.schema.value" :effective="effective" :resolve-proof="audit.resolveProof" :saving="saving" @submit="submit" /></template></div>
    </div>
  </main>
  <main v-else class="audit-empty">正在恢复审核记录…</main>
</template>
