<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { FillProject, ProjectEntry, ProofLocationCandidate, ProofOcrJob, ProofReference } from '../types/assistant'
import { analyzeProofDocument, cancelProofDocumentOcr, enqueueProofDocumentOcr, getProofDocumentOcr, locateProofImage } from '../api/assistant-api'
import { addProofFiles, moveProof, overwriteProofImage, proofFile, removeProof, replaceProofFile, reuseProofFiles } from '../services/proof-manager'
import ProofMarker from './ProofMarker.vue'

const props = defineProps<{
  project: FillProject
  entry: ProjectEntry
  directory: FileSystemDirectoryHandle | null
}>()
const emit = defineEmits<{ changed: []; error: [message: string] }>()
const dragging = ref(false)
const busy = ref(false)
const previews = ref<Record<string, string>>({})
const linkedProofName = ref('')
const reuseTargetIds = ref<string[]>([])
const reuseMessage = ref('')
const markingMessage = ref('')
const ocrOffer = ref<{
  item: ProofReference
  pageCount: number
  maxPages: number
  startPage: number
  requestedPages: number
} | null>(null)
const ocrJob = ref<ProofOcrJob | null>(null)
let ocrPollTimer: number | null = null
const marking = ref<{
  kind: 'image' | 'document'
  item: ProofReference
  source: string
  candidates: ProofLocationCandidate[]
  selected: number
  method?: 'ocr' | 'document_text'
} | null>(null)
const selectedCandidate = computed(() => marking.value?.candidates[marking.value.selected] || null)
const availableProofs = computed(() => {
  const result = new Map<string, ProofReference>()
  Object.values(props.project.entries).flat().forEach((entry) => {
    if (entry.id !== props.entry.id) entry.proofs.forEach((proof) => result.set(proof.name, proof))
  })
  return [...result.values()]
})
const reuseTargets = computed(() => {
  const labels: Record<string, string> = {
    b1: 'B1', b2: 'B2赛事', academic: 'B2学术', c1: 'C1', c2: 'C2', c3: 'C3', c4: 'C4',
  }
  const sourceHashes = new Set(props.entry.proofs.map((proof) => proof.sha256).filter(Boolean))
  return Object.entries(props.project.entries).flatMap(([category, entries]) => entries
    .filter((entry) => entry.id !== props.entry.id && !entry.excluded_from_scoring)
    .map((entry, index) => ({
      entry,
      label: `${labels[category] || category.toUpperCase()}-${index + 1}`,
      name: String(entry.values.name || entry.values.organization || '未命名项目'),
    })))
    .filter((target) => ![...sourceHashes].every((hash) => target.entry.proofs.some((proof) => proof.sha256 === hash)))
})

function releasePreviews() {
  Object.values(previews.value).forEach((url) => URL.revokeObjectURL(url))
  previews.value = {}
}

async function refreshPreviews() {
  releasePreviews()
  if (!props.directory) return
  const next: Record<string, string> = {}
  for (const proof of props.entry.proofs) {
    try { next[proof.name] = URL.createObjectURL(await proofFile(props.directory, proof.name)) } catch { /* missing file is reported before generation */ }
  }
  previews.value = next
}

watch(() => props.entry.proofs.map((item) => item.name).join('|'), refreshPreviews, { immediate: true })
function clearOcrPoll() {
  if (ocrPollTimer !== null) window.clearTimeout(ocrPollTimer)
  ocrPollTimer = null
}

function abandonOcrJob() {
  clearOcrPoll()
  if (ocrJob.value && ['queued', 'running'].includes(ocrJob.value.status)) {
    void cancelProofDocumentOcr(ocrJob.value.job_id).catch(() => undefined)
  }
  ocrJob.value = null
  ocrOffer.value = null
}

watch(() => props.entry.id, () => {
  abandonOcrJob()
  reuseTargetIds.value = []
  reuseMessage.value = ''
  marking.value = null
  markingMessage.value = ''
})
onBeforeUnmount(() => { abandonOcrJob(); releasePreviews() })

async function add(files: File[]) {
  if (!props.directory) {
    emit('error', '材料需要写入本地项目文件夹，请先使用支持文件夹访问的 Edge 或 Chrome。')
    return
  }
  busy.value = true
  try {
    await addProofFiles(props.directory, props.project, props.entry, files)
    await refreshPreviews()
    emit('changed')
  } catch (error) {
    emit('error', error instanceof Error ? error.message : '材料写入失败。')
  } finally {
    busy.value = false
  }
}

