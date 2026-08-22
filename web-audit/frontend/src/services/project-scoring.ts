import type { AssistantCategory, AssistantOption, AssistantSchema, CatalogEvent, CategoryKey, FillProject, ProjectEntry, ValidationProblem } from '../types/assistant'

function option(category: AssistantCategory, fieldKey: string, value: unknown): AssistantOption | null {
  const raw = category.fields.find((field) => field.key === fieldKey)?.options?.find((item) =>
    (typeof item === 'string' ? item : item.value) === value,
  )
  return typeof raw === 'string' ? { value: raw } : raw || null
}

function number(value: unknown): number {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : 0
}

export function entryScore(category: AssistantCategory, entry: ProjectEntry): number {
  if (entry.excluded_from_scoring) return 0
  const values = entry.values
  let score = 0
  if (category.key === 'b1') score = option(category, 'contest_type', values.contest_type)?.score || 0
  if (category.key === 'b2') {
    score = (option(category, 'level', values.level)?.score || 0)
      * (option(category, 'rank', values.rank)?.coefficient || 0)
      * (option(category, 'participation', values.participation)?.coefficient || 0)
  }
  if (category.key === 'academic') {
    score = (option(category, 'achievement_type', values.achievement_type)?.score || 0)
      * (option(category, 'author_role', values.author_role)?.coefficient || 0)
  }
  if (category.key === 'c1') score = number(values.score)
  if (category.key === 'c2') {
    const participation = option(category, 'participation', values.participation)
    score = 5 * (participation?.participation_coefficient || 0)
      + (option(category, 'award', values.award)?.score || 0) * (participation?.award_coefficient || 0)
  }
  if (category.key === 'c3') {
    score = number(values.participation_score)
      + (option(category, 'award', values.award)?.score || 0) * (option(category, 'team', values.team)?.coefficient || 0)
  }
  if (category.key === 'c4') score = number(values.hours) * 0.5
  return Math.round(score * 100) / 100
}

export function categoryScore(schema: AssistantSchema, project: FillProject, key: CategoryKey): number {
  const category = schema.categories.find((item) => item.key === key)!
  const total = project.entries[key].reduce((sum, entry) => sum + entryScore(category, entry), 0)
  return Math.min(category.score_cap, Math.round(total * 100) / 100)
}

export function validateProject(schema: AssistantSchema, project: FillProject): ValidationProblem[] {
  const issues: ValidationProblem[] = []
  const labels: Record<string, string> = {
    term: '统计学期', name: '姓名', student_id: '学号', grade: '年级', class_name: '班级', major: '专业',
  }
  Object.entries(labels).forEach(([key, label]) => {
    if (!String(project.student[key as keyof typeof project.student] || '').trim()) issues.push({ path: `student.${key}`, message: `请填写${label}` })
  })
  if (project.student.student_id && !/^\d{6,20}$/.test(project.student.student_id)) issues.push({ path: 'student.student_id', message: '学号应为6至20位数字' })
  Object.entries(schema.profile_fields || {}).forEach(([key, field]) => {
    const value = String(project.student[key as keyof typeof project.student] || '').trim()
    if (field.type === 'select' && value && field.options?.length && !field.options.includes(value)) {
      issues.push({ path: `student.${key}`, message: `${field.label}不在允许选项中` })
    }
  })
  const classRule = schema.profile_rules?.items.find((item) => item.class_name === project.student.class_name)
  if (project.student.advisor && classRule?.advisor && project.student.advisor !== classRule.advisor) {
    issues.push({ path: 'student.advisor', message: '辅导员与所选行政班级不一致' })
  }
  for (const category of schema.categories) {
    if (project.entries[category.key].length > category.capacity) issues.push({ path: `entries.${category.key}`, message: `${category.short_label}超过模板容量` })
    project.entries[category.key].forEach((entry, index) => {
      if (entry.excluded_from_scoring) return
      category.fields.forEach((field) => {
        const value = entry.values[field.key]
        const path = `entries.${category.key}.${index}.values.${field.key}`
        if (field.required && (value === '' || value === null || value === undefined)) issues.push({ path, message: `${category.short_label}第${index + 1}项：请填写${field.label}` })
        if (field.type === 'month' && value && !/^(19|20)\d{2}-(0[1-9]|1[0-2])$/.test(String(value))) issues.push({ path, message: `${field.label}应使用YYYY-MM` })
        if (field.type === 'number' && value !== '' && value !== null && value !== undefined) {
          const amount = Number(value)
          if (!Number.isFinite(amount)) issues.push({ path, message: `${field.label}必须是数字` })
          if (field.minimum !== undefined && amount < field.minimum) issues.push({ path, message: `${field.label}不能小于${field.minimum}` })
          if (field.maximum !== undefined && amount > field.maximum) issues.push({ path, message: `${field.label}不能大于${field.maximum}` })
        }
      })
      if (['b1', 'b2'].includes(category.key) && String(entry.values.name || '').trim()
        && !entry.catalog_event_id && !entry.unlisted_event_acknowledged) {
        issues.push({
          path: `entries.${category.key}.${index}.catalog_event_id`,
          message: `${category.short_label}第${index + 1}项：请选择对应名单赛事，或确认该赛事暂未收录`,
        })
      }
    })
  }
  return issues
}

