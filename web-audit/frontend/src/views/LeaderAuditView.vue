<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { unzipSync } from 'fflate'
import { auditArchives } from '../api/assistant-api'
import type { AuditResult } from '../types/assistant'
import { archivesFromDirectoryFiles } from '../services/local-audit'

type LocalArchive = { file: File; members: Record<string, Uint8Array> }
type Decision = { status: 'pending' | 'approved' | 'returned'; note: string }

const files = ref<File[]>([])
const localArchives = ref<LocalArchive[]>([])
const results = ref<AuditResult[]>([])
const decisions = ref<Record<number, Decision>>({})
const selectedIndex = ref(0)
const selectedItemIndex = ref(0)
const dragging = ref(false)
const busy = ref(false)
const message = ref('')
const previewUrl = ref('')
const previewName = ref('')

const selected = computed(() => results.value[selectedIndex.value] || null)
const selectedArchive = computed(() => localArchives.value[selectedIndex.value] || null)
const selectedItem = computed(() => selected.value?.items?.[selectedItemIndex.value] || null)
const decision = computed(() => decisions.value[selectedIndex.value] || { status: 'pending', note: '' })

onBeforeUnmount(() => { if (previewUrl.value) URL.revokeObjectURL(previewUrl.value) })

function pick(next: File[]) {
  const zips = next.filter((file) => file.name.toLowerCase().endsWith('.zip'))
  if (!zips.length) return message.value = '请选择ZIP文件。'
  files.value = zips
  results.value = []
  localArchives.value = []
  decisions.value = {}
}

function onInput(event: Event) {
  pick(Array.from((event.target as HTMLInputElement).files || []))
}

async function onFolderInput(event: Event) {
  const input = event.target as HTMLInputElement
  busy.value = true
  message.value = '正在本地整理所选目录，不会上传进度文件或旧ZIP…'
  try {
    const archives = await archivesFromDirectoryFiles(Array.from(input.files || []))
    pick(archives)
    message.value = archives.length ? `已从本地目录整理 ${archives.length} 份学生材料。` : '目录中没有找到规范的表1、表2或学生ZIP。'
  } catch (error) {
    message.value = error instanceof Error ? error.message : '本地目录整理失败。'
  } finally {
    busy.value = false
    input.value = ''
  }
}

function onDrop(event: DragEvent) {
  dragging.value = false
  pick(Array.from(event.dataTransfer?.files || []))
}

async function inspect() {
  if (!files.value.length) return
  busy.value = true
  message.value = '正在临时解析ZIP并核对目录、表格和材料编号…'
  try {
    const [server, archives] = await Promise.all([
      auditArchives(files.value),
      Promise.all(files.value.map(async (file) => ({ file, members: unzipSync(new Uint8Array(await file.arrayBuffer())) }))),
    ])
    results.value = server.results
    localArchives.value = archives
    decisions.value = Object.fromEntries(server.results.map((_, index) => [index, { status: 'pending', note: '' }]))
    selectedIndex.value = 0
    selectedItemIndex.value = 0
    message.value = `检查完成：${server.summary.ok} 份通过结构检查，${server.summary.needs_review} 份需复核，${server.summary.invalid} 份无效。服务器临时文件已删除。`
  } catch (error) {
    message.value = error instanceof Error ? error.message : '审核解析失败。'
  } finally {
    busy.value = false
  }
}

function selectStudent(index: number) {
  selectedIndex.value = index
  selectedItemIndex.value = 0
  closePreview()
}

function selectItem(index: number) {
  selectedItemIndex.value = index
  closePreview()
  const firstProof = selected.value?.items?.[index]?.proof_files?.[0]
  if (firstProof) openProof(firstProof)
}

function updateDecision(field: keyof Decision, value: string) {
  const current = decisions.value[selectedIndex.value] || { status: 'pending', note: '' }
  decisions.value[selectedIndex.value] = { ...current, [field]: value } as Decision
}

function closePreview() {
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = ''
  previewName.value = ''
}

function openProof(name: string) {
  closePreview()
  const data = selectedArchive.value?.members[name]
  if (!data) return
  const suffix = name.toLowerCase()
  const type = suffix.endsWith('.pdf') ? 'application/pdf' : suffix.match(/\.(jpg|jpeg)$/) ? 'image/jpeg' : suffix.endsWith('.png') ? 'image/png' : 'application/octet-stream'
  previewUrl.value = URL.createObjectURL(new Blob([data], { type }))
  previewName.value = name
}

function downloadBlob(blob: Blob, name: string) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = name
  link.click()
  URL.revokeObjectURL(link.href)
}

function auditPayload() {
  return {
    schema_version: 1,
    saved_at: new Date().toISOString(),
    students: results.value.map((result, index) => ({
      archive: files.value[index]?.name,
      student: result.student,
      automatic_status: result.status,
      issues: result.issues,
      decision: decisions.value[index],
    })),
  }
}