function onDrop(event: DragEvent) {
  dragging.value = false
  add(Array.from(event.dataTransfer?.files || []))
}

function onPick(event: Event) {
  const input = event.target as HTMLInputElement
  add(Array.from(input.files || []))
  input.value = ''
}

async function remove(item: ProofReference) {
  if (!props.directory || !window.confirm(`删除材料 ${item.name}？此操作会同时删除本地文件。`)) return
  busy.value = true
  try {
    await removeProof(props.directory, props.project, props.entry, item)
    await refreshPreviews()
    emit('changed')
  } catch (error) {
    emit('error', error instanceof Error ? error.message : '材料删除失败。')
  } finally {
    busy.value = false
  }
}

async function replace(item: ProofReference, event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!props.directory || !file) return
  busy.value = true
  try {
    await replaceProofFile(props.directory, props.project, props.entry, item, file)
    await refreshPreviews()
    emit('changed')
  } catch (error) {
    emit('error', error instanceof Error ? error.message : '材料替换失败。')
  } finally { busy.value = false }
}

async function move(item: ProofReference, direction: -1 | 1) {
  if (!props.directory) return
  busy.value = true
  try {
    await moveProof(props.directory, props.project, props.entry, item, direction)
    await refreshPreviews()
    emit('changed')
  } catch (error) {
    emit('error', error instanceof Error ? error.message : '材料顺序调整失败。')
  } finally { busy.value = false }
}

async function linkExisting() {
  if (!props.directory || !linkedProofName.value) return
  busy.value = true
  try {
    const source = await proofFile(props.directory, linkedProofName.value)
    await addProofFiles(props.directory, props.project, props.entry, [source])
    linkedProofName.value = ''
    await refreshPreviews()
    emit('changed')
  } catch (error) {
    emit('error', error instanceof Error ? error.message : '关联材料失败。')
  } finally { busy.value = false }
}

async function reuseToSelected() {
  if (!props.directory || !reuseTargetIds.value.length || !props.entry.proofs.length) return
  const selected = new Set(reuseTargetIds.value)
  const targets = reuseTargets.value.filter((target) => selected.has(target.entry.id))
  const sourceProofs = [...props.entry.proofs]
  busy.value = true
  reuseMessage.value = ''
  try {
    let copied = 0
    for (const target of targets) {
      copied += await reuseProofFiles(props.directory, props.project, props.entry, target.entry, sourceProofs)
    }
    reuseTargetIds.value = []
    reuseMessage.value = copied
      ? `已将 ${copied} 份材料复用到 ${targets.length} 个项目，并自动规范命名。`
      : '所选项目已包含相同材料。'
    emit('changed')
  } catch (error) {
    emit('error', error instanceof Error ? error.message : '材料复用失败。')
  } finally {
    busy.value = false
  }
}

function readableSize(size: number): string {
  return size < 1024 * 1024 ? `${Math.ceil(size / 1024)} KB` : `${(size / 1024 / 1024).toFixed(1)} MB`
}

function isImage(item: ProofReference): boolean {
  return item.type.startsWith('image/') || /\.(jpg|jpeg|png|webp)$/i.test(item.name)
}

function isDocument(item: ProofReference): boolean {
  return /\.(pdf|doc|docx)$/i.test(item.name)
}

function markerOutputType(item: ProofReference): 'image/png' | 'image/jpeg' | 'image/webp' {
  if (/\.webp$/i.test(item.name)) return 'image/webp'
  if (/\.jpe?g$/i.test(item.name)) return 'image/jpeg'
  return 'image/png'
}

function identityTargetLabel(): string {
  const targets = []
  if (props.project.student.name.trim()) targets.push('姓名')
  if (props.project.student.student_id.trim()) targets.push('学号')
  return targets.join('或') || '姓名或学号'
}

function documentNotFoundMessage(item: ProofReference, hasTextLayer: boolean, ocrAvailable = false): string {
  const targets = identityTargetLabel()
  if (hasTextLayer) return `未在 ${item.name} 的文字层中找到${targets}，请自行查找并核对。`
  if (/\.pdf$/i.test(item.name)) {
    const action = ocrAvailable ? '可以选择下方页码范围进行OCR查找。' : `服务器当前无法对该PDF执行OCR，请自行查找${targets}所在位置。`
    return `检测到 ${item.name} 没有可搜索的文字层，属于纯图片或扫描型 PDF。${action}`
  }
  return `检测到 ${item.name} 没有可搜索的文字层，可能是仅包含图片的文档。请自行查找${targets}所在位置。`
}

