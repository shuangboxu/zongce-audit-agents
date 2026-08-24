<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { createRepairSession, download, finalizeRepairSession, RequestError, submitTable2 } from '../api/table2-api'
import EventWorkflow from '../components/EventWorkflow.vue'
import RepairWorkspace from '../components/RepairWorkspace.vue'
import type { RepairSession, Role } from '../types/api'

const props = defineProps<{ role: Role }>()
const files = ref<File[]>([])
const template = ref<File | null>(null)
const sortBy = ref('keep')
const loading = ref(false)
const warning = ref<string[]>([])
const error = ref('')
const requestId = ref('')
const success = ref('')
const repairSession = ref<RepairSession | null>(null)
const showDisclaimer = ref(false)
const disclaimerRead = ref(false)
const dragDepth = ref(0)
const dropActive = ref(false)
const title = computed(() => props.role === 'student' ? '表 1 → 表 2' : props.role === 'leader' ? '合并班级表 2' : '合并多班级表 2')
const hint = computed(() => props.role === 'student' ? '' : props.role === 'leader' ? '上传本班同学的表 2，按需要排序后下载班级汇总。' : '上传各班汇总后的表 2，生成供辅导员使用的多班级汇总。')
const activeStudentWorkflow = computed(() => props.role === 'student' && Boolean(repairSession.value) && !repairSession.value?.downloads)
const inputLabel = computed(() => props.role === 'student' ? '选择表 1 文件' : '选择表 2 文件')
const disclaimerTitle = computed(() => props.role === 'student' ? '学生版免责声明' : props.role === 'leader' ? '班长版免责声明' : '辅导员版免责声明')
const disclaimer = computed(() => {
  if (props.role === 'student') return ['本工具不是学校官方系统，仅用于辅助生成和检查表格。它可能漏读单元格、看错模板、把 0 看成空、把空看成 0，甚至在你最着急提交的晚上突然报错。', '你必须自行核对姓名、学号、分数、赛事、证明材料和最终下载文件。不要因为页面显示“生成成功”就直接提交。', '若因未核对导致材料漏交、分数填错、错过截止时间、综测扣分、奖学金落选、评优失败、保研资格受影响，甚至因此在班级群里被反复 @，均由你本人承担后果。最终以学校、学院、书院的正式通知和人工审核结果为准。']
  if (props.role === 'leader') return ['本工具不是班级管理系统，也不会自动判断“这是不是本班同学”“这份表是不是最新版”“同一个人是不是交了三遍”。它只是按上传文件进行合并。', '你必须自行核对上传范围、学生名单、重复记录、排序方式、汇总行数和下载结果；不要把“已合并”理解为“全班无误”。', '若因误合并、漏合并、错传模板、把上学期表格混进本学期、把隔壁班同学合进去，导致同学材料遗漏、班级统计错误、老师深夜追问“这份表是谁做的”，或影响评优、奖学金、保研等事项，责任由实际操作人自行承担。最终名单与成绩以辅导员、书院和正式审核流程为准。']
  return ['本工具不是学校正式综测系统，不具备身份认证、跨班级真实性校验、重复学生识别、材料真伪鉴定或自动追责能力。页面中的“辅导员”入口只是功能导航，不代表任何审核权限。', '使用者必须自行确认数据来源、班级范围、规则版本、学生身份、重复记录、异常分数和最终汇总文件。不得仅依据工具生成结果作出综测、评奖评优、奖助学金、保研推荐或处分等正式决定。', '若因规则理解偏差、数据遗漏、重复合并、错误传播、未人工复核或误用非官方工具，造成学生权益受损、名单错误、投诉、申诉、舆情、领导追问、深夜电话不断，或影响评优、奖学金、保研、毕业审核等事项，应由实际使用者及其所属审核流程自行处理。本工具开发者不承担最终审核和行政决定责任；一切以学校正式制度、当期通知及人工审核结论为准。']
})

