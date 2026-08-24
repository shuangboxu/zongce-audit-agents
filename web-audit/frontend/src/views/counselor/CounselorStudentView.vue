<script setup lang="ts">
import { computed, inject, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { COUNSELOR_PROFILE_RECORD_ID, formatCounselorScoreDelta, roundCounselorScore } from '../../services/counselor-adjudication'
import { counselorAuditContextKey } from '../../types/counselor-audit-context'

const context = inject(counselorAuditContextKey)
if (!context) throw new Error('辅导员审核工作区上下文未初始化。')
const audit = context
const route = useRoute()
const router = useRouter()
watch(() => String(route.params.studentKey || ''), (key) => { if (key) audit.selectStudent(key) }, { immediate: true })

const effective = computed(() => audit.selectedStudent.value ? audit.effectiveResult(audit.selectedStudent.value) : null)
const sourceTotals = computed(() => {
  const categories = audit.selectedStudent.value?.revision.result.categories || {}
  return {
    b: roundCounselorScore(Math.min(100, (categories.B1?.total || 0) + (categories.B2?.total || 0))),
    c: roundCounselorScore(Math.min(100, ['C1', 'C2', 'C3', 'C4'].reduce((sum, key) => sum + (categories[key]?.total || 0), 0))),
  }
})
const scoreDeltas = computed(() => ({
  b: effective.value ? formatCounselorScoreDelta(effective.value.b_total - sourceTotals.value.b) : '+0',
  c: effective.value ? formatCounselorScoreDelta(effective.value.c_total - sourceTotals.value.c) : '+0',
}))
const records = computed(() => (audit.selectedStudent.value?.revision.result.items || []).map((item) => ({ item, status: audit.recordStatus(audit.selectedStudent.value!, item.record_id) })))
const profileStatus = computed(() => audit.selectedStudent.value ? audit.recordStatus(audit.selectedStudent.value, COUNSELOR_PROFILE_RECORD_ID) : 'pending')
const pendingCount = computed(() => (profileStatus.value === 'pending' ? 1 : 0) + records.value.filter((entry) => entry.status === 'pending').length)
const statusLabels: Record<string, string> = { pending: '待审核', accepted: '已通过', amended: '已修改', excluded: '已排除', awaiting_appeal: '待申诉' }
const canExportAppeal = computed(() => audit.selectedStudent.value?.adjudications.some((decision) => decision.status === 'awaiting_appeal') || false)
function review(recordId?: string) {
  if (!audit.selectedStudent.value) return
  if (recordId === COUNSELOR_PROFILE_RECORD_ID || (!recordId && profileStatus.value === 'pending')) {
    void router.push({ name: 'counselor-audit-review', params: { studentKey: audit.selectedStudent.value.state.student_key, recordId: COUNSELOR_PROFILE_RECORD_ID } })
    return
  }
  const record = records.value.find((entry) => entry.item.record_id === recordId)?.item || records.value.find((entry) => entry.status === 'pending')?.item || records.value[0]?.item
  if (record) void router.push({ name: 'counselor-audit-review', params: { studentKey: audit.selectedStudent.value.state.student_key, recordId: record.record_id } })
}
</script>

<template>
  <main v-if="audit.selectedStudent.value" class="counselor-student-detail">
    <nav class="audit-breadcrumb"><RouterLink :to="{ name: 'counselor-audit-overview' }">全部班级</RouterLink><span>/</span><RouterLink :to="{ name: 'counselor-audit-class', params: { classKey: audit.selectedStudent.value.state.class_key } }">{{ audit.workspace.value?.classes[audit.selectedStudent.value.state.class_key]?.class_name }}</RouterLink><span>/</span><strong>{{ effective?.result.student?.name }}</strong></nav>
    <header class="counselor-page-heading"><div><p>学生审核总览</p><h1>{{ effective?.result.student?.name || '姓名未识别' }}</h1><span>{{ effective?.result.student?.student_id }} · {{ effective?.result.student?.class_name }} · {{ effective?.result.student?.major }}</span></div><div class="counselor-heading-actions"><button v-if="canExportAppeal" class="secondary-action" type="button" @click="audit.exportAppealFeedback(audit.selectedStudent.value!)">导出申诉反馈包</button><button type="button" @click="review()">{{ pendingCount < records.length + 1 ? '继续审核' : '开始审核' }} · {{ pendingCount }} 项待处理</button></div></header>
    <section class="counselor-score-strip"><div><span>原 B 类总分</span><strong>{{ sourceTotals.b }}</strong></div><div><span>裁决后 B 类</span><strong>{{ effective?.b_total ?? '—' }}</strong><small>{{ scoreDeltas.b }}</small></div><div><span>原 C 类总分</span><strong>{{ sourceTotals.c }}</strong></div><div><span>裁决后 C 类</span><strong>{{ effective?.c_total ?? '—' }}</strong><small>{{ scoreDeltas.c }}</small></div></section>
    <section class="counselor-record-table"><header><span>项目</span><span>填写名称</span><span>原分数</span><span>裁决后</span><span>状态</span><span>操作</span></header><button type="button" @click="review(COUNSELOR_PROFILE_RECORD_ID)"><span>信息</span><strong>学生基本信息</strong><span>—</span><span>—</span><span :class="['record-state', profileStatus]">{{ statusLabels[profileStatus] }}</span><span>审核 →</span></button><button v-for="row in records" :key="row.item.record_id" type="button" @click="review(row.item.record_id)"><span>{{ row.item.category }}</span><strong>{{ row.item.fields.find((field) => ['name', 'activity', 'organization'].includes(field.key))?.value || row.item.category_label }}</strong><span>{{ effective?.original_item_scores[row.item.record_id] ?? '—' }}</span><span>{{ effective?.item_scores[row.item.record_id] ?? 0 }}</span><span :class="['record-state', row.status]">{{ statusLabels[row.status] }}</span><span>审核 →</span></button></section>
  </main>
</template>