export function refreshValidationStatus(schema: AssistantSchema, project: FillProject): void {
  const problems = validateProject(schema, project)
  for (const category of schema.categories) {
    project.entries[category.key].forEach((entry, index) => {
      if (entry.excluded_from_scoring) entry.validation_status = 'draft'
      else if (problems.some((problem) => problem.path.startsWith(`entries.${category.key}.${index}`))) entry.validation_status = 'needs_attention'
      else entry.validation_status = 'ready'
    })
  }
}

function normalizedEventName(value: string): string {
  return value.normalize('NFKC').toLowerCase().replace(/\s+/g, '').replace(/[，,。.;；:：·•—\-_/()\[\]{}<>《》“”"'、！!？?]/g, '')
}

function bigrams(value: string): Set<string> {
  const result = new Set<string>()
  for (let index = 0; index < value.length - 1; index += 1) result.add(value.slice(index, index + 2))
  return result
}

export function eventMatches(query: string, events: CatalogEvent[], limit = 5): CatalogEvent[] {
  const key = normalizedEventName(query)
  if (!key) return []
  const exact = events.find((event) => normalizedEventName(event.canonical_name) === key)
  if (exact) return [exact]
  const queryGrams = bigrams(key)
  return events.map((event) => {
    const candidate = normalizedEventName(event.canonical_name)
    const candidateGrams = bigrams(candidate)
    const intersection = [...queryGrams].filter((gram) => candidateGrams.has(gram)).length
    const score = key.includes(candidate) || candidate.includes(key)
      ? 0.9 + Math.min(key.length, candidate.length) / Math.max(key.length, candidate.length) * 0.09
      : queryGrams.size + candidateGrams.size ? 2 * intersection / (queryGrams.size + candidateGrams.size) : 0
    return { event, score }
  }).filter((item) => item.score >= 0.28).sort((left, right) => right.score - left.score).slice(0, limit).map((item) => item.event)
}

export function exactEvent(name: string, events: CatalogEvent[]): CatalogEvent | null {
  const key = normalizedEventName(name)
  return events.find((event) => normalizedEventName(event.canonical_name) === key) || null
}

export interface B1LinkCandidate {
  entry: ProjectEntry
  score: number
  reasons: string[]
}

export function b1LinkCandidates(project: FillProject, b2Entry: ProjectEntry): B1LinkCandidate[] {
  const eventId = b2Entry.catalog_event_id
  const name = normalizedEventName(String(b2Entry.values.name || ''))
  const date = String(b2Entry.values.date || '')
  return project.entries.b1
    .filter((entry) => !entry.excluded_from_scoring)
    .map((entry) => {
      const reasons: string[] = []
      let score = 0
      if (eventId && entry.catalog_event_id && entry.catalog_event_id !== eventId) return { entry, score, reasons }
      if (eventId && entry.catalog_event_id === eventId) {
        score += 100
        reasons.push('同一名单赛事')
      }
      if (name && normalizedEventName(String(entry.values.name || '')) === name) {
        score += 60
        reasons.push('填写名称一致')
      }
      if (date && String(entry.values.date || '') === date) {
        score += 15
        reasons.push('赛事时间一致')
      }
      return { entry, score, reasons }
    })
    .filter((candidate) => candidate.score >= 60)
    .sort((left, right) => right.score - left.score)
}

export function linkedB1(project: FillProject, entry: ProjectEntry): ProjectEntry | null {
  if (entry.linked_b1_id) return project.entries.b1.find((item) => item.id === entry.linked_b1_id) || null
  const eventId = entry.catalog_event_id
  if (eventId) return project.entries.b1.find((item) => item.catalog_event_id === eventId) || null
  const name = normalizedEventName(String(entry.values.name || ''))
  return project.entries.b1.find((item) => normalizedEventName(String(item.values.name || '')) === name) || null
}