function selectFiles(incoming: File[]) {
  clearFeedback()
  const supported = incoming.filter(file => /\.(xlsx|xlsm|xls)$/i.test(file.name))
  if (!supported.length && incoming.length) {
    error.value = '仅支持 .xlsx、.xlsm、.xls 文件。'
    return
  }
  files.value = props.role === 'student' ? supported.slice(0, 1) : supported
}
function setFiles(event: Event) { selectFiles(Array.from((event.target as HTMLInputElement).files ?? [])) }
function dragEnter() { dragDepth.value += 1; dropActive.value = true }
function dragLeave() { dragDepth.value = Math.max(0, dragDepth.value - 1); dropActive.value = dragDepth.value > 0 }
function dropFiles(event: DragEvent) {
  dragDepth.value = 0
  dropActive.value = false
  selectFiles(Array.from(event.dataTransfer?.files ?? []))
}
function setTemplate(event: Event) { template.value = (event.target as HTMLInputElement).files?.[0] ?? null }
function remove(index: number) { files.value.splice(index, 1) }
function consentKey() { return `web-audit:disclaimer:${props.role}:v1` }
function clearFeedback() { warning.value = []; error.value = ''; requestId.value = ''; success.value = '' }
function cancelRepair() { repairSession.value = null; clearFeedback() }
function updateRepair(session: RepairSession) { repairSession.value = session }
function finishRepair(session: RepairSession) { repairSession.value = session; success.value = '修复后的表 1 和表 2 已生成，请分别下载或下载 ZIP。' }
function requestSubmit() {
  if (!files.value.length) { error.value = `请先${inputLabel.value}。`; return }
  if (localStorage.getItem(consentKey()) !== 'accepted') { disclaimerRead.value = false; showDisclaimer.value = true; return }
  void submitRequest()
}
function acceptDisclaimer() { if (disclaimerRead.value) { localStorage.setItem(consentKey(), 'accepted'); showDisclaimer.value = false; void submitRequest() } }
async function submitRequest(acceptWarnings = false) {
  clearFeedback()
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
    if (props.role === 'student' && files.value[0].name.toLowerCase().endsWith('.xlsx')) {
      const session = await createRepairSession(data)
      repairSession.value = session.status === 'ready_to_finalize'
        ? await finalizeRepairSession(session.session_id)
        : session
      return
    }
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

watch(() => props.role, () => { repairSession.value = null; files.value = []; template.value = null; clearFeedback() })
</script>

<template>
  <section class="workspace" :class="{ 'workflow-active': activeStudentWorkflow }" :key="role">
    <template v-if="!activeStudentWorkflow">
      <p class="eyebrow">{{ role === 'student' ? '学生任务' : role === 'leader' ? '班长任务' : '辅导员任务' }}</p>
      <h1>{{ title }}</h1><p v-if="hint" class="intro">{{ hint }}</p>
      <a v-if="role === 'student'" class="assistant-entry" href="/student/fill"><strong>还没有填写表1？</strong><span>使用填写助手从头录入并自动管理证明材料 →</span></a>
      <a v-if="role === 'leader'" class="assistant-entry" href="/leader/audit"><strong>需要逐份核对材料？</strong><span>打开班长本地审核工作区 →</span></a>
      <a v-if="role === 'counselor'" class="assistant-entry" href="/counselor/audit"><strong>需要审核多个班级的学生材料？</strong><span>打开辅导员本地审核工作区 →</span></a>
    </template>
    <RepairWorkspace
      v-if="role === 'student' && repairSession?.status === 'repair_fields'"
      :session="repairSession"
      @update="updateRepair"
      @finalized="finishRepair"
      @cancel="cancelRepair"
    />
    <EventWorkflow
      v-else-if="role === 'student' && repairSession && !repairSession.downloads"
      :session="repairSession"
      @update="updateRepair"
      @finalized="finishRepair"
      @cancel="cancelRepair"
    />
    <section v-else-if="role === 'student' && repairSession?.downloads" class="repair-result" aria-live="polite">
      <p class="eyebrow">生成完成</p>
      <template v-if="!repairSession.workbook_changed">
        <h2>表 2 已生成</h2>
        <div class="result-downloads"><a :href="repairSession.downloads.table2" download>下载表 2</a></div>
      </template>
      <template v-else>
        <h2>下载修复后的文件</h2>
        <p>{{ success }}</p>
        <div class="result-downloads">
          <a :href="repairSession.downloads.table1" download>下载修复后的表 1</a>
          <a :href="repairSession.downloads.table2" download>下载最终表 2</a>
          <a class="secondary-download" :href="repairSession.downloads.all" download>下载全部 ZIP</a>
        </div>
        <button class="secondary restart-button" type="button" @click="cancelRepair">处理另一份表 1</button>
      </template>
    </section>
    <div v-else class="task-area">
      <label
        class="file-drop"
        :class="{ 'drop-active': dropActive }"
        @dragenter.prevent="dragEnter"
        @dragover.prevent
        @dragleave.prevent="dragLeave"
        @drop.prevent.stop="dropFiles"
      >
        <strong>{{ inputLabel }}</strong>
        <span>{{ role === 'student' ? '.xlsx 支持在线修复；.xlsm、.xls 仍可直接生成；单个文件不超过 30 MB' : '支持 .xlsx、.xlsm、.xls；单个文件不超过 30 MB' }}</span>
        <input type="file" accept=".xlsx,.xlsm,.xls" :multiple="role !== 'student'" @change="setFiles" />
      </label>
      <ul v-if="files.length" class="file-list" aria-label="已选文件"><li v-for="(file, index) in files" :key="file.name + file.size"><span>{{ file.name }} <small>{{ Math.ceil(file.size / 1024) }} KB</small></span><button class="text-button" type="button" @click="remove(index)">移除</button></li></ul>
      <details v-if="role === 'student'"><summary>使用自定义表 2 模板（可选）</summary><input type="file" accept=".xlsx,.xlsm,.xls" @change="setTemplate" /></details>
      <label v-else class="sort-field">排序方式<select v-model="sortBy"><option value="keep">保持上传顺序</option><option value="name_pinyin">按姓名拼音</option><option value="student_id">按学号</option><option value="class_name">按班级</option><option value="major">按专业</option><option value="b_total">按 B 项总分</option><option value="c_total">按 C 项总分</option></select></label>
      <div class="feedback" aria-live="polite">
        <p v-if="loading" class="status processing">正在处理，请勿重复提交。</p>
        <div v-if="warning.length" class="status warning" role="alert"><strong>请先核对以下提示</strong><ul><li v-for="item in warning" :key="item">{{ item }}</li></ul><button class="secondary" type="button" @click="clearFeedback">返回修改</button><button type="button" @click="submitRequest(true)">仍要生成</button></div>
        <p v-if="error" class="status error" role="alert">{{ error }} <small v-if="requestId">请求 ID：{{ requestId }}</small></p>
        <p v-if="success" class="status success">{{ success }}</p>
      </div>
      <button class="primary" type="button" :disabled="loading" @click="requestSubmit">{{ loading ? '处理中…' : role === 'student' ? '开始生成' : '开始合并' }}</button>
    </div>
    <div v-if="showDisclaimer" class="dialog-backdrop" role="presentation">
      <section class="disclaimer-dialog" role="dialog" aria-modal="true" aria-labelledby="disclaimer-title">
        <p class="eyebrow">首次提交确认</p>
        <h2 id="disclaimer-title">{{ disclaimerTitle }}</h2>
        <div class="disclaimer-copy"><p v-for="paragraph in disclaimer" :key="paragraph">{{ paragraph }}</p></div>
        <label class="consent"><input v-model="disclaimerRead" type="checkbox" /> 我已阅读并理解上述免责声明</label>
        <div class="dialog-actions"><button class="secondary" type="button" @click="showDisclaimer = false">返回检查</button><button type="button" :disabled="!disclaimerRead" @click="acceptDisclaimer">同意并继续</button></div>
      </section>
    </div>
  </section>
</template>