function manualMark(item: ProofReference) {
  const source = previews.value[item.name]
  if (!source) return
  markingMessage.value = ''
  marking.value = { kind: 'image', item, source, candidates: [], selected: 0 }
}

async function locateImage(item: ProofReference) {
  if (!props.directory || !previews.value[item.name]) return
  busy.value = true
  markingMessage.value = ''
  try {
    const file = await proofFile(props.directory, item.name)
    const result = await locateProofImage(file, props.project.student.name, props.project.student.student_id)
    marking.value = { kind: 'image', item, source: previews.value[item.name], candidates: result.candidates, selected: 0 }
    if (!result.candidates.length) markingMessage.value = '未自动找到姓名或学号，请手动框选。'
  } catch (error) {
    marking.value = { kind: 'image', item, source: previews.value[item.name], candidates: [], selected: 0 }
    markingMessage.value = error instanceof Error ? `${error.message}请手动框选。` : '未自动找到位置，请手动框选。'
  } finally {
    busy.value = false
  }
}

async function analyzeDocument(item: ProofReference) {
  if (!props.directory) return
  busy.value = true
  markingMessage.value = ''
  abandonOcrJob()
  try {
    const file = await proofFile(props.directory, item.name)
    const result = await analyzeProofDocument(file, props.project.student.name, props.project.student.student_id)
    if (!result.candidates.length) {
      marking.value = null
      const available = result.text_layer === false && result.ocr_available === true && /\.pdf$/i.test(item.name)
      if (available) {
        const pageCount = Math.max(1, result.page_count || 1)
        const maxPages = Math.max(1, result.ocr_max_pages || 1)
        ocrOffer.value = {
          item, pageCount, maxPages, startPage: 1,
          requestedPages: Math.min(pageCount, maxPages),
        }
      }
      markingMessage.value = documentNotFoundMessage(item, result.text_layer === true, available)
      return
    }
    marking.value = {
      kind: 'document', item,
      source: result.candidates[0].image_data_url || '',
      candidates: result.candidates, selected: 0, method: 'document_text',
    }
  } catch (error) {
    emit('error', error instanceof Error ? error.message : '文档截图生成失败。')
  } finally {
    busy.value = false
  }
}

function scheduleOcrPoll() {
  clearOcrPoll()
  ocrPollTimer = window.setTimeout(() => { void pollDocumentOcr() }, 1000)
}

async function pollDocumentOcr() {
  if (!ocrJob.value || !ocrOffer.value) return
  try {
    const result = await getProofDocumentOcr(ocrJob.value.job_id)
    ocrJob.value = result
    if (result.status === 'queued') {
      markingMessage.value = `扫描PDF OCR正在排队，当前第 ${result.queue_position || 1} 位。可以继续等待或取消。`
      scheduleOcrPoll()
      return
    }
    if (result.status === 'running') {
      markingMessage.value = `正在OCR查找${identityTargetLabel()}，已处理 ${result.processed_pages} / ${result.total_pages} 页。`
      scheduleOcrPoll()
      return
    }
    clearOcrPoll()
    if (result.status === 'completed' && result.candidates?.length) {
      const offer = ocrOffer.value
      marking.value = {
        kind: 'document', item: offer.item,
        source: result.candidates[0].image_data_url || '',
        candidates: result.candidates, selected: 0, method: 'ocr',
      }
      ocrOffer.value = null
      markingMessage.value = `OCR已找到${identityTargetLabel()}，请核对方框后生成截图。`
    } else if (result.status === 'completed') {
      markingMessage.value = `OCR未在所选页面中找到${identityTargetLabel()}，请调整页码范围重试或自行查找。`
    } else {
      markingMessage.value = result.message || 'PDF OCR任务未完成，请稍后重试或自行查找。'
    }
    ocrJob.value = null
  } catch (error) {
    clearOcrPoll()
    ocrJob.value = null
    markingMessage.value = error instanceof Error ? error.message : '无法查询PDF OCR状态。'
  }
}

