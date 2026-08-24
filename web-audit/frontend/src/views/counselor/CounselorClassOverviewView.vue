<script setup lang="ts">
import { computed, inject, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { counselorAuditContextKey } from '../../types/counselor-audit-context'

const context = inject(counselorAuditContextKey)
if (!context) throw new Error('辅导员审核工作区上下文未初始化。')
const audit = context
const router = useRouter()

const rows = computed(() => audit.classes.value.map((item) => {
  const students = audit.students.value.filter((student) => student.state.class_key === item.class_key)
  return {
    item, students,
    pending: students.filter((student) => ['pending', 'in_progress'].includes(student.state.status)).length,
    appeals: students.filter((student) => ['awaiting_appeal', 'appeal_resubmitted'].includes(student.state.status)).length,
    closed: students.filter((student) => student.state.status === 'closed').length,
    invalid: students.filter((student) => student.state.status === 'invalid').length,
  }
}))
const selectedClassKeys = ref<string[]>([])
watch(() => audit.classes.value.map((item) => item.class_key).join('|'), () => {
  const valid = new Set(audit.classes.value.map((item) => item.class_key))
  selectedClassKeys.value = selectedClassKeys.value.filter((key) => valid.has(key))
  if (!selectedClassKeys.value.length) selectedClassKeys.value = [...valid]
}, { immediate: true })
const allSelected = computed({
  get: () => Boolean(rows.value.length) && selectedClassKeys.value.length === rows.value.length,
  set: (checked: boolean) => { selectedClassKeys.value = checked ? rows.value.map((row) => row.item.class_key) : [] },
})

function openClass(classKey: string) {
  audit.selectClass(classKey)
  void router.push({ name: 'counselor-audit-class', params: { classKey } })
}
</script>

<template>
  <main class="counselor-overview">
    <header class="counselor-page-heading"><div><p>多班级工作区</p><h1>辅导员审核总览</h1><span>按班级进入审核，所有裁决保存在当前本地目录。</span></div><div class="counselor-heading-actions"><label class="counselor-publication-sort"><span>学生排序</span><select v-model="audit.publicationSort.value" aria-label="公示表2学生排序"><option value="student_id">按学号</option><option value="keep">保持工作区顺序</option><option value="name_pinyin">按姓名拼音</option><option value="class_name">按班级</option><option value="major">按专业</option><option value="b_total">按B项总分</option><option value="c_total">按C项总分</option></select></label><button type="button" :disabled="audit.busy.value || !selectedClassKeys.length" @click="audit.exportPublication(selectedClassKeys)">导出所选 {{ selectedClassKeys.length }} 个班公示表2</button></div></header>
    <section class="counselor-class-table" aria-label="班级审核情况">
      <header><label><input v-model="allSelected" type="checkbox">班级</label><span>学生</span><span>待审核</span><span>待申诉</span><span>审核完成</span><span>异常</span><span>操作</span></header>
      <article v-for="row in rows" :key="row.item.class_key">
        <div class="counselor-class-identity"><input v-model="selectedClassKeys" type="checkbox" :value="row.item.class_key" :aria-label="`选择${row.item.class_name}`"><RouterLink :to="{ name: 'counselor-audit-class', params: { classKey: row.item.class_key } }"><strong>{{ row.item.class_name }}</strong><small>{{ row.item.term || '学期未识别' }} · {{ row.item.grade || '年级未识别' }}</small></RouterLink></div>
        <span>{{ row.students.length }}</span><span class="state-pending">{{ row.pending }}</span><span class="state-appeal">{{ row.appeals }}</span><span class="state-closed">{{ row.closed }}</span><span :class="{ 'state-invalid': row.invalid }">{{ row.invalid }}</span>
        <button type="button" @click="openClass(row.item.class_key)">进入班级名单 →</button>
      </article>
      <p v-if="!rows.length" class="audit-empty">还没有导入可审核的班级材料。请将班长导出的标准班级 ZIP 放在当前工作区根目录，然后点击右上角“刷新”。</p>
    </section>
    <section v-if="audit.emptyDirectories.value.length || audit.importFailures.value.length" class="counselor-import-issues"><h2>待处理的班级材料</h2><p v-for="name in audit.emptyDirectories.value" :key="`empty-${name}`"><strong>{{ name }}</strong><span>空目录，尚未建立班级快照。</span></p><p v-for="failure in audit.importFailures.value" :key="`failure-${failure.name}`"><strong>{{ failure.name }}</strong><span>{{ failure.message }}</span></p></section>
  </main>
</template>
