<script setup lang="ts">
import { computed, ref } from 'vue'
import type { AssistantSchema, CatalogEvent, FillProject, ProjectEntry } from '../types/assistant'
import { c3CatalogSuggestions, type C3CatalogSuggestion } from '../services/c3-catalog-review'
import { removeEntryProofs, reuseProofFiles, synchronizeProofNames } from '../services/proof-manager'

const props = defineProps<{
  schema: AssistantSchema
  project: FillProject
  events: CatalogEvent[]
  directory: FileSystemDirectoryHandle | null
}>()
const emit = defineEmits<{
  changed: []
  error: [message: string]
  navigate: [path: string]
}>()

const busyEntryId = ref('')
const suggestions = computed(() => c3CatalogSuggestions(props.project, props.events))
const b1Entries = computed(() => props.project.entries.b1)
const b2Entries = computed(() => props.project.entries.b2)
const c3Entries = computed(() => props.project.entries.c3)
const b1Category = computed(() => props.schema.categories.find((category) => category.key === 'b1'))
const b2Category = computed(() => props.schema.categories.find((category) => category.key === 'b2'))

function optionValue(option: string | { value: string }): string {
  return typeof option === 'string' ? option : option.value
}

function decision(entry: ProjectEntry, event: CatalogEvent, value: NonNullable<ProjectEntry['catalog_review']>['decision'], sourceName: string) {
  entry.catalog_review = {
    source_name: sourceName,
    decision: value,
    event_id: event.event_id,
    event_name: event.canonical_name,
    classification: event.classification,
    decided_at: new Date().toISOString(),
  }
}

function normalizeC3(suggestion: C3CatalogSuggestion) {
  const match = suggestion.c3Match
  if (!match) return
  const sourceName = String(suggestion.entry.values.name || '')
  suggestion.entry.values.name = match.event.canonical_name
  suggestion.entry.catalog_event_id = match.event.event_id
  suggestion.entry.catalog_event_name = match.event.canonical_name
  suggestion.entry.event_match_status = 'matched'
  suggestion.entry.unlisted_event_acknowledged = false
  decision(suggestion.entry, match.event, 'normalized_c3', sourceName)
  emit('changed')
}

function keepC3(suggestion: C3CatalogSuggestion) {
  const sourceName = String(suggestion.entry.values.name || '')
  decision(suggestion.entry, suggestion.primary.event, 'kept_c3', sourceName)
  emit('changed')
}

function defaultB1Type(event: CatalogEvent): string {
  if (event.allowed_b1_types.length) return event.allowed_b1_types[0]
  const field = b1Category.value?.fields.find((item) => item.key === 'contest_type')
  return field?.options?.length ? optionValue(field.options[0]) : ''
}

function matchingB1(entry: ProjectEntry, event: CatalogEvent): ProjectEntry | null {
  const date = String(entry.values.date || '')
  const matches = b1Entries.value.filter((item) => !item.excluded_from_scoring
    && item.catalog_event_id === event.event_id && String(item.values.date || '') === date)
  return matches.length === 1 ? matches[0] : null
}

function b1ActionLabel(suggestion: C3CatalogSuggestion): string {
  const match = suggestion.bMatch
  return match && matchingB1(suggestion.entry, match.event) ? '合并到已有B1' : '转为B1'
}

function canCreateB1(suggestion: C3CatalogSuggestion): boolean {
  const event = suggestion.bMatch?.event
  if (!event) return false
  return Boolean(matchingB1(suggestion.entry, event)) || b1Entries.value.length < (b1Category.value?.capacity || 0)
}

function canCreateB2(): boolean {
  return b2Entries.value.length < (b2Category.value?.capacity || 0)
}

async function syncProofNames() {
  if (!props.directory) return
  const directory = await props.directory.getDirectoryHandle('证明材料', { create: true })
  await synchronizeProofNames(directory, props.project)
}

async function moveIntoB1(source: ProjectEntry, event: CatalogEvent): Promise<{ entry: ProjectEntry; existed: boolean }> {
  const existing = matchingB1(source, event)
  if (existing) {
    if (props.directory) {
      await reuseProofFiles(props.directory, props.project, source, existing)
      await removeEntryProofs(props.directory, source)
    } else {
      const hashes = new Set(existing.proofs.map((proof) => proof.sha256))
      existing.proofs.push(...source.proofs.filter((proof) => !hashes.has(proof.sha256)))
      source.proofs = []
    }
    return { entry: existing, existed: true }
  }
  if (b1Entries.value.length >= (b1Category.value?.capacity || 0)) throw new Error('B1已达到模板容量。')
  const sourceName = String(source.values.name || '')
  const target: ProjectEntry = {
    id: crypto.randomUUID(),
    catalog_event_id: event.event_id,
    catalog_event_name: event.canonical_name,
    event_match_status: 'matched',
    unlisted_event_acknowledged: false,
    proofs: source.proofs,
    values: {
      name: sourceName,
      date: source.values.date || '',
      contest_type: defaultB1Type(event),
      completion: '统计学期内 参与且完成',
      proof_status: source.values.proof_status || '尚未开出证明',
    },
  }
  source.proofs = []
  decision(target, event, 'moved_to_b1', sourceName)
  b1Entries.value.push(target)
  return { entry: target, existed: false }
}

