export interface Job {
  url: string
  title: string
  company: string | null
  location: string | null
  employment_type: string | null
  posted_at: string | null
  description: string | null
  match_reason: string | null
  match_profile: string | null
  match_decision: 'strong' | 'possible' | 'not_relevant' | 'insufficient_evidence' | 'needs_review' | null
  match_confidence: number | null
  match_details: string | null
  explanation_status: string | null
  discovery_method: string | null
  sources: string | null
  saved: number
  applied: number
  is_new: number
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
}

export interface Run {
  id: string
  name: string
  status: string
  progress: string
  found: number
  added: number
  started: string
  error: string | null
  remote_id: string | null
  elapsed_seconds: number | null
  search_requests: number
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
}

export interface Preferences {
  keywords: string
  location: string
  seniority: string
  search_mode: 'title' | 'jd'
  desired_jd: string
}

export interface State {
  mode: 'live' | 'demo'
  configured: boolean
  company_presets: {name:string;url:string;kind:'company'|'board';note:string}[]
  search_profile: string
  jobs: Job[]
  sources: Source[]
  runs: Run[]
  preferences: Preferences
}

export const pending = (run: Run) => ['queued', 'running'].includes(run.status)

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