async function startDocumentOcr() {
  if (!props.directory || !ocrOffer.value || ocrJob.value) return
  const offer = ocrOffer.value
  const startPage = Math.min(offer.pageCount, Math.max(1, Math.round(offer.startPage)))
  const maximum = Math.min(offer.maxPages, offer.pageCount - startPage + 1)
  const requestedPages = Math.min(maximum, Math.max(1, Math.round(offer.requestedPages)))
  offer.startPage = startPage
  offer.requestedPages = requestedPages
  busy.value = true
  try {
    const file = await proofFile(props.directory, offer.item.name)
    ocrJob.value = await enqueueProofDocumentOcr(
      file, props.project.student.name, props.project.student.student_id, startPage, requestedPages,
    )
    markingMessage.value = `扫描PDF OCR已进入队列，当前第 ${ocrJob.value.queue_position || 1} 位。`
    await pollDocumentOcr()
  } catch (error) {
    markingMessage.value = error instanceof Error ? error.message : '扫描PDF OCR提交失败。'
  } finally {
    busy.value = false
  }
}

async function cancelDocumentOcr() {
  if (!ocrJob.value) return
  const jobId = ocrJob.value.job_id
  clearOcrPoll()
  try {
    await cancelProofDocumentOcr(jobId)
    markingMessage.value = 'PDF OCR任务已取消，临时上传将被删除。'
  } catch (error) {
    markingMessage.value = error instanceof Error ? error.message : '取消PDF OCR失败。'
  } finally {
    ocrJob.value = null
  }
}

function selectCandidate(index: number) {
  if (!marking.value) return
  marking.value.selected = index
  if (marking.value.kind === 'document') marking.value.source = marking.value.candidates[index].image_data_url || ''
}