async function convertToB(suggestion: C3CatalogSuggestion, createB2: boolean) {
  const match = suggestion.bMatch
  if (!match) return
  if (!canCreateB1(suggestion)) return emit('error', 'B1已达到模板容量。')
  if (createB2 && !canCreateB2()) return emit('error', 'B2已达到模板容量。')
  busyEntryId.value = suggestion.entry.id
  const c3Index = c3Entries.value.indexOf(suggestion.entry)
  try {
    const b1Result = await moveIntoB1(suggestion.entry, match.event)
    const b1 = b1Result.entry
    c3Entries.value.splice(c3Index, 1)
    await syncProofNames()
    if (!createB2) {
      decision(b1, match.event, 'moved_to_b1', String(suggestion.entry.values.name || ''))
      emit('changed')
      return
    }
    const b2: ProjectEntry = {
      id: crypto.randomUUID(),
      catalog_event_id: match.event.event_id,
      catalog_event_name: match.event.canonical_name,
      event_match_status: 'matched',
      unlisted_event_acknowledged: false,
      linked_b1_id: b1.id,
      b1_resolution: b1Result.existed ? 'linked' : 'create',
      reuse_linked_b1_proofs: true,
      linked_proofs_initialized: false,
      proofs: [],
      values: {
        name: suggestion.entry.values.name || match.event.canonical_name,
        date: suggestion.entry.values.date || '',
        level: '', rank: '', participation: '',
        proof_status: suggestion.entry.values.proof_status || '尚未开出证明',
      },
    }
    decision(b1, match.event, 'moved_to_b1_b2', String(suggestion.entry.values.name || ''))
    decision(b2, match.event, 'moved_to_b1_b2', String(suggestion.entry.values.name || ''))
    b2Entries.value.push(b2)
    if (props.directory) {
      await reuseProofFiles(props.directory, props.project, b1, b2)
      b2.linked_proofs_initialized = true
    }
    emit('changed')
    emit('navigate', `entries.b2.${b2Entries.value.indexOf(b2)}.values.level`)
  } catch (error) {
    emit('error', error instanceof Error ? error.message : '移动C3项目失败。')
  } finally {
    busyEntryId.value = ''
  }
}
</script>

<template>
  <section v-if="suggestions.length" class="c3-catalog-review" aria-labelledby="c3-catalog-review-title">
    <header>
      <div><p class="section-kicker">名称与类别检查</p><h3 id="c3-catalog-review-title">{{ suggestions.length }} 项需要确认</h3></div>
      <p>C3名单并不完整；没有匹配的项目不会提示，也不会影响生成。</p>
    </header>
    <div class="c3-review-list">
      <article v-for="suggestion in suggestions" :key="suggestion.entry.id" :class="{ 'category-warning': suggestion.kind !== 'c3_name' }">
        <div class="c3-review-copy">
          <span>{{ suggestion.kind === 'c3_name' ? 'C3名称建议' : suggestion.kind === 'b_category' ? '可能属于B类' : '类别需要确认' }}</span>
          <strong>{{ suggestion.entry.values.name }}</strong>
          <p v-if="suggestion.kind === 'c3_name'">C3名单名称：<b>{{ suggestion.c3Match?.event.display_name }}</b></p>
          <template v-else>
            <p>B类候选：<b>{{ suggestion.bMatch?.event.display_name }}</b></p>
            <p v-if="suggestion.c3Match">C3候选：<b>{{ suggestion.c3Match.event.display_name }}</b></p>
            <small>转为B类时会带入年月、证明状态和材料；C3计分字段不会直接换算。</small>
          </template>
        </div>
        <div class="c3-review-actions">
          <button v-if="suggestion.c3Match" class="secondary-action" type="button" :disabled="busyEntryId === suggestion.entry.id" @click="normalizeC3(suggestion)">使用C3名单名称</button>
          <button v-if="suggestion.bMatch" type="button" :disabled="busyEntryId === suggestion.entry.id || !canCreateB1(suggestion)" @click="convertToB(suggestion, false)">{{ b1ActionLabel(suggestion) }}</button>
          <button v-if="suggestion.bMatch && suggestion.entry.values.award && suggestion.entry.values.award !== '仅参与，无获奖'" class="secondary-action" type="button" :disabled="busyEntryId === suggestion.entry.id || !canCreateB1(suggestion) || !canCreateB2()" @click="convertToB(suggestion, true)">转为B1并创建B2</button>
          <button class="text-action" type="button" :disabled="busyEntryId === suggestion.entry.id" @click="keepC3(suggestion)">保留在C3</button>
        </div>
      </article>
    </div>
  </section>
</template>
