export type Source = {
  id: string
  name: string
  url: string
  source_type: 'company' | 'job_board'
  enabled: boolean
  health: 'unchecked' | 'success' | 'partial' | 'blocked' | 'failed'
  last_check?: string | null
  last_successful_check?: string | null
  last_error?: string | null
  country_scope?: string | null
  last_checked_scope?: string | null
  failure_category?: string | null
  interaction_required?: boolean
  access_restricted?: boolean
  retry_eligible?: boolean
  coverage_complete?: boolean
}

export type Evaluation = {
  decision: 'strong' | 'possible' | 'not_relevant' | 'insufficient_evidence' | 'needs_review'
  overall_fit?: number
  career_alignment: number
  responsibility_alignment?: number
  qualification_alignment: number
  application_recommendation?: 'apply' | 'consider' | 'skip' | 'needs_review'
  seniority_alignment?: 'aligned' | 'reasonable_stretch' | 'mismatch' | 'unknown'
  confidence?: number | null
  qualification_evidence_status?: 'confirmed' | 'unknown' | 'explicit_gaps' | 'mixed'
  hard_constraint_status?: 'none' | 'conflict' | 'unknown'
  recommendation_group?: 'priority' | 'worth_exploring' | 'adjacent' | 'needs_review' | 'not_relevant'
  raw_jev_decision?: string
}

export type ExplanationEvidence = { id: string; source: 'jd' | 'cv' | 'profile' | 'jev' | 'preferences' | 'job'; quote: string }
export type GroundedClaim = { text: string; evidence: ExplanationEvidence[] }
export type Explanation = {
  summary: GroundedClaim
  strengths: GroundedClaim[]
  gaps: GroundedClaim[]
  recommendation: GroundedClaim
  fallback: boolean
  provider: 'deepseek' | 'deterministic_fallback'
}

export type Job = {
  id: string
  title: string
  company: string
  location?: string | null
  employment_type?: string | null
  description?: string
  posted_at?: string | null
  posted_at_raw?: string | null
  posted_at_source?: string | null
  posted_at_confidence?: string | null
  job_url: string
  apply_url?: string | null
  first_seen_at: string
  last_seen_at: string
  saved: boolean
  applied: boolean
  discovery_state: string
  freshness: string
  evaluation?: Evaluation | null
  explanation?: Explanation | null
  explanation_error?: string
  publication_history?: { posted_at?: string | null; posted_at_raw?: string | null; evidence_source?: string | null; confidence: string; observed_at: string; event_type: string }[]
  lifecycle_status?: 'active' | 'possibly_unavailable' | 'closed' | 'unknown'
}

export type Preferences = {
  roles: string[]
  desired_work: string
  location: string[]
  seniority: string[]
  employment_type: string[]
  interactive_fallback_enabled: boolean
  daily_refresh_enabled: boolean
  daily_refresh_time: string
  timezone: string
}

export type SyncSummary = {
  status: string
  message?: string
  sources_checked?: number
  sources_incomplete?: number
  new_discoveries?: number
  recently_posted?: number
  new_recommendations?: number
  already_known_jobs?: number
  updated_jobs?: number
  reposted_jobs?: number
  detail_fetches_avoided?: number
  jev_cache_hits?: number
  deepseek_cache_hits?: number
  source_results?: { id: string; name: string; status: string; error?: string | null }[]
}
