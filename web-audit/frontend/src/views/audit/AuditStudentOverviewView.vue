<script setup lang="ts">
import { computed, inject, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { blockingAuditIssues } from '../../services/audit-diff'
import type { AuditReviewGroup, RecordAuditDecision } from '../../types/audit-workspace'
import { leaderAuditContextKey } from '../../types/leader-audit-context'

function useAuditContext() {
  const context = inject(leaderAuditContextKey)
  if (!context) throw new Error('班长审核工作区上下文未初始化。')
  return context
}

const audit = useAuditContext()
const route = useRoute()
const router = useRouter()

watch(
  () => [String(route.params.studentKey || ''), audit.students.value.length] as const,
  async ([studentKey]) => {
    if (studentKey && audit.selectedKey.value !== studentKey) await audit.selectStudent(studentKey)
  },
  { immediate: true },
)

const progress = computed(() => {
  if (!audit.selected.value) return { reviewed: 0, approved: 0, rejected: 0, total: 0 }
  const decisions = audit.selected.value.state.decisions
  return {
    reviewed: audit.targets.value.filter((target) => decisions[target.id]?.status !== 'pending').length,
    approved: audit.targets.value.filter((target) => decisions[target.id]?.status === 'approved').length,
    rejected: audit.targets.value.filter((target) => decisions[target.id]?.status === 'rejected').length,
    total: audit.targets.value.length,
  }
})

const scoreRows = computed(() => {
  const categories = audit.selected.value?.revision.result.categories
  const categoryScore = (key: string) => {
    const total = categories?.[key]?.total
    return typeof total === 'number' && Number.isFinite(total) ? total : null
  }
  const categoryRow = (key: string) => ({ key, total: categoryScore(key), totalRow: false })
  const totalRow = (key: string, parts: string[]) => {
    const values = parts.map(categoryScore)
    const total = values.some((value) => value === null)
      ? null : Math.round(Math.min(100, values.reduce<number>((sum, value) => sum + (value || 0), 0)) * 100) / 100
    return { key, total, totalRow: true }
  }
  return [
    categoryRow('B1'), categoryRow('B2'), totalRow('B类总分', ['B1', 'B2']),
    categoryRow('C1'), categoryRow('C2'), categoryRow('C3'), categoryRow('C4'), totalRow('C类总分', ['C1', 'C2', 'C3', 'C4']),
  ]
})

function scoreText(total: number): string {
  return total.toFixed(2).replace(/\.00$/, '').replace(/(\.\d)0$/, '$1')
}

const blockers = computed(() => audit.selected.value ? blockingAuditIssues(audit.selected.value.revision.result) : [])

function groupDecision(group: AuditReviewGroup): RecordAuditDecision['status'] {
  const statuses = group.targets.map((target) => audit.selected.value?.state.decisions[target.id]?.status || 'pending')
  if (statuses.includes('rejected')) return 'rejected'
  if (statuses.every((status) => status === 'approved')) return 'approved'
  return 'pending'
}

function groupDecisionText(group: AuditReviewGroup): string {
  const approved = group.targets.filter((target) => audit.selected.value?.state.decisions[target.id]?.status === 'approved').length
  return group.targets.length > 1 && approved > 0 && approved < group.targets.length
    ? `${approved} / ${group.targets.length} 已通过`
    : audit.decisionLabel(groupDecision(group))
}

function groupHasUnreviewedChange(group: AuditReviewGroup): boolean {
  return group.targets.some((target) => target.change && audit.selected.value?.state.decisions[target.id]?.status !== 'approved')
}

function review(targetId?: string) {
  if (!audit.selected.value) return
  const target = targetId
    ? audit.targets.value.find((item) => item.id === targetId)
    : audit.targets.value.find((item) => audit.selected.value!.state.decisions[item.id]?.status !== 'approved') || audit.targets.value[0]
  if (!target) return
  void router.push({ name: 'leader-audit-review', params: { studentKey: audit.selected.value.state.student_key, targetId: target.id } })
}
</script>

<template>
  <main v-if="audit.selected.value" class="audit-student-overview workspace-page">
    <nav class="audit-breadcrumb"><RouterLink :to="{ name: 'leader-audit-overview' }">← 班级总览</RouterLink><span>/</span><strong>{{ audit.selected.value.revision.result.student?.name }}</strong></nav>
    <header class="audit-student-summary">
      <div><span>{{ audit.selected.value.revision.result.source_kind === 'assistant_standard' ? '填写助手标准文件' : '普通表格兼容识别' }}</span><h1>{{ audit.selected.value.revision.result.student?.name }}</h1><p>{{ audit.selected.value.revision.result.student?.student_id }} · {{ audit.selected.value.revision.result.student?.class_name }} · {{ audit.selected.value.revision.result.student?.major }}</p></div>
      <div class="audit-student-summary-actions"><span :class="['audit-status', audit.selected.value.state.status]">{{ audit.statusLabels[audit.selected.value.state.status] }}</span><button type="button" @click="review()">{{ progress.reviewed ? '继续审核' : '开始审核' }} · {{ progress.total - progress.approved }} 项待处理</button></div>
    </header>

    <section class="audit-person-progress">
      <div><strong>{{ progress.reviewed }}</strong><span>已处理</span></div><div><strong>{{ progress.approved }}</strong><span>已通过</span></div><div><strong>{{ progress.rejected }}</strong><span>已驳回</span></div><div><strong>{{ progress.total }}</strong><span>全部项目</span></div>
      <i><b :style="{ width: `${progress.total ? progress.reviewed / progress.total * 100 : 0}%` }"></b></i>
    </section>

    <section v-if="audit.selected.value.revision.parent_revision_id && (audit.selectedChangeCounts.value.modified || audit.selectedChangeCounts.value.added || audit.selectedChangeCounts.value.removed)" class="audit-change-summary">
      <strong>本次重新提交</strong><span>修改 {{ audit.selectedChangeCounts.value.modified }} 项</span><span>新增 {{ audit.selectedChangeCounts.value.added }} 项</span><span>删除 {{ audit.selectedChangeCounts.value.removed }} 项</span>
    </section>

    <section v-if="blockers.length" class="audit-student-alert"><strong>系统检查</strong><ul><li v-for="issue in blockers" :key="issue">{{ issue }}</li></ul></section>

    <section v-if="audit.selected.value.revision.match_conflicts.length" class="audit-match-conflicts">
      <header><strong>确认新旧记录对应关系</strong><span>确认后再继承上一版审核结论。</span></header>
      <div v-for="conflict in audit.selected.value.revision.match_conflicts" :key="conflict.current_record_id">
        <span>当前：{{ audit.selected.value.revision.result.items?.find((item) => item.record_id === conflict.current_record_id)?.fields.find((field) => ['name', 'organization', 'activity'].includes(field.key))?.value || conflict.current_record_id }}</span>
        <select :value="audit.matchCandidateValue(conflict.current_record_id, conflict.candidate_record_ids)" @change="audit.updateMatchCandidate(conflict.current_record_id, $event)"><option v-for="recordId in conflict.candidate_record_ids" :key="recordId" :value="recordId">上一版：{{ audit.previousRecordTitle(recordId) }}</option></select>
        <button type="button" @click="audit.resolveMatch(conflict.current_record_id, conflict.candidate_record_ids)">确认对应</button>
      </div>
    </section>

    <section class="audit-score-summary"><header><strong>分类得分</strong><span>分数取自当前表1，B类与C类总分按100分封顶。</span></header><div><article v-for="row in scoreRows" :key="row.key" :class="{ total: row.totalRow }"><strong>{{ row.key }}</strong><span v-if="row.total !== null"><b>{{ scoreText(row.total) }}</b> 分</span><span v-else>未读取</span></article></div></section>

    <section class="audit-target-table">
      <header><strong>审核项目</strong><span>{{ audit.targetGroups.value.length }} 组 · {{ progress.total }} 条记录</span></header>
      <button v-for="group in audit.targetGroups.value" :key="group.id" type="button" @click="review(group.targets[0]?.id)"><span class="target-code">{{ group.label }}</span><strong>{{ group.title }}</strong><span v-if="groupHasUnreviewedChange(group)" class="target-change">有变化</span><span :class="['target-decision', groupDecision(group)]">{{ groupDecisionText(group) }}</span><span>{{ group.linked ? '联合审核' : '审核' }} →</span></button>
    </section>
  </main>
</template>