async function saveMark(payload: { blob: Blob; box: [number, number, number, number]; color: string }) {
  if (!props.directory || !marking.value) return
  const session = marking.value
  const candidate = session.candidates[session.selected]
  const target = candidate?.target || 'manual'
  const method = candidate ? (session.method || (session.kind === 'document' ? 'document_text' : 'ocr')) : 'manual'
  busy.value = true
  try {
    if (session.kind === 'image') {
      if (!window.confirm(`将方框写入并替换 ${session.item.name}？替换后方框会成为图片内容。`)) return
      const file = new File([payload.blob], session.item.name, { type: markerOutputType(session.item) })
      await overwriteProofImage(props.directory, session.item, file, {
        method, target, color: payload.color, box: payload.box,
      })
    } else {
      const before = props.entry.proofs.length
      const file = new File([payload.blob], '标记截图.png', { type: 'image/png' })
      await addProofFiles(props.directory, props.project, props.entry, [file])
      const added = props.entry.proofs[before]
      if (added) added.marking = {
        method, target, color: payload.color, box: payload.box,
        source_name: session.item.name, source_sha256: session.item.sha256,
      }
    }
    marking.value = null
    markingMessage.value = ''
    await refreshPreviews()
    emit('changed')
  } catch (error) {
    emit('error', error instanceof Error ? error.message : '标记保存失败。')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="proof-section" aria-label="证明材料">
    <div class="proof-heading"><strong>证明材料</strong><span>{{ entry.proofs.length }} 份</span></div>
    <label
      class="proof-drop"
      :class="{ active: dragging, disabled: busy || !directory }"
      @dragenter.prevent="dragging = true"
      @dragover.prevent="dragging = true"
      @dragleave.prevent="dragging = false"
      @drop.prevent="onDrop"
    >
      <input :disabled="busy || !directory" type="file" multiple accept=".pdf,.jpg,.jpeg,.png,.webp,.doc,.docx,.xls,.xlsx" @change="onPick">
      <span>{{ busy ? '正在写入本地…' : '拖入材料，或点击选择文件' }}</span>
      <small>文件立即写入“证明材料”目录，并按当前项目顺序规范命名</small>
    </label>
    <div v-if="availableProofs.length && directory" class="proof-link-existing"><select v-model="linkedProofName"><option value="" disabled hidden>关联已有材料（将复制一份）</option><option v-for="item in availableProofs" :key="item.name" :value="item.name">{{ item.name }} · {{ item.original_name }}</option></select><button type="button" :disabled="!linkedProofName || busy" @click="linkExisting">关联</button></div>
    <details v-if="entry.proofs.length && reuseTargets.length && directory" class="proof-batch-reuse">
      <summary>将本项材料复用到其他项目</summary>
      <p>只需上传一次；勾选多个目标后，系统会复制材料并按各项目编号规范命名。</p>
      <div class="proof-reuse-targets">
        <label v-for="target in reuseTargets" :key="target.entry.id"><input v-model="reuseTargetIds" type="checkbox" :value="target.entry.id" :disabled="busy"><span><strong>{{ target.label }}</strong><small>{{ target.name }}</small></span></label>
      </div>
      <button type="button" :disabled="busy || !reuseTargetIds.length" @click="reuseToSelected">复用到所选项目</button>
    </details>
    <p v-if="reuseMessage" class="proof-reuse-message" role="status">{{ reuseMessage }}</p>
    <div v-if="entry.proofs.length" class="proof-list">
      <article v-for="(item, index) in entry.proofs" :key="item.name" class="proof-item">
        <a v-if="previews[item.name]" :href="previews[item.name]" target="_blank" rel="noreferrer" class="proof-preview">
          <img v-if="isImage(item)" :src="previews[item.name]" alt="材料缩略图">
          <span v-else>{{ item.name.toLowerCase().endsWith('.pdf') ? 'PDF' : '文件' }}</span>
        </a>
        <div><strong>{{ item.name }}</strong><small>{{ item.original_name || '本地材料' }} · {{ readableSize(item.size) }} · SHA-256 {{ item.sha256.slice(0, 10) }}…</small><small v-if="item.marking" class="proof-marked">已标记{{ item.marking.target === 'name' ? '姓名' : item.marking.target === 'student_id' ? '学号' : '位置' }}</small></div>
        <div class="proof-item-actions"><button v-if="isImage(item)" class="text-action" type="button" :disabled="busy" @click="locateImage(item)">自动查找</button><button v-if="isImage(item)" class="text-action" type="button" :disabled="busy" @click="manualMark(item)">手动标记</button><button v-if="isDocument(item)" class="text-action" type="button" :disabled="busy" @click="analyzeDocument(item)">生成标记截图</button><button class="text-action" type="button" :disabled="busy || index === 0" @click="move(item, -1)">上移</button><button class="text-action" type="button" :disabled="busy || index === entry.proofs.length - 1" @click="move(item, 1)">下移</button><label class="text-action">替换<input type="file" accept=".pdf,.jpg,.jpeg,.png,.webp,.doc,.docx,.xls,.xlsx" :disabled="busy" @change="replace(item, $event)"></label><button class="danger-text" type="button" :disabled="busy" @click="remove(item)">删除</button></div>
      </article>
    </div>
    <p v-if="markingMessage" class="proof-marking-message" role="status" aria-live="polite">{{ markingMessage }}</p>
    <div v-if="ocrOffer" class="proof-ocr-controls" aria-label="扫描PDF OCR设置">
      <template v-if="!ocrJob">
        <label><span>起始页</span><input v-model.number="ocrOffer.startPage" type="number" min="1" :max="ocrOffer.pageCount"></label>
        <label><span>识别页数</span><input v-model.number="ocrOffer.requestedPages" type="number" min="1" :max="Math.min(ocrOffer.maxPages, ocrOffer.pageCount - ocrOffer.startPage + 1)"></label>
        <span>共 {{ ocrOffer.pageCount }} 页，单次最多 {{ ocrOffer.maxPages }} 页</span>
        <button type="button" :disabled="busy" @click="startDocumentOcr">排队进行 OCR 查找</button>
      </template>
      <template v-else>
        <span>{{ ocrJob.status === 'queued' ? `排队第 ${ocrJob.queue_position || 1} 位` : `已处理 ${ocrJob.processed_pages} / ${ocrJob.total_pages} 页` }}</span>
        <button class="secondary-action" type="button" @click="cancelDocumentOcr">取消 OCR</button>
      </template>
    </div>
    <div v-if="marking && marking.candidates.length > 1" class="proof-candidates"><span>选择匹配位置</span><button v-for="(candidate, index) in marking.candidates" :key="`${candidate.page || 0}-${index}`" type="button" :class="{ selected: marking.selected === index }" @click="selectCandidate(index)">{{ candidate.target === 'name' ? '姓名' : '学号' }}{{ candidate.page ? ` · 第${candidate.page}页` : candidate.confidence !== undefined ? ` · ${candidate.confidence.toFixed(0)}%` : '' }}</button></div>
    <ProofMarker
      v-if="marking && marking.source"
      :key="`${marking.item.name}-${marking.selected}`"
      :source="marking.source"
      :initial-box="selectedCandidate?.box || null"
      :output-type="marking.kind === 'document' ? 'image/png' : markerOutputType(marking.item)"
      :busy="busy"
      :save-label="marking.kind === 'document' ? '生成并保存截图' : '写入并替换原图'"
      @cancel="marking = null; markingMessage = ''"
      @save="saveMark"
    />
  </section>
</template>
