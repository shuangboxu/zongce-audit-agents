<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { finalizeRepairSession, RequestError, updateRepairIssue } from '../api/table2-api'
import type { RepairIssue, RepairSession } from '../types/api'

const props = defineProps<{ session: RepairSession }>()
const emit = defineEmits<{
  update: [session: RepairSession]
  finalized: [session: RepairSession]
  cancel: []
}>()

const value = ref('')
const busy = ref(false)
const error = ref('')
const pendingIssues = computed(() => props.session.issues.filter(issue => issue.status === 'pending'))
const skippedIssues = computed(() => props.session.issues.filter(issue => issue.status === 'skipped'))
const currentIssue = computed<RepairIssue | null>(() => pendingIssues.value[0] ?? null)
const processed = computed(() => props.session.counts.fixed + props.session.counts.skipped)
const progress = computed(() => props.session.counts.total ? Math.round(processed.value / props.session.counts.total * 100) : 100)

watch(currentIssue, issue => { value.value = issue?.current_value ?? ''; error.value = '' }, { immediate: true })

async function apply(action: 'set' | 'skip') {
  if (!currentIssue.value) return
  busy.value = true
  error.value = ''
  try {
    const result = await updateRepairIssue(
      props.session.session_id,
      currentIssue.value.issue_id,
      action,
      action === 'set' ? value.value : undefined,
    )
    emit('update', result)
  } catch (caught) {
    error.value = caught instanceof RequestError ? caught.body.message : '网络连接失败，请稍后重试。'
  } finally { busy.value = false }
}

async function restore(issue: RepairIssue) {
  busy.value = true
  error.value = ''
  try { emit('update', await updateRepairIssue(props.session.session_id, issue.issue_id, 'unskip')) }
  catch (caught) { error.value = caught instanceof RequestError ? caught.body.message : '网络连接失败，请稍后重试。' }
  finally { busy.value = false }
}

async function finalize() {
  busy.value = true
  error.value = ''
  try {
    const result = await finalizeRepairSession(props.session.session_id)
    emit('finalized', result)
  } catch (caught) {
    error.value = caught instanceof RequestError ? caught.body.message : '网络连接失败，请稍后重试。'
  } finally { busy.value = false }
}
</script>

<template>
  <section class="repair-workspace" aria-labelledby="repair-title">
    <div class="repair-heading">
      <div>
        <p class="eyebrow">表 1 在线校对</p>
        <h2 id="repair-title">逐项修复漏填内容</h2>
      </div>
      <p class="repair-count">{{ processed }} / {{ session.counts.total }} 已处理</p>
    </div>
    <div class="progress-track" aria-hidden="true"><span :style="{ width: `${progress}%` }" /></div>

    <Transition name="issue" mode="out-in">
      <article v-if="currentIssue" :key="currentIssue.issue_id" class="repair-issue">
        <header class="issue-context">
          <h3>{{ currentIssue.field_label }}需要补充</h3>
          <p>{{ currentIssue.message }}</p>
        </header>

        <div v-if="currentIssue.preview.columns.length" class="repair-table-wrap" tabindex="0" aria-label="原表1当前行预览">
          <table class="repair-table">
            <thead><tr><th v-for="column in currentIssue.preview.columns" :key="column.column" :colspan="column.span ?? 1" :class="{ target: column.target }">{{ column.header }}</th></tr></thead>
            <tbody><tr><td v-for="column in currentIssue.preview.columns" :key="column.column" :colspan="column.span ?? 1" :class="{ target: column.target }">{{ column.value || '未填写' }}</td></tr></tbody>
          </table>
        </div>

        <div class="repair-editor">
          <label :for="`repair-${currentIssue.issue_id}`">修改“{{ currentIssue.field_label }}”</label>
          <select
            v-if="currentIssue.editor.type === 'select'"
            :id="`repair-${currentIssue.issue_id}`"
            v-model="value"
            :disabled="busy || !currentIssue.editor.editable"
          >
            <option value="" disabled hidden>请选择</option>
            <option v-for="option in currentIssue.editor.options" :key="option" :value="option">{{ option }}</option>
          </select>
          <input
            v-else-if="currentIssue.editor.type !== 'readonly'"
            :id="`repair-${currentIssue.issue_id}`"
            v-model="value"
            :type="currentIssue.editor.type === 'number' ? 'number' : currentIssue.editor.type === 'date' ? 'date' : 'text'"
            :step="currentIssue.editor.integer ? '1' : 'any'"
            :disabled="busy"
          />
          <p v-if="currentIssue.editor.reason" class="editor-note">{{ currentIssue.editor.reason }}</p>
        </div>

        <p v-if="error" class="status error" role="alert">{{ error }}</p>
        <div class="repair-actions">
          <button class="secondary" type="button" :disabled="busy" @click="emit('cancel')">返回上传</button>
          <span />
          <button class="secondary" type="button" :disabled="busy" @click="apply('skip')">跳过此项</button>
          <button type="button" :disabled="busy || !currentIssue.editor.editable || !value" @click="apply('set')">{{ busy ? '保存中…' : '保存并下一项' }}</button>
        </div>
      </article>

      <section v-else class="repair-finish">
        <p class="eyebrow">校对完成</p>
        <h3>可以生成最终文件</h3>
        <p v-if="session.counts.skipped">仍有 {{ session.counts.skipped }} 项已跳过，可以继续生成，也可以返回处理。</p>
        <ul v-if="skippedIssues.length" class="skipped-list">
          <li v-for="issue in skippedIssues" :key="issue.issue_id"><span>{{ issue.section }} · {{ issue.field_label }}</span><button class="text-button" type="button" :disabled="busy" @click="restore(issue)">继续修复</button></li>
        </ul>
        <p v-if="error" class="status error" role="alert">{{ error }}</p>
        <div class="repair-actions"><button class="secondary" type="button" @click="emit('cancel')">返回上传</button><span /><button type="button" :disabled="busy" @click="finalize">{{ busy ? '正在重新计算…' : '生成修复后的表 1 和表 2' }}</button></div>
      </section>
    </Transition>
  </section>
</template>
