<script setup lang="ts">
import { computed, inject, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AuditRecordReview from '../../components/AuditRecordReview.vue'
import type { AuditReviewGroup, RecordAuditDecision } from '../../types/audit-workspace'
import type { AuditTargetDecision } from '../../types/leader-audit-context'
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
  () => [String(route.params.studentKey || ''), String(route.params.targetId || ''), audit.students.value.length] as const,
  async ([studentKey, targetId]) => {
    if (studentKey && audit.selectedKey.value !== studentKey) await audit.selectStudent(studentKey)
    const index = audit.targets.value.findIndex((target) => target.id === targetId)
    if (index >= 0) audit.selectedTargetIndex.value = index
  },
  { immediate: true },
)

const selectedGroupIndex = computed(() => audit.targetGroups.value.findIndex((group) => group.id === audit.selectedGroup.value?.id))
type QueueGroupStatus = 'pending' | 'partial' | 'rejected' | 'approved'

function groupVisualStatus(group: AuditReviewGroup): QueueGroupStatus {
  const statuses = group.targets.map((target) => audit.selected.value?.state.decisions[target.id]?.status || 'pending')
  if (statuses.includes('rejected')) return 'rejected'
  if (statuses.every((status) => status === 'approved')) return 'approved'
  if (statuses.includes('approved')) return 'partial'
  return 'pending'
}

function groupStatusLabel(group: AuditReviewGroup): string {
  const approved = group.targets.filter((target) => audit.selected.value?.state.decisions[target.id]?.status === 'approved').length
  const status = groupVisualStatus(group)
  if (status === 'partial') return `◐ ${approved} / ${group.targets.length} 已通过`
  return { pending: '○ 待审核', rejected: '! 已驳回', approved: '✓ 已通过' }[status]
}

const queueStats = computed(() => audit.targetGroups.value.reduce((counts, group) => {
  const status = groupVisualStatus(group)
  if (status === 'approved') counts.approved += 1
  else if (status === 'rejected') counts.rejected += 1
  else counts.pending += 1
  return counts
}, { pending: 0, rejected: 0, approved: 0 }))

function goGroup(group: AuditReviewGroup) {
  if (!audit.selected.value) return
  const target = group.targets.find((item) => audit.selected.value!.state.decisions[item.id]?.status === 'pending') || group.targets[0]
  void router.replace({ name: 'leader-audit-review', params: { studentKey: audit.selected.value.state.student_key, targetId: target.id } })
}

async function advanceAfterDecision(nextTargetId: string | null, previousGroupId: string) {
  const studentKey = audit.selected.value?.state.student_key
  if (!studentKey) return
  const previousGroupApproved = audit.targetGroups.value.find((group) => group.id === previousGroupId)?.targets
    .every((target) => audit.selected.value?.state.decisions[target.id]?.status === 'approved')
  if (nextTargetId) {
    await router.replace({ name: 'leader-audit-review', params: { studentKey, targetId: nextTargetId } })
    audit.message.value = audit.selectedGroup.value?.id === previousGroupId
      ? '审核决定已保存，请继续处理本组其他记录。'
      : previousGroupApproved ? '本组已通过，已进入下一组。' : '审核决定已保存，已进入下一组。'
  } else {
    audit.message.value = '这名学生的流水审核已到最后一组，请在总览中确认整体状态。'
    await router.push({ name: 'leader-audit-student', params: { studentKey } })
  }
}

async function decideAndAdvance(decision: RecordAuditDecision) {
  const previousGroupId = audit.selectedGroup.value?.id || ''
  await advanceAfterDecision(await audit.decide(decision), previousGroupId)
}

async function decideGroupAndAdvance(entries: AuditTargetDecision[]) {
  const previousGroupId = audit.selectedGroup.value?.id || ''
  await advanceAfterDecision(await audit.decideMany(entries), previousGroupId)
}
</script>

<template>
  <main v-if="audit.selected.value && audit.selectedTarget.value" class="audit-review-page">
    <header class="audit-review-topbar">
      <nav><RouterLink :to="{ name: 'leader-audit-student', params: { studentKey: audit.selected.value.state.student_key } }">← 返回{{ audit.selected.value.revision.result.student?.name }}总览</RouterLink></nav>
      <div><strong>{{ audit.selectedGroup.value?.label }}</strong><span>第 {{ selectedGroupIndex + 1 }} / {{ audit.targetGroups.value.length }} 组 · {{ audit.targets.value.length }} 条记录</span></div>
      <span :class="['audit-status', audit.selected.value.state.status]">{{ audit.statusLabels[audit.selected.value.state.status] }}</span>
    </header>

    <div class="audit-review-workspace">
      <aside class="audit-review-queue">
        <header><strong>项目队列</strong><div class="audit-queue-status-summary"><span class="pending">待审 {{ queueStats.pending }}</span><span class="rejected">退回 {{ queueStats.rejected }}</span><span class="approved">通过 {{ queueStats.approved }}</span></div></header>
        <button v-for="group in audit.targetGroups.value" :key="group.id" type="button" :class="[{ active: audit.selectedGroup.value?.id === group.id }, `status-${groupVisualStatus(group)}`]" @click="goGroup(group)">
          <span>{{ group.label }}</span><strong>{{ group.title }}</strong><small>{{ groupStatusLabel(group) }}<template v-if="group.linked"> · 联合审核</template><template v-if="group.targets.some((target) => target.change)"> · 有变化</template></small>
        </button>
      </aside>
      <AuditRecordReview :target="audit.selectedGroup.value?.targets[0] || audit.selectedTarget.value" :related-targets="audit.selectedGroup.value?.targets" :decision="audit.selectedDecision.value" :decisions="audit.selected.value.state.decisions" :revision-id="audit.selected.value.revision.revision_id" :file-fingerprints="audit.selected.value.revision.result.file_fingerprints" :resolve-proof="audit.resolveProof" @decide="decideAndAdvance" @decide-group="decideGroupAndAdvance" />
    </div>
  </main>
</template>