async function exportAuditJson() {
  const blob = new Blob([JSON.stringify(auditPayload(), null, 2)], { type: 'application/json' })
  const picker = (window as Window & {
    showSaveFilePicker?: (options: unknown) => Promise<FileSystemFileHandle>
  }).showSaveFilePicker
  if (!picker) return downloadBlob(blob, '班级综测审核记录.json')
  try {
    const handle = await picker({
      suggestedName: '班级综测审核记录.json',
      types: [{ description: '综测审核记录', accept: { 'application/json': ['.json'] } }],
    })
    const writable = await handle.createWritable()
    await writable.write(blob)
    await writable.close()
    message.value = '审核状态和备注已保存到你选择的本地审核记录文件。'
  } catch (error) {
    if ((error as DOMException)?.name !== 'AbortError') message.value = error instanceof Error ? error.message : '审核记录保存失败。'
  }
}

function exportFeedback() {
  const quote = (value: unknown) => `"${String(value ?? '').replace(/"/g, '""')}"`
  const rows = [['姓名', '学号', '自动检查', '审核决定', '问题', '备注']]
  results.value.forEach((result, index) => rows.push([
    result.student?.name || `第${index + 1}份`, result.student?.student_id || '', result.status,
    decisions.value[index]?.status || 'pending', result.issues.join('；'), decisions.value[index]?.note || '',
  ]))
  downloadBlob(new Blob(['\uFEFF' + rows.map((row) => row.map(quote).join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' }), '班级综测审核反馈.csv')
}

async function mergeTable2() {
  const form = new FormData()
  localArchives.value.forEach((archive, index) => {
    const name = Object.keys(archive.members).find((item) => item.includes('表2：') && item.endsWith('.xlsx'))
    if (name) form.append('table2_files', new File([archive.members[name]], `table2-${index + 1}.xlsx`))
  })
  form.append('sort_by', 'student_id')
  busy.value = true
  try {
    const response = await fetch('/api/v1/leader/table2-merge', { method: 'POST', body: form })
    if (!response.ok) throw new Error((await response.json().catch(() => null))?.message || '表2合并失败。')
    downloadBlob(await response.blob(), '班级表2汇总.xlsx')
  } catch (error) {
    message.value = error instanceof Error ? error.message : '表2合并失败。'
  } finally { busy.value = false }
}
</script>

<template>
  <div class="leader-audit-page">
    <header class="audit-hero"><p class="eyebrow">班长本地审核</p><h1>主动选择学生ZIP，审核状态只保存在你的电脑</h1><p>服务器仅在单次请求中临时解析表格结构；ZIP、预览和审核决定不会形成在线审核项目。</p></header>
    <div class="audit-source-row">
      <label class="audit-drop" :class="{ active: dragging }" @dragenter.prevent="dragging = true" @dragover.prevent="dragging = true" @dragleave.prevent="dragging = false" @drop.prevent="onDrop">
        <input type="file" accept=".zip" multiple @change="onInput">
        <strong>{{ files.length ? `已选择 ${files.length} 份学生ZIP` : '将多份学生ZIP拖到这里' }}</strong><span>也可以点击选择ZIP</span>
      </label>
      <label class="audit-folder-pick"><input type="file" webkitdirectory multiple @change="onFolderInput"><strong>选择班级材料文件夹</strong><span>可包含多个学生目录；浏览器会先在本地整理为ZIP</span></label>
    </div>
    <div class="audit-start"><button type="button" :disabled="busy || !files.length" @click="inspect">{{ busy ? '正在检查…' : '开始本地/临时检查' }}</button><span>{{ message }}</span></div>

    <div v-if="results.length" class="audit-workspace">
      <aside class="audit-students">
        <button v-for="(result, index) in results" :key="index" type="button" :class="{ active: selectedIndex === index }" @click="selectStudent(index)">
          <strong>{{ result.student?.name || `第 ${index + 1} 份ZIP` }}</strong><span>{{ result.student?.student_id || files[index]?.name }}</span><small>{{ result.status === 'ok' ? '结构通过' : result.status === 'needs_review' ? `${result.issues.length} 个问题` : '文件无效' }} · {{ decisions[index]?.status || 'pending' }}</small>
        </button>
      </aside>
      <main v-if="selected" class="audit-detail">
        <header><div><h2>{{ selected.student?.name || `第 ${selectedIndex + 1} 份ZIP` }}</h2><p>{{ selected.student?.class_name }} {{ selected.student?.major }}</p></div><span :class="['audit-status', selected.status]">{{ selected.status }}</span></header>
        <section v-if="selected.issues.length" class="audit-issues"><h3>自动检查问题</h3><ul><li v-for="issue in selected.issues" :key="issue">{{ issue }}</li></ul></section>
        <section v-if="selected.categories" class="audit-categories"><article v-for="(item, key) in selected.categories" :key="key"><strong>{{ key }} · {{ item.total }}分</strong><p>{{ item.detail ? `${item.detail.split(/\r?\n/).filter(Boolean).length} 条记录` : '无记录' }}</p></article></section>
        <section v-if="selected.items?.length" class="audit-review-grid">
          <nav class="audit-item-list" aria-label="表1项目"><button v-for="(item, index) in selected.items" :key="item.proof_prefix" type="button" :class="{ active: selectedItemIndex === index }" @click="selectItem(index)"><strong>{{ item.proof_prefix }} · {{ item.category_label }}</strong><span>{{ item.fields.find((field) => ['name', 'organization'].includes(field.key))?.value || '未命名项目' }}</span><small>{{ item.proof_files.length }} 份材料</small></button></nav>
          <div v-if="selectedItem" class="audit-comparison">
            <section class="audit-item-fields"><h3>表1原始记录</h3><dl v-if="selectedItem.event_reference" class="audit-event-reference"><div><dt>对应名单赛事</dt><dd>{{ selectedItem.event_reference.catalog_event_name || '未记录' }}</dd></div><div><dt>表1填写名称</dt><dd>{{ selectedItem.event_reference.written_name || '未填写' }}</dd></div><div v-if="selectedItem.category_key === 'b2'"><dt>对应B1参与记录</dt><dd>{{ selectedItem.event_reference.linked_b1_record && selectedItem.event_reference.linked_b1_record !== '无' ? selectedItem.event_reference.linked_b1_record : selectedItem.event_reference.participation_resolution || '未关联' }}<small v-if="selectedItem.event_reference.association_source"> · {{ selectedItem.event_reference.association_source }}</small></dd></div><div v-else-if="selectedItem.category_key === 'b1' && selectedItem.event_reference.linked_b2_records && selectedItem.event_reference.linked_b2_records !== '无'"><dt>对应B2获奖记录</dt><dd>{{ selectedItem.event_reference.linked_b2_records }}<small v-if="selectedItem.event_reference.association_source"> · {{ selectedItem.event_reference.association_source }}</small></dd></div><div><dt>赛事名单状态</dt><dd>{{ selectedItem.event_reference.status === 'matched' ? '已关联赛事名单' : '未收录，申请新增' }}<small v-if="selectedItem.event_reference.catalog_version"> · {{ selectedItem.event_reference.catalog_version }}</small></dd></div></dl><table><tbody><tr v-for="field in selectedItem.fields" :key="field.key"><th>{{ field.label }}</th><td>{{ field.value || '未填写' }}</td></tr></tbody></table></section>
            <section class="audit-proofs"><h3>对应证明材料</h3><p v-if="!selectedItem.proof_files.length" class="inline-warning">没有找到与 {{ selectedItem.proof_prefix }} 对应的材料。</p><div class="proof-buttons"><button v-for="name in selectedItem.proof_files" :key="name" type="button" @click="openProof(name)">{{ name.replace('证明材料/', '') }}</button></div><div v-if="previewUrl" class="audit-preview"><header><span>{{ previewName }}</span><button type="button" @click="closePreview">关闭</button></header><img v-if="/\.(jpg|jpeg|png|webp)$/i.test(previewName)" :src="previewUrl" alt="证明材料"><iframe v-else-if="previewName.toLowerCase().endsWith('.pdf')" :src="previewUrl" title="PDF证明材料"></iframe><a v-else :href="previewUrl" target="_blank" rel="noreferrer">在本地打开文件</a></div></section>
          </div>
        </section>
        <details v-if="selected.proof_files?.length" class="audit-all-proofs"><summary>全部材料（{{ selected.proof_files.length }}）</summary><div class="proof-buttons"><button v-for="name in selected.proof_files" :key="name" type="button" @click="openProof(name)">{{ name.replace('证明材料/', '') }}</button></div></details>
        <section class="audit-decision"><h3>审核决定</h3><div><button type="button" :class="{ selected: decision.status === 'approved' }" @click="updateDecision('status', 'approved')">通过</button><button type="button" :class="{ selected: decision.status === 'returned' }" @click="updateDecision('status', 'returned')">退回修改</button><button type="button" :class="{ selected: decision.status === 'pending' }" @click="updateDecision('status', 'pending')">未审核</button></div><label><span>备注</span><textarea :value="decision.note" rows="3" @input="updateDecision('note', ($event.target as HTMLTextAreaElement).value)"></textarea></label></section>
      </main>
    </div>
    <div v-if="results.length" class="audit-export"><button type="button" @click="exportAuditJson">导出本地审核记录</button><button class="secondary-action" type="button" @click="exportFeedback">导出问题反馈</button><button class="secondary-action" type="button" :disabled="busy" @click="mergeTable2">导出班级合并表2</button></div>
  </div>
</template>
