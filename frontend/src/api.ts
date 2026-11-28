export interface Job {
  url: string
  title: string
  company: string
  location: string | null
  employment_type: string | null
  posted_at: string | null
  description: string | null
  match_reason: string | null
  match_profile: string | null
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
