<script setup lang="ts">
import { computed, inject, ref } from 'vue'
import { useRouter } from 'vue-router'
import { reviewTargets } from '../../services/audit-diff'
import type { AuditWorkspaceStudent } from '../../types/audit-workspace'
import { leaderAuditContextKey } from '../../types/leader-audit-context'

function useAuditContext() {
  const context = inject(leaderAuditContextKey)
  if (!context) throw new Error('班长审核工作区上下文未初始化。')
  return context
}

const audit = useAuditContext()
const router = useRouter()
const summaryOpen = ref(false)

function progress(student: AuditWorkspaceStudent) {
  const targets = reviewTargets(student.revision.result, student.revision.changes)
  const reviewed = targets.filter((target) => student.state.decisions[target.id]?.status !== 'pending').length
  return { reviewed, total: targets.length, remaining: targets.length - reviewed }
}

function studentName(student: AuditWorkspaceStudent): string {
  return student.revision.result.student?.name || student.state.canonical_name
}

function openStudent(student: AuditWorkspaceStudent) {
  void router.push({ name: 'leader-audit-student', params: { studentKey: student.state.student_key } })
}

function startStudent(student: AuditWorkspaceStudent) {
  const target = reviewTargets(student.revision.result, student.revision.changes)
    .find((item) => student.state.decisions[item.id]?.status !== 'approved')
  if (target) void router.push({
    name: 'leader-audit-review',
    params: { studentKey: student.state.student_key, targetId: target.id },
  })
  else openStudent(student)
}

function startWorkflow() {
  const student = audit.filteredStudents.value.find((item) => progress(item).remaining > 0)
  if (student) startStudent(student)
  else audit.message.value = '当前筛选范围内没有待审核项目。'
}

const visibleCount = computed(() => audit.filteredStudents.value.length)
const includedCount = computed(() => audit.inclusionRows.value.filter((row) => row.included).length)
</script>

