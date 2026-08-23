import type { CatalogEvent, FillProject, ProjectEntry } from '../types/assistant'
import { exactEvent, rankEventMatches, type RankedEventMatch } from './project-scoring'

export type C3CatalogSuggestionKind = 'c3_name' | 'b_category' | 'category_ambiguous'

export interface C3CatalogSuggestion {
  entry: ProjectEntry
  entryIndex: number
  kind: C3CatalogSuggestionKind
  c3Match?: RankedEventMatch
  bMatch?: RankedEventMatch
  primary: RankedEventMatch
}

const HIGH_CONFIDENCE = 0.9
const MINIMUM_MARGIN = 0.08
const CLASS_MARGIN = 0.05

function confident(matches: RankedEventMatch[]): RankedEventMatch | undefined {
  const first = matches[0]
  if (!first || first.score < HIGH_CONFIDENCE) return undefined
  if (matches[1] && first.score - matches[1].score < MINIMUM_MARGIN) return undefined
  return first
}

export function c3CatalogSuggestions(project: FillProject, events: CatalogEvent[]): C3CatalogSuggestion[] {
  const c3Events = events.filter((event) => event.classification === 'c3')
  const bEvents = events.filter((event) => event.classification === 'b_event')
  const suggestions: C3CatalogSuggestion[] = []
  project.entries.c3.forEach((entry, entryIndex) => {
    if (entry.excluded_from_scoring) return
    const name = String(entry.values.name || '').trim()
    if (!name) return
    if (entry.catalog_review?.decision === 'kept_c3' && entry.catalog_review.source_name === name) return
    if (exactEvent(name, c3Events)) return
    const c3Match = confident(rankEventMatches(name, c3Events, 2))
    const bMatch = confident(rankEventMatches(name, bEvents, 2))
    if (!c3Match && !bMatch) return
    if (c3Match && bMatch && Math.abs(c3Match.score - bMatch.score) < CLASS_MARGIN) {
      suggestions.push({ entry, entryIndex, kind: 'category_ambiguous', c3Match, bMatch, primary: c3Match.score >= bMatch.score ? c3Match : bMatch })
      return
    }
    if (bMatch && (!c3Match || bMatch.score > c3Match.score)) {
      suggestions.push({ entry, entryIndex, kind: 'b_category', c3Match, bMatch, primary: bMatch })
      return
    }
    suggestions.push({ entry, entryIndex, kind: 'c3_name', c3Match, bMatch, primary: c3Match! })
  })
  return suggestions
}

export function associateExactC3Entries(project: FillProject, events: CatalogEvent[]): number {
  const c3Events = events.filter((event) => event.classification === 'c3')
  let changed = 0
  project.entries.c3.forEach((entry) => {
    const name = String(entry.values.name || '').trim()
    const event = name ? exactEvent(name, c3Events) : null
    if (!event || entry.catalog_event_id === event.event_id) return
    entry.catalog_event_id = event.event_id
    entry.catalog_event_name = event.canonical_name
    entry.event_match_status = 'matched'
    entry.unlisted_event_acknowledged = false
    entry.catalog_review = {
      source_name: name,
      decision: 'normalized_c3',
      event_id: event.event_id,
      event_name: event.canonical_name,
      classification: 'c3',
      decided_at: new Date().toISOString(),
    }
    changed += 1
  })
  return changed
}
