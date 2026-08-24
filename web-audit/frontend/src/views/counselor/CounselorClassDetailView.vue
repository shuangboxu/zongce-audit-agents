<script setup lang="ts">
import { computed, inject, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { counselorAuditContextKey } from '../../types/counselor-audit-context'
import type { CounselorLoadedStudent } from '../../types/counselor-audit'
import { COUNSELOR_PROFILE_RECORD_ID, formatCounselorScoreDelta, roundCounselorScore } from '../../services/counselor-adjudication'

const context = inject(counselorAuditContextKey)
if (!context) throw new Error('辅导员审核工作区上下文未初始化。')
const audit = context
const route = useRoute()
const router = useRouter()

watch(() => String(route.params.classKey || ''), (key) => { if (key) audit.selectClass(key) }, { immediate: true })
const statusLabels: Record<string, string> = { pending: '待审核', in_progress: '审核中', awaiting_appeal: '待学生申诉', appeal_resubmitted: '申诉已提交', closed: '审核完成', invalid: '文件异常' }
const originalTotals = (student: CounselorLoadedStudent) => {
  const categories = student.revision.result.categories || {}
  const b = Math.min(100, (categories.B1?.total || 0) + (categories.B2?.total || 0))
  const c = Math.min(100, ['C1', 'C2', 'C3', 'C4'].reduce((sum, key) => sum + (categories[key]?.total || 0), 0))
  return { b: roundCounselorScore(b), c: roundCounselorScore(c) }
}
const rows = computed(() => audit.classStudents.value.map((student) => {
  const original = originalTotals(student)
  const effective = audit.effectiveResult(student)
  return {
    student, original, effective,
    bDelta: effective ? roundCounselorScore(effective.b_total - original.b) : null,
    cDelta: effective ? roundCounselorScore(effective.c_total - original.c) : null,
  }
}))

function review(student: CounselorLoadedStudent) {
  if (audit.recordStatus(student, COUNSELOR_PROFILE_RECORD_ID) === 'pending') {
    void router.push({ name: 'counselor-audit-review', params: { studentKey: student.state.student_key, recordId: COUNSELOR_PROFILE_RECORD_ID } })
    return
  }
  const record = student.revision.result.items?.find((item) => audit.recordStatus(student, item.record_id) === 'pending') || student.revision.result.items?.[0]
  if (record) void router.push({ name: 'counselor-audit-review', params: { studentKey: student.state.student_key, recordId: record.record_id } })
  else void router.push({ name: 'counselor-audit-student', params: { studentKey: student.state.student_key } })
}

async function replaceClass(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !audit.selectedClass.value) return
  if (!window.confirm(`确定用“${file.name}”替换 ${audit.selectedClass.value.class_name} 的整班材料吗？\n\n系统会保留旧版本；不变记录继承审核进度，变化记录进入复审。`)) return
  try { await audit.replaceClassArchive(audit.selectedClass.value.class_key, file) }
  catch (problem) { audit.message.value = problem instanceof Error ? problem.message : '替换班级材料失败。' }
}
</script>

<template>
  <main v-if="audit.selectedClass.value" class="counselor-class-detail">
    <nav class="audit-breadcrumb counselor-class-breadcrumb"><RouterLink :to="{ name: 'counselor-audit-overview' }">← 全部班级</RouterLink><span>/</span><strong>{{ audit.selectedClass.value.class_name }}</strong></nav>
    <header class="counselor-page-heading"><div><h1>{{ audit.selectedClass.value.class_name }}</h1><span>{{ audit.selectedClass.value.advisor || '辅导员待确认' }} · {{ rows.length }} 名学生</span></div><div class="counselor-heading-actions"><label class="counselor-publication-sort"><span>学生排序</span><select v-model="audit.publicationSort.value" aria-label="公示表2学生排序"><option value="student_id">按学号</option><option value="keep">保持工作区顺序</option><option value="name_pinyin">按姓名拼音</option><option value="class_name">按班级</option><option value="major">按专业</option><option value="b_total">按B项总分</option><option value="c_total">按C项总分</option></select></label><label class="secondary-action">替换班级材料<input type="file" accept=".zip,application/zip" :disabled="audit.busy.value" @change="replaceClass"></label><button type="button" :disabled="audit.busy.value" @click="audit.exportPublication([audit.selectedClass.value!.class_key])">导出本班公示表2</button></div></header>
    <section class="counselor-filterbar"><input v-model="audit.search.value" aria-label="搜索学生" placeholder="搜索姓名、学号或专业"><select v-model="audit.statusFilter.value" aria-label="筛选审核状态"><option value="all">全部状态</option><option value="pending">待审核</option><option value="in_progress">审核中</option><option value="awaiting_appeal">待学生申诉</option><option value="closed">审核完成</option><option value="invalid">文件异常</option></select></section>
    <section class="counselor-student-table">
      <header><span>学生</span><span>状态</span><span>原 B / C</span><span>裁决后 B / C</span><span>变化</span><span>操作</span></header>
      <article v-for="row in rows" :key="row.student.state.student_key">
        <RouterLink :to="{ name: 'counselor-audit-student', params: { studentKey: row.student.state.student_key } }"><strong>{{ row.effective?.result.student?.name || '姓名未识别' }}</strong><small>{{ row.effective?.result.student?.student_id }} · {{ row.effective?.result.student?.major }}</small></RouterLink>
        <span :class="['counselor-status', row.student.state.status]">{{ statusLabels[row.student.state.status] }}</span>
        <span>{{ row.original.b }} / {{ row.original.c }}</span><span>{{ row.effective?.b_total ?? '—' }} / {{ row.effective?.c_total ?? '—' }}</span>
        <span :class="{ 'score-changed': row.bDelta !== null && (row.bDelta !== 0 || row.cDelta !== 0) }">{{ row.bDelta !== null && row.cDelta !== null ? `${formatCounselorScoreDelta(row.bDelta)} / ${formatCounselorScoreDelta(row.cDelta)}` : '—' }}</span>
        <button type="button" @click="review(row.student)">{{ row.student.state.status === 'closed' ? '查看' : '继续审核' }} →</button>
      </article>
      <p v-if="!rows.length" class="audit-empty">当前筛选下没有学生。</p>
    </section>
  </main>
</template>
