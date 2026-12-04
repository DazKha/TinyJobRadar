export interface Job {
  job_id: string
  url: string
  title: string
  company: string | null
  location: string | null
  employment_type: string | null
  posted_at: string | null
  posted_at_source: string | null
  posted_at_confidence: 'high' | 'medium' | 'low' | 'unknown' | null
  posted_at_raw: string | null
  updated_at: string | null
  updated_at_source: string | null
  source_updated_at: string | null
  last_verified_at: string | null
  content_changed_at: string | null
  reposted_at: string | null
  repost_count: number
  is_reposted: number
  lifecycle_state: 'active' | 'possibly_unavailable' | 'closed' | 'unknown'
  sync_category: 'newly_discovered' | 'reposted' | 'updated' | 'existing'
  first_seen: string
  freshness: 'new' | 'posted_recently' | 'recently_updated' | 'stale' | 'newly_discovered' | 'date_unavailable'
  description: string | null
  match_reason: string | null
  match_profile: string | null
  match_decision: 'strong' | 'possible' | 'not_relevant' | 'insufficient_evidence' | 'needs_review' | null
  match_confidence: number | null
  fit_score: number | null
  fit_score_confidence: number | null
  fit_scores: Record<string, number> | null
  match_cv_hash: string | null
  match_details: MatchDetails | null
  explanation_status: string | null
  explanation_cache_key: string | null
  discovery_method: string | null
  sources: string | null
  saved: number
  applied: number
  is_new: number
}

export interface MatchDetails {
  score_dimensions?: Record<string, number>
  score_answers?: Record<string, { score: number; confidence?: number }>
  matched_evidence?: { cv_quote: string; jd_quote: string; skill: string; responsibility: string }[]
  gaps?: { area: string; detail: string; jd_quote: string }[]
  score_interpretation?: string
  role_responsibilities?: { responsibility: string; jd_quote: string }[]
  career_relevance?: string
  application_strategy?: string[]
}

export interface Source {
  id: string
  name: string
  url: string
  kind: 'company' | 'board'
  active: number
  blocked: number
  blocked_reason: string | null
  blocked_at: string | null
  last_successful_at: string | null
  last_status: string | null
  last_provider: string | null
  interactive_fallback_enabled: number
}

export interface Run {
  id: string
  name: string
  status: string
  progress: string
  found: number
  added: number
  started: string
  finished: string | null
  error: string | null
  remote_id: string | null
  elapsed_seconds: number | null
  search_requests: number
  search_page_requests: number
  search_results: number
  discovered_urls: number
  fetch_requests: number
  fetched_urls: number
  failed_urls: number
  matched_jobs: number
  rejected_jobs: number
  needs_review_jobs: number
  jev_input_tokens: number
  jev_output_tokens: number
  deepseek_input_tokens: number
  deepseek_output_tokens: number
  agent_steps: number | null
  agent_estimated_cost_usd: number | null
  coverage: string | null
  interaction_urls: string | null
  matching_status: string | null
  provider_path: string | null
  unique_candidates: number
  deferred_candidates: number
  detail_fetches_avoided: number
  jev_cache_hits: number
  deepseek_cache_hits: number
  planner_calls: number
  refinement_calls: number
  coalesced_detail_fetches_avoided: number
  tinyfetch_batches: number
}

export interface SyncSummary {
  sources_checked: number
  sources_completed: number
  sources_incomplete: number
  unique_candidates: number
  newly_discovered: number
  verified_recent_new_jobs: number
  reposted_jobs: number
  updated_jobs: number
  already_known: number
  duplicates_reconciled: number
  duplicate_ratio?: number
  posting_date_coverage?: number
  coverage_complete?: boolean
  search_requests?: number
  search_page_requests?: number
  search_results?: number
  fetch_requests?: number
  fetched_urls?: number
  tinyfetch_batches?: number
  coalesced_detail_fetches_avoided?: number
  failed_urls?: number
  deferred_candidates?: number
  invalid_candidates?: number
  ownership_mismatches?: number
  navigation_candidates?: number
  elapsed_seconds?: number
  source_statuses?: { name: string; status: string; coverage: string | null; error: string | null }[]
  new_recommendations: number
  detail_fetches_avoided: number
  jev_cache_hits: number
  deepseek_cache_hits: number
  planner_calls: number
  refinement_calls: number
  planner_input_tokens: number
  planner_output_tokens: number
  jev_input_tokens: number
  jev_output_tokens: number
  deepseek_input_tokens: number
  deepseek_output_tokens: number
  matching_status: string
  matching_error: string | null
}

export interface SyncBatch {
  batch: string
  status: string
  started: string
  finished: string | null
  error: string | null
  summary: SyncSummary
}

export interface Preferences {
  keywords: string
  location: string
  seniority: string
  employment_preferences: string
  search_mode: 'title' | 'jd'
  desired_jd: string
  schedule_enabled: number
  schedule_hour: number
  schedule_timezone: string
}

export interface State {
  mode: 'live' | 'demo'
  configured: boolean
  company_presets: {name:string;url:string;kind:'company'|'board';note:string}[]
  search_profile: string
  jobs: Job[]
  sources: Source[]
  runs: Run[]
  sync_batches: SyncBatch[]
  preferences: Preferences
  next_scheduled_sync: string | null
  schedule_error: string | null
}

export interface CVProfile {
  active: boolean
  consented: boolean
  updated_at: string | null
  text: string | null
  sanitized_preview: string | null
}

export const pending = (run: Run) => !run.finished

export async function request<T>(path: string, method = 'GET', payload?: unknown): Promise<T> {
  const response = await fetch('/api/' + path, {
    method,
    headers: payload === undefined ? undefined : {'Content-Type': 'application/json'},
    body: payload === undefined ? undefined : JSON.stringify(payload),
    cache: 'no-store',
  })
  const data = await response.json()
  if (!response.ok) {
    const detail = data.detail
    throw new Error(typeof detail === 'string' ? detail : detail?.[0]?.msg ?? 'Request failed')
  }
  return data
}

export async function uploadCV(file: File): Promise<CVProfile> {
  const form = new FormData()
  form.set('file', file)
  const response = await fetch('/api/cv', { method: 'POST', body: form, cache: 'no-store' })
  const data = await response.json()
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Could not upload this PDF.')
  return data as CVProfile
}

export function safeLink(value: string): string | undefined {
  try {
    const url = new URL(value)
    const host = url.hostname.replace(/\.$/, '')
    const publicHostname = /\.(?:[a-z]+|xn--[a-z0-9-]+)$/i.test(host)
      && !/\.(?:local|internal|localhost|invalid|test|onion|home\.arpa)$/i.test(host)
    if (publicHostname && ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password && !url.port) {
      return url.href
    }
  } catch {
    return undefined
  }
}
