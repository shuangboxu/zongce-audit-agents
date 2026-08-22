<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import {
  DEFAULT_MARKER_COLOR,
  expandDetectedBox,
  markerLineWidth,
  pointInContainedImage,
  type ProofBox,
} from '../services/proof-marking'

const props = defineProps<{
  source: string
  initialBox: ProofBox | null
  outputType: 'image/png' | 'image/jpeg' | 'image/webp'
  busy?: boolean
  saveLabel: string
}>()
const emit = defineEmits<{
  cancel: []
  save: [payload: { blob: Blob; box: ProofBox; color: string }]
}>()

const canvas = ref<HTMLCanvasElement | null>(null)
const image = ref<HTMLImageElement | null>(null)
const box = ref<ProofBox | null>(null)
const color = ref(DEFAULT_MARKER_COLOR)
const drawingStart = ref<[number, number] | null>(null)
const rendering = ref(false)
const palette = [DEFAULT_MARKER_COLOR, '#F2B705', '#167C80', '#16A34A', '#9333EA', '#111827', '#FFFFFF']

function draw() {
  const target = canvas.value
  const source = image.value
  if (!target || !source) return
  const context = target.getContext('2d')
  if (!context) return
  target.width = source.naturalWidth
  target.height = source.naturalHeight
  context.imageSmoothingEnabled = true
  context.imageSmoothingQuality = 'high'
  context.drawImage(source, 0, 0)
  if (!box.value) return
  const [x, y, width, height] = box.value
  const lineWidth = markerLineWidth(target.width, target.height)
  context.strokeStyle = color.value === '#FFFFFF' ? '#111827' : '#FFFFFF'
  context.lineWidth = lineWidth + Math.max(3, Math.round(lineWidth / 2))
  context.strokeRect(x * target.width, y * target.height, width * target.width, height * target.height)
  context.strokeStyle = color.value
  context.lineWidth = lineWidth
  context.strokeRect(x * target.width, y * target.height, width * target.width, height * target.height)
}

async function loadSource() {
  rendering.value = true
  box.value = null
  await nextTick()
  const loaded = new Image()
  loaded.onload = () => {
    image.value = loaded
    box.value = props.initialBox
      ? expandDetectedBox([...props.initialBox] as ProofBox, loaded.naturalWidth, loaded.naturalHeight)
      : null
    rendering.value = false
    draw()
  }
  loaded.onerror = () => { rendering.value = false }
  loaded.src = props.source
}

watch(() => [props.source, props.initialBox] as const, loadSource, { immediate: true, deep: true })
watch(color, draw)

function point(event: PointerEvent): [number, number] {
  const target = event.currentTarget as HTMLCanvasElement
  const bounds = target.getBoundingClientRect()
  const style = window.getComputedStyle(target)
  const borderLeft = Number.parseFloat(style.borderLeftWidth) || 0
  const borderTop = Number.parseFloat(style.borderTopWidth) || 0
  return pointInContainedImage(event.clientX, event.clientY, {
    left: bounds.left + borderLeft,
    top: bounds.top + borderTop,
    width: target.clientWidth,
    height: target.clientHeight,
  }, target.width, target.height)
}

function startDrawing(event: PointerEvent) {
  const target = event.currentTarget as HTMLCanvasElement
  target.setPointerCapture(event.pointerId)
  drawingStart.value = point(event)
  box.value = [drawingStart.value[0], drawingStart.value[1], 0, 0]
  draw()
}

function updateDrawing(event: PointerEvent) {
  if (!drawingStart.value) return
  const current = point(event)
  const left = Math.min(drawingStart.value[0], current[0])
  const top = Math.min(drawingStart.value[1], current[1])
  box.value = [left, top, Math.abs(current[0] - drawingStart.value[0]), Math.abs(current[1] - drawingStart.value[1])]
  draw()
}

function finishDrawing(event: PointerEvent) {
  updateDrawing(event)
  drawingStart.value = null
  if (box.value && (box.value[2] < 0.01 || box.value[3] < 0.01)) box.value = null
  draw()
}

function save() {
  if (!canvas.value || !box.value) return
  rendering.value = true
  canvas.value.toBlob((blob) => {
    rendering.value = false
    if (blob && box.value) emit('save', { blob, box: box.value, color: color.value })
  }, props.outputType, props.outputType === 'image/jpeg' ? 0.95 : undefined)
}
</script>

<template>
  <section class="proof-marker" aria-label="标记姓名或学号">
    <header><div><strong>框选姓名或学号</strong><small>可直接拖动画出新方框；自动结果不准确时重新框选。</small></div><button class="text-action" type="button" :disabled="busy" @click="emit('cancel')">取消</button></header>
    <canvas
      ref="canvas"
      role="img"
      aria-label="证明材料标记预览，拖动鼠标或触控可重新框选"
      @pointerdown.prevent="startDrawing"
      @pointermove.prevent="updateDrawing"
      @pointerup.prevent="finishDrawing"
      @pointercancel="drawingStart = null"
    />
    <div class="proof-marker-tools">
      <div class="marker-colors" aria-label="方框颜色"><span>方框颜色</span><button v-for="item in palette" :key="item" type="button" :class="{ selected: color === item }" :style="{ '--marker-color': item }" :aria-label="`选择颜色 ${item}`" @click="color = item" /><label>自定义<input v-model="color" type="color" aria-label="自定义方框颜色"></label></div>
      <button type="button" :disabled="busy || rendering || !box" @click="save">{{ rendering ? '正在处理…' : saveLabel }}</button>
    </div>
  </section>
</template>
