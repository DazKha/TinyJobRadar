import type { Job, Preferences, Source } from './types'

const API = import.meta.env.VITE_API_URL ?? 'http://localhost:8000'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, init)
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new Error(data?.detail ?? `Request failed (${response.status})`)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export const api = {
  sources: () => request<Source[]>('/api/sources'),
  addSource: (source: Pick<Source, 'name' | 'url' | 'source_type' | 'enabled'> & Partial<Pick<Source, 'country_scope'>>) => request<Source>('/api/sources', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(source) }),
  updateSource: (id: string, data: Partial<Source>) => request<Source>(`/api/sources/${id}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }),
  deleteSource: (id: string) => request<void>(`/api/sources/${id}`, { method: 'DELETE' }),
  refreshSource: (id: string) => request<{ task_id: string }>(`/api/sources/${id}/refresh`, { method: 'POST' }),
  preferences: () => request<Preferences>('/api/preferences'),
  savePreferences: (data: Preferences) => request<Preferences>('/api/preferences', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }),
  jobs: (tab: string, sort = 'posted') => request<Job[]>(`/api/jobs?tab=${encodeURIComponent(tab)}&sort=${encodeURIComponent(sort)}`),
  job: (id: string) => request<Job>(`/api/jobs/${id}`),
  explainJob: (id: string) => request<Job>(`/api/jobs/${id}/explanation`, { method: 'POST' }),
  updateJob: (id: string, data: { saved?: boolean; applied?: boolean }) => request<Job>(`/api/jobs/${id}/status`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) }),
  dismissJob: (id: string) => request<void>(`/api/jobs/${id}/dismiss`, { method: 'PUT' }),
  startSync: () => request<{ task_id: string }>('/api/sync', { method: 'POST' }),
  discover: () => request<{ task_id: string }>('/api/discover', { method: 'POST' }),
  refreshMatching: () => request<{ task_id: string }>('/api/matching/refresh', { method: 'POST' }),
  syncStatus: () => request<{ active: boolean; progress: { stage: string; message: string }; result?: unknown }>('/api/sync/status'),
  history: () => request<unknown[]>('/api/sync/history'),
  cv: () => request<{ exists: boolean; text: string; consented: boolean }>('/api/cv'),
  saveCv: (text: string, consented: boolean) => request('/api/cv', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text, consented }) }),
  deleteCv: () => request<void>('/api/cv', { method: 'DELETE' }),
  uploadCv: async (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<{ exists: boolean; text: string; consented: boolean }>('/api/cv/upload', { method: 'POST', body: form })
  },
  schedule: () => request<{ enabled: boolean; time: string; timezone: string; next_at: string; host_must_be_running: boolean; last_status?: string | null; last_refresh_at?: string | null }>('/api/schedule'),
}