<template>
  <main class="audit-dashboard workspace-page">
    <header class="audit-section-heading">
      <div><p class="section-kicker">班级总览</p><h1>学生审核进度</h1><p>共 {{ audit.students.value.length }} 名学生，当前显示 {{ visibleCount }} 名。</p></div>
      <div class="audit-section-actions"><button type="button" :disabled="!audit.students.value.length" @click="startWorkflow">开始流水审核</button><button class="secondary-action audit-summary-trigger" type="button" @click="summaryOpen = true">班级汇总</button></div>
    </header>

    <section class="audit-overview" aria-label="审核进度">
      <button type="button" :class="{ active: audit.statusFilter.value === 'all' }" @click="audit.statusFilter.value = 'all'"><strong>{{ audit.students.value.length }}</strong><span>全部学生</span></button>
      <button v-for="(label, status) in audit.overviewStatusLabels" :key="status" type="button" :class="{ active: audit.statusFilter.value === status }" @click="audit.statusFilter.value = status"><strong>{{ audit.stats.value[status] }}</strong><span>{{ label }}</span></button>
    </section>

    <div class="audit-dashboard-toolbar">
      <label class="audit-search"><span>搜索</span><input v-model="audit.search.value" type="search" placeholder="姓名、学号、班级或专业"></label>
      <label class="audit-import-option"><input v-model="audit.deleteImportedZip.value" type="checkbox"> 导入成功后删除原ZIP</label>
    </div>

    <section v-if="audit.openConflicts.value.length" class="audit-conflict-center">
      <header><strong>待处理事项</strong><span>{{ audit.openConflicts.value.length }} 项导入、身份或完整性问题</span></header>
      <article v-for="conflict in audit.openConflicts.value" :key="conflict.id">
        <div><strong>{{ conflict.title }}</strong><p>{{ conflict.detail }}</p><small v-if="conflict.source_name">{{ conflict.source_name }}</small></div>
        <div v-if="conflict.kind === 'identity'" class="audit-identity-fix">
          <label><span>姓名</span><input :value="audit.identityValue(conflict.id, 'name')" @input="audit.updateIdentity(conflict.id, 'name', $event)"></label>
          <label><span>学号</span><input inputmode="numeric" maxlength="20" :value="audit.identityValue(conflict.id, 'student_id')" @input="audit.updateIdentity(conflict.id, 'student_id', $event)"></label>
          <button type="button" :disabled="audit.busy.value" @click="audit.applyConflictIdentity(conflict)">确认身份并整理</button>
        </div>
        <button v-else class="text-button" type="button" @click="audit.dismissConflict(conflict)">标记为已处理</button>
      </article>
    </section>

    <section v-if="audit.workspaceIssues.value.length" class="audit-integrity-issues">
      <strong>工作区需要恢复</strong><ul><li v-for="issue in audit.workspaceIssues.value" :key="issue">{{ issue }}</li></ul>
      <div><button type="button" :disabled="audit.busy.value" @click="audit.refreshWorkspace">重新建立快照</button><button class="text-button" type="button" @click="audit.cleanupTransactions">清理失败事务</button></div>
    </section>

    <section v-if="audit.filteredStudents.value.length" class="audit-student-table" aria-label="学生审核情况">
      <header><span>学生</span><span>状态</span><span>审核进度</span><span>提交情况</span><span>操作</span></header>
      <article v-for="student in audit.filteredStudents.value" :key="student.state.student_key" tabindex="0" @click="openStudent(student)" @keydown.enter="openStudent(student)">
        <div class="student-identity"><strong>{{ studentName(student) }}</strong><span>{{ student.revision.result.student?.student_id || student.state.directory_name }} · {{ student.revision.result.student?.class_name || '未识别班级' }}</span></div>
        <span :class="['audit-status', audit.overviewStatus(student)]">{{ audit.overviewStatusLabels[audit.overviewStatus(student)] }}</span>
        <div class="student-progress"><span><strong>{{ progress(student).reviewed }}</strong> / {{ progress(student).total }}</span><i><b :style="{ width: `${progress(student).total ? progress(student).reviewed / progress(student).total * 100 : 0}%` }"></b></i></div>
        <div class="student-submission"><span v-if="student.revision.parent_revision_id">重新提交</span><span v-if="student.revision.match_conflicts.length">{{ student.revision.match_conflicts.length }} 项待对应</span><span v-if="!student.revision.parent_revision_id && !student.revision.match_conflicts.length">首次提交</span></div>
        <div class="student-row-actions" @click.stop>
          <button class="row-action" type="button" :disabled="audit.busy.value" @click="startStudent(student)">{{ progress(student).remaining ? '继续审核' : '查看详情' }} →</button>
          <label :class="['student-replace-action', { disabled: audit.busy.value }]">替换材料<input type="file" accept=".zip,application/zip" :disabled="audit.busy.value" @change="audit.replaceStudent(student, $event)"></label>
          <button class="student-delete-action" type="button" :disabled="audit.busy.value" @click="audit.removeStudent(student)">删除</button>
        </div>
      </article>
    </section>
    <p v-else class="audit-empty">当前筛选范围内没有学生。</p>

    <Teleport to="body">
      <div v-if="summaryOpen" class="audit-summary-backdrop" @click.self="summaryOpen = false">
        <section class="audit-summary-drawer" role="dialog" aria-modal="true" aria-labelledby="audit-summary-title">
          <header><div><p class="section-kicker">班级产出</p><h2 id="audit-summary-title">班级汇总</h2><p>默认仅汇总已经完成逐条审核的学生。</p></div><button class="audit-drawer-close" type="button" aria-label="关闭班级汇总" @click="summaryOpen = false">×</button></header>
          <div class="audit-summary-counts"><div><strong>{{ includedCount }}</strong><span>默认纳入</span></div><div><strong>{{ audit.students.value.length - includedCount }}</strong><span>默认排除</span></div><div><strong>{{ audit.students.value.length }}</strong><span>全部学生</span></div></div>
          <div class="audit-summary-parameters">
            <label><span>汇总排序</span><select v-model="audit.summarySort.value"><option value="student_id">按学号</option><option value="keep">保持工作区顺序</option><option value="name_pinyin">按姓名拼音</option><option value="class_name">按班级</option><option value="major">按专业</option><option value="b_total">按B项总分</option><option value="c_total">按C项总分</option></select><small>决定班级表2中的学生排列顺序。</small></label>
            <label class="audit-summary-toggle"><input v-model="audit.forceIncludeIncomplete.value" type="checkbox"><span><strong>强制纳入未通过学生</strong><small>仅在确实需要提前汇总时启用，生成前仍会再次确认。</small></span></label>
          </div>
          <div class="audit-summary-primary"><button type="button" :disabled="audit.busy.value" @click="audit.mergeApprovedTable2">{{ audit.busy.value ? '正在生成…' : audit.forceIncludeIncomplete.value ? '汇总全部可用表2' : '汇总已通过表2' }}</button><button class="secondary-action" type="button" :disabled="audit.busy.value" @click="audit.exportCounselorPackage">导出辅导员审核包</button></div>
          <section class="audit-summary-exports"><header><strong>其他导出</strong><span>用于核对纳入范围和向学生反馈。</span></header><button type="button" @click="audit.exportInclusionReport"><strong>纳入与排除清单</strong><span>CSV</span></button><button type="button" @click="audit.exportFeedback"><strong>退回反馈</strong><span>CSV</span></button><button type="button" @click="audit.exportAuditJson"><strong>完整审核记录</strong><span>JSON</span></button></section>
        </section>
      </div>
    </Teleport>
  </main>
</template>
