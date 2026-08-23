<script setup lang="ts">
import { computed, ref } from 'vue'
import type { AssistantSchema, CatalogEvent, FillProject, WorkspaceMode } from '../types/assistant'
import { generateAssistantFiles } from '../api/assistant-api'
import { buildLocalArchive, downloadServerBundle, generatedOutputsExist, outputNames, saveServerWorkbooks } from '../services/generation'
import { checkProofFiles } from '../services/proof-manager'
import { categoryScore, validateProject } from '../services/project-scoring'
import { loadCustomTemplateSet } from '../services/template-manager'
import C3CatalogReview from './C3CatalogReview.vue'
import { associateExactC3Entries } from '../services/c3-catalog-review'

const props = defineProps<{
  schema: AssistantSchema
  project: FillProject
  events: CatalogEvent[]
  directory: FileSystemDirectoryHandle | null
  mode: WorkspaceMode
}>()
const emit = defineEmits<{
  changed: []
  error: [message: string]
  navigate: [path: string]
  changeTemplate: []
}>()
const proofIssues = ref<string[]>([])
const busy = ref(false)
const progress = ref('')
const progressPercent = ref(0)
const success = ref('')
let controller: AbortController | null = null

const problems = computed(() => {
  const issues = validateProject(props.schema, props.project)
  for (const category of props.schema.categories) {
    props.project.entries[category.key].forEach((entry, index) => {
      if (entry.excluded_from_scoring) return
      if (String(entry.values.proof_status || '').startsWith('有') && !entry.proofs.length) {
        issues.push({ path: `entries.${category.key}.${index}.proofs`, message: `${category.short_label}第${index + 1}项声明有证明，但还没有材料文件` })
      }
      if (category.key === 'b2' && entry.catalog_event_id && !entry.b1_resolution && !entry.linked_b1_id
        && !props.project.entries.b1.some((item) => item.catalog_event_id === entry.catalog_event_id)) {
        issues.push({ path: `entries.b2.${index}.b1_resolution`, message: `B2第${index + 1}项尚未处理对应的B1参与记录` })
      }
    })
  }
  return issues
})
const names = computed(() => outputNames(props.project))
const proofCount = computed(() => Object.values(props.project.entries).flat().filter((entry) => !entry.excluded_from_scoring).reduce((sum, entry) => sum + entry.proofs.length, 0))
const proofBytes = computed(() => Object.values(props.project.entries).flat().filter((entry) => !entry.excluded_from_scoring).flatMap((entry) => entry.proofs).reduce((sum, proof) => sum + proof.size, 0))
const previewScores = computed(() => {
  const b1 = categoryScore(props.schema, props.project, 'b1')
  const b2 = Math.min(100, categoryScore(props.schema, props.project, 'b2') + categoryScore(props.schema, props.project, 'academic'))
  const c1 = categoryScore(props.schema, props.project, 'c1')
  const c2 = categoryScore(props.schema, props.project, 'c2')
  const c3 = categoryScore(props.schema, props.project, 'c3')
  const c4 = categoryScore(props.schema, props.project, 'c4')
  return {
    b1_total: b1, b2_total: b2, b_total: Math.min(100, b1 + b2),
    c1_total: c1, c2_total: c2, c3_total: c3, c4_total: c4,
    c_total: Math.min(100, c1 + c2 + c3 + c4),
  }
})
const scoreRows = computed(() => [
  { key: 'B1', value: previewScores.value.b1_total, total: false },
  { key: 'B2', value: previewScores.value.b2_total, total: false },
  { key: 'B类总分', value: previewScores.value.b_total, total: true },
  { key: 'C1', value: previewScores.value.c1_total, total: false },
  { key: 'C2', value: previewScores.value.c2_total, total: false },
  { key: 'C3', value: previewScores.value.c3_total, total: false },
  { key: 'C4', value: previewScores.value.c4_total, total: false },
  { key: 'C类总分', value: previewScores.value.c_total, total: true },
])

function scoreText(score: number): string {
  return score.toFixed(2).replace(/\.00$/, '').replace(/(\.\d)0$/, '$1')
}

function setProgress(message: string, percent: number) {
  progress.value = message
  progressPercent.value = percent
}

async function checkMaterials(): Promise<boolean> {
  proofIssues.value = []
  if (props.directory) proofIssues.value = await checkProofFiles(props.directory, props.project)
  return proofIssues.value.length === 0
}

