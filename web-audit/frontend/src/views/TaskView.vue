<script setup lang="ts">
import { computed, ref } from 'vue'
import { download, RequestError, submitTable2 } from '../api/table2-api'
import type { Role } from '../types/api'

const props = defineProps<{ role: Role }>()
const files = ref<File[]>([])
const template = ref<File | null>(null)
const sortBy = ref('keep')
const loading = ref(false)
const warning = ref<string[]>([])
const error = ref('')
const requestId = ref('')
const success = ref('')
const title = computed(() => props.role === 'student' ? '生成个人表 2' : props.role === 'leader' ? '合并班级表 2' : '合并多班级表 2')
const hint = computed(() => props.role === 'student' ? '上传一份已填写的表 1，检查提示后下载个人表 2。' : props.role === 'leader' ? '上传本班同学的表 2，按需要排序后下载班级汇总。' : '上传各班汇总后的表 2，生成供辅导员使用的多班级汇总。')
const inputLabel = computed(() => props.role === 'student' ? '选择表 1 文件' : '选择表 2 文件')

function setFiles(event: Event) { files.value = Array.from((event.target as HTMLInputElement).files ?? []) }
function setTemplate(event: Event) { template.value = (event.target as HTMLInputElement).files?.[0] ?? null }
function remove(index: number) { files.value.splice(index, 1) }
function clearFeedback() { warning.value = []; error.value = ''; requestId.value = ''; success.value = '' }
async function submit(acceptWarnings = false) {
  clearFeedback()
  if (!files.value.length) { error.value = `请先${inputLabel.value}。`; return }
  loading.value = true
  const data = new FormData()
  if (props.role === 'student') {
    data.append('table1_file', files.value[0])
    if (template.value) data.append('template_file', template.value)
    if (acceptWarnings) data.append('accept_warnings', 'true')
  } else {
    files.value.forEach(file => data.append('table2_files', file))
    data.append('sort_by', sortBy.value)
  }
  try {
    const result = await submitTable2(props.role, data)
    download(result)
    success.value = props.role === 'student' ? '已生成个人表 2，下载已开始。' : `已合并 ${result.records} 条记录，下载已开始。`
  } catch (caught) {
    if (caught instanceof RequestError && caught.body.code === 'TABLE1_WARNINGS_REQUIRE_CONFIRMATION') {
      warning.value = caught.body.details.warnings ?? []
      requestId.value = caught.body.request_id
    } else if (caught instanceof RequestError) {
      error.value = caught.body.message
      requestId.value = caught.body.request_id
    } else error.value = '网络连接失败，请稍后重试。'
  } finally { loading.value = false }
}
</script>

<template>
  <section class="workspace" :key="role">
    <p class="eyebrow">{{ role === 'student' ? '学生任务' : role === 'leader' ? '班长任务' : '辅导员任务' }}</p>
    <h1>{{ title }}</h1><p class="intro">{{ hint }}</p>
    <div class="task-area">
      <label class="file-drop"><strong>{{ inputLabel }}</strong><span>支持 .xlsx、.xlsm、.xls；单个文件不超过 30 MB</span><input type="file" accept=".xlsx,.xlsm,.xls" :multiple="role !== 'student'" @change="setFiles" /></label>
      <ul v-if="files.length" class="file-list" aria-label="已选文件"><li v-for="(file, index) in files" :key="file.name + file.size"><span>{{ file.name }} <small>{{ Math.ceil(file.size / 1024) }} KB</small></span><button class="text-button" type="button" @click="remove(index)">移除</button></li></ul>
      <details v-if="role === 'student'"><summary>使用自定义表 2 模板（可选）</summary><input type="file" accept=".xlsx,.xlsm,.xls" @change="setTemplate" /></details>
      <label v-else class="sort-field">排序方式<select v-model="sortBy"><option value="keep">保持上传顺序</option><option value="name_pinyin">按姓名拼音</option><option value="student_id">按学号</option><option value="class_name">按班级</option><option value="major">按专业</option><option value="b_total">按 B 项总分</option><option value="c_total">按 C 项总分</option></select></label>
      <div class="feedback" aria-live="polite">
        <p v-if="loading" class="status processing">正在处理，请勿重复提交。</p>
        <div v-if="warning.length" class="status warning" role="alert"><strong>请先核对以下提示</strong><ul><li v-for="item in warning" :key="item">{{ item }}</li></ul><button class="secondary" type="button" @click="clearFeedback">返回修改</button><button type="button" @click="submit(true)">仍要生成</button></div>
        <p v-if="error" class="status error" role="alert">{{ error }} <small v-if="requestId">请求 ID：{{ requestId }}</small></p>
        <p v-if="success" class="status success">{{ success }}</p>
      </div>
      <button class="primary" type="button" :disabled="loading" @click="submit()">{{ loading ? '处理中…' : role === 'student' ? '开始生成' : '开始合并' }}</button>
    </div>
  </section>
</template>