async function generate() {
  success.value = ''
  if (associateExactC3Entries(props.project, props.events)) emit('changed')
  if (problems.value.length) return emit('error', '请先处理检查清单中的问题。')
  if (!await checkMaterials()) return emit('error', '本地证明材料有变化或缺失，请先修复。')
  const hasExistingOutput = Boolean(props.project.generation) || Boolean(props.directory && await generatedOutputsExist(props.directory, props.project))
  const allowOverwrite = !hasExistingOutput || window.confirm(`将覆盖 ${names.value.table1}、${names.value.table2} 和 ${names.value.archive}，继续吗？`)
  if (!allowOverwrite) return
  busy.value = true
  controller = new AbortController()
  try {
    setProgress('正在临时上传结构化填写数据和所选模板…', 15)
    const templates = props.directory ? await loadCustomTemplateSet(props.directory, props.project) : {}
    if (props.project.custom_templates && !props.directory) throw new Error('自定义模板项目需要从原本地文件夹生成。')
    const response = await generateAssistantFiles(props.project, templates, previewScores.value, controller.signal)
    setProgress('服务器已复算分数并生成表1、表2。', 40)
    if (!props.directory) {
      setProgress('正在准备下载…', 80)
      await downloadServerBundle(props.project, response)
      progressPercent.value = 100
      success.value = '已下载只含表1和表2的ZIP。请同时导出项目JSON保存进度。'
      return
    }
    setProgress('正在把表1、表2写入本地项目文件夹…', 45)
    const workbooks = await saveServerWorkbooks(props.directory, props.project, response, controller.signal, (percent) => { progressPercent.value = percent })
    setProgress(`正在本地组装 ${names.value.archive}（材料不会上传）…`, 65)
    const archive = await buildLocalArchive(props.directory, props.project, workbooks, true, controller.signal, (percent) => { progressPercent.value = percent })
    const mutableProject = props.project
    mutableProject.generation = {
      generated_at: new Date().toISOString(),
      table1_sha256: archive.table1Hash,
      table2_sha256: archive.table2Hash,
      archive_sha256: archive.archiveHash,
    }
    emit('changed')
    success.value = `已生成 ${archive.fileCount} 个文件，约 ${(archive.totalBytes / 1024 / 1024).toFixed(1)} MB。`
  } catch (error) {
    if ((error as DOMException)?.name === 'AbortError') success.value = '已取消。本地文件流已中止，可重新生成。'
    else emit('error', error instanceof Error ? error.message : '生成失败。')
  } finally {
    busy.value = false
    progress.value = ''
    progressPercent.value = 0
    controller = null
  }
}

function cancel() {
  controller?.abort()
}
</script>

<template>
  <section class="generation-panel">
    <header class="category-heading"><div><p class="section-kicker">最后一步</p><h2>检查与生成</h2></div></header>

    <section class="audit-score-summary generation-score-summary" aria-labelledby="generation-score-title">
      <header><strong id="generation-score-title">分类得分</strong></header>
      <div><article v-for="row in scoreRows" :key="row.key" :class="{ total: row.total }"><strong>{{ row.key }}</strong><span><b>{{ scoreText(row.value) }}</b> 分</span></article></div>
    </section>

    <div class="generation-grid">
      <section>
        <h3>检查结果</h3>
        <p v-if="!problems.length && !proofIssues.length" class="check-success">字段检查通过</p>
        <ol v-else class="problem-list"><li v-for="item in problems" :key="item.path"><span>{{ item.message }}</span><button class="text-action" type="button" @click="emit('navigate', item.path)">去修改</button></li><li v-for="item in proofIssues" :key="item"><span>{{ item }}</span><button class="text-action" type="button" @click="emit('navigate', 'materials')">去处理</button></li></ol>
        <button class="secondary-action" type="button" :disabled="busy || !directory" @click="checkMaterials">重新检查本地材料</button>
      </section>
      <section>
        <h3>输出清单</h3>
        <ul class="output-list"><li>{{ names.table1 }}</li><li>{{ names.table2 }}</li><li>证明材料/（{{ proofCount }} 份，{{ (proofBytes / 1024 / 1024).toFixed(1) }} MB）</li><li>{{ names.archive }}</li></ul>
      </section>
    </div>

    <C3CatalogReview :schema="schema" :project="project" :events="events" :directory="directory" @changed="emit('changed')" @error="emit('error', $event)" @navigate="emit('navigate', $event)" />

    <section class="current-template">
      <div><strong>当前项目模板</strong><span v-if="project.template_selection?.source === 'custom'">自定义 · {{ project.custom_templates?.table1?.name }} · {{ project.custom_templates?.table2?.name }}</span><span v-else>默认 {{ project.template_version }}</span><button v-if="mode === 'folder'" class="text-action" type="button" :disabled="busy" @click="emit('changeTemplate')">更换模板</button></div>
      <small>适用年级：{{ project.template_selection?.grades.join('、') || project.student.grade }} · 统计学期：{{ project.template_selection?.terms.join('、') || project.student.term }}</small>
    </section>

    <div class="privacy-strip"><strong>本次会上传：</strong>结构化填写数据和你主动选择的模板。证明材料不上传。服务器在独立临时目录生成文件，响应结束前删除全部中间文件，不写入数据库或云端存档。</div>
    <div v-if="progress" class="generation-progress" role="status"><progress :value="progressPercent" max="100"></progress><span>{{ progress }}</span><strong>{{ progressPercent }}%</strong></div>
    <div v-if="success" class="check-success" role="status">{{ success }}</div>
    <div class="generation-actions"><button v-if="busy" class="secondary-action" type="button" @click="cancel">取消</button><button type="button" :disabled="busy || problems.length > 0" @click="generate">{{ busy ? '正在生成…' : mode === 'folder' ? '生成表1、表2和本地ZIP' : '生成并下载表1表2' }}</button></div>
  </section>
</template>
