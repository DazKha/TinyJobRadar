import { StrictMode, useEffect, useRef, useState, type ChangeEvent, type FormEvent, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import {
  Activity, ArrowUpRight, Bookmark, BriefcaseBusiness, Building2, CircleCheck,
  Compass, MapPin, Radar, RefreshCw, Search, Settings2, Trash2, Upload,
} from 'lucide-react'
import { pending, request, safeLink, uploadCV, type CVProfile, type Job, type Preferences, type State } from './api'
import './style.css'

const menu = [
  { title: 'Discover', icon: Compass },
  { title: 'Saved', icon: Bookmark },
  { title: 'Applied', icon: CircleCheck },
  { title: 'Watchlist', icon: Building2 },
  { title: 'Sync history', icon: Activity },
  { title: 'Preferences', icon: Settings2 },
  { title: 'Manual import', icon: Upload },
] as const

type Page = typeof menu[number]['title']
type Flag = 'saved' | 'applied' | 'is_new'
type PostedWindow = '24h' | '3d' | '7d' | '14d' | '30d' | 'any'
type JobSort = 'fit' | 'posted' | 'discovered'
type Mutate = (operation: () => Promise<unknown>, success: string) => Promise<boolean>
const feed = new Set<Page>(['Discover', 'Saved', 'Applied'])
const titles: Record<Page, string> = {
  Discover: 'Discover jobs', Saved: 'Saved jobs', Applied: 'Applications',
  Watchlist: 'Company watchlist', 'Sync history': 'Sync history',
  Preferences: 'Preferences', 'Manual import': 'Import a job',
}

function ExternalLink({ url, children }: { url: string; children: ReactNode }) {
  const href = safeLink(url)
  return href ? <a href={href} target="_blank" rel="noopener noreferrer">{children}</a> : <span>{children}</span>
}

function Empty({ title, detail }: { title: string; detail: string }) {
  return <div className="empty"><Compass size={26} /><h3>{title}</h3><p>{detail}</p></div>
}

const reliablePostedDate = (job: Job) => !!job.posted_at
  && ['ats_api', 'schema_date_posted', 'visible_text'].includes(job.posted_at_source || '')
  && ['high', 'medium'].includes(job.posted_at_confidence || '')

function withinPostedWindow(job: Job, window: PostedWindow) {
  if (!reliablePostedDate(job) || !job.posted_at) return false
  if (window === 'any') return true
  const days: Record<Exclude<PostedWindow, 'any'>, number> = { '24h': 1, '3d': 3, '7d': 7, '14d': 14, '30d': 30 }
  const limit = days[window]
  if (/^\d{4}-\d{2}-\d{2}$/.test(job.posted_at)) {
    const [year, month, day] = job.posted_at.split('-').map(Number)
    const postedDay = Date.UTC(year, month - 1, day)
    const now = new Date()
    const today = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate())
    const ageDays = Math.floor((today - postedDay) / 86_400_000)
    return ageDays >= 0 && ageDays < limit
  }
  const timestamp = Date.parse(job.posted_at)
  const age = Date.now() - timestamp
  return Number.isFinite(timestamp) && age >= 0 && age <= limit * 86_400_000
}

function freshnessBand(job: Job) {
  if (!reliablePostedDate(job)) return 4
  if (withinPostedWindow(job, '7d')) return 0
  if (withinPostedWindow(job, '14d')) return 1
  if (withinPostedWindow(job, '30d')) return 2
  return 3
}

function formatSourceDate(value: string | null) {
  if (!value) return 'Date unavailable'
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(value)
  const parsed = dateOnly ? new Date(`${value}T12:00:00`) : new Date(value)
  return Number.isNaN(parsed.getTime()) ? 'Date unavailable' : parsed.toLocaleDateString()
}

const freshnessText: Record<Job['freshness'], string> = {
  new: 'New posting', posted_recently: 'Posted recently', recently_updated: 'Recently updated',
  stale: 'Stale', newly_discovered: 'Newly discovered · date unavailable', date_unavailable: 'Date unavailable',
}
const decisionRank: Record<string, number> = { strong: 0, possible: 1, needs_review: 2, insufficient_evidence: 3, not_relevant: 4 }

function JobCard({ job, change, disabled, profile }: { job: Job; change: (flag: Flag) => void; disabled: boolean; profile: string }) {
  const currentMatch = job.match_profile === profile
  return <article className="job-card">
    <div className="job-top">
      <div className="avatar">{(job.company || 'Job').slice(0, 2).toUpperCase()}</div>
      <button className="bookmark" aria-label={job.saved ? 'Remove saved job' : 'Save job'} aria-pressed={!!job.saved}
        disabled={disabled} onClick={() => change('saved')}><Bookmark size={19} fill={job.saved ? 'currentColor' : 'none'} /></button>
    </div>
    <div className="job-company">{job.company || 'Company not specified'}{job.freshness === 'new' ? <span className="badge green">New</span> : null}
      {job.is_new ? <span className="badge neutral">Unread</span> : null}
      {job.freshness !== 'new' && <span className="badge neutral">{freshnessText[job.freshness]}</span>}
      {currentMatch && job.match_decision && <span className={'badge ' + (['strong', 'possible'].includes(job.match_decision) ? 'green' : 'neutral')}>{job.match_decision.replaceAll('_', ' ')}</span>}
      {currentMatch && job.fit_score !== null && <span className="badge neutral" title="Normalized Jev fit diagnostic; not a hiring probability">Fit diagnostic · {Math.round(job.fit_score)}/100</span>}
      {job.discovery_method === 'demo' && <span className="badge neutral">Simulated</span>}</div>
    <h3><ExternalLink url={job.url}>{job.title} <ArrowUpRight size={15} /></ExternalLink></h3>
    <div className="job-meta"><span><MapPin size={14} />{job.location || 'Location unspecified'}</span>
      {job.employment_type && <span><BriefcaseBusiness size={14} />{job.employment_type}</span>}</div>
    <div className="job-dates"><span>Posted: {formatSourceDate(job.posted_at)}</span><span>First discovered: {formatSourceDate(job.first_seen)}</span></div>
    {job.match_reason && currentMatch && <p className="match-reason"><b>{job.discovery_method === 'demo' ? 'Simulated explanation' : 'Why it may fit'}</b>{job.match_reason}</p>}
    {currentMatch && job.match_details?.score_answers && Object.keys(job.match_details.score_answers).length > 0 && <div className="score-breakdown" aria-label="Diagnostic score signals, not hiring probabilities">
      <b>Diagnostic score signals <small>(not hiring probabilities)</small></b>
      {([['overall_fit', 'Overall fit'], ['skill_evidence_fit', 'Skill evidence'], ['responsibility_fit', 'Responsibilities'], ['experience_fit', 'Experience'], ['career_alignment_fit', 'Career alignment']] as const).map(([key, label]) => {
        const signal = job.match_details?.score_answers?.[key]
        return signal ? <span key={key}>{label}: {Math.round(signal.score * 25)}/100{typeof signal.confidence === 'number' ? ` · ${Math.round(signal.confidence * 100)}% confidence` : ''}</span> : null
      })}
    </div>}
    {currentMatch && job.match_details && (job.match_details.matched_evidence?.length || job.match_details.gaps?.length || job.match_details.role_responsibilities?.length || job.match_details.application_strategy?.length) ? <details className="match-evidence">
      <summary>CV and job evidence</summary>
      {job.match_details.score_interpretation && <p>{job.match_details.score_interpretation}</p>}
      {job.match_details.matched_evidence?.map((item, index) => <blockquote key={`match-${index}`}><b>{item.skill || item.responsibility || 'Matched evidence'}</b><p>CV: “{item.cv_quote}”</p><p>Job: “{item.jd_quote}”</p></blockquote>)}
      {job.match_details.gaps?.map((item, index) => <blockquote key={`gap-${index}`}><b>Gap · {item.area}</b><p>{item.detail}</p><p>Job requirement: “{item.jd_quote}”</p></blockquote>)}
      {job.match_details.role_responsibilities?.length ? <div><b>Observed responsibilities</b><ul>{job.match_details.role_responsibilities.map((item, index) => <li key={index}>{item.responsibility}: “{item.jd_quote}”</li>)}</ul></div> : null}
      {job.match_details.career_relevance && <p><b>Career relevance</b> {job.match_details.career_relevance}</p>}
      {job.match_details.application_strategy?.length ? <div><b>Application strategy</b><ul>{job.match_details.application_strategy.map((item, index) => <li key={index}>{item}</li>)}</ul></div> : null}
    </details> : null}
    <div className="job-footer">
      <small title={job.sources || 'Manual import'}>{job.sources || 'Manual import'}</small>
      <div><button className="text-button" disabled={disabled} aria-pressed={!!job.applied} onClick={() => change('applied')}>
        {job.applied ? '✓ Applied' : 'Mark applied'}</button>
      {job.is_new ? <button className="text-button" disabled={disabled} onClick={() => change('is_new')}>Mark read</button> : null}</div>
    </div>
  </article>
}

function EditableForm({ children, action, mutate, success, method = 'POST', disabled, reset = true, button }: {
  children: ReactNode; action: string; mutate: Mutate; success: string;
  method?: string; disabled: boolean; reset?: boolean; button: string
}) {
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const data = new FormData(form)
    if (action === 'preferences') {
      const levels = data.getAll('seniority_level').map(String)
      data.delete('seniority_level')
      data.set('seniority', levels.join(', '))
    }
    if (await mutate(() => request(action, method, Object.fromEntries(data)), success) && reset) form.reset()
  }
  return <form className="panel form" onSubmit={submit}>
    {children}<button className="primary" disabled={disabled}>{button}</button>
  </form>
}

function PreferencesForm({ preferences, mutate, disabled }: {
  preferences: Preferences; mutate: Mutate; disabled: boolean
}) {
  const locations = ['', 'Ho Chi Minh City', 'Hanoi', 'Da Nang', 'Remote (Vietnam)', 'Ho Chi Minh City, Remote (Vietnam)']
  const levels = Array.from(new Set(['Intern', 'Fresher', 'Junior', 'Mid-level', 'Senior', ...preferences.seniority.split(',').map(item => item.trim()).filter(Boolean)]))
  return <EditableForm action="preferences" method="PUT" mutate={mutate} success="Preferences saved."
    disabled={disabled} reset={false} button="Save preferences">
    <label>Search by<select name="search_mode" defaultValue={preferences.search_mode || 'title'}><option value="title">Job title</option><option value="jd">Desired responsibilities / JD</option></select></label>
    <label>Titles or role examples<input name="keywords" maxLength={300} defaultValue={preferences.keywords} placeholder="AI Engineer, Developer, Data Engineer" /></label>
    <label>What locations work for you?<input name="location" list="location-options" maxLength={150} defaultValue={preferences.location} placeholder="Any location, or enter a city" /><datalist id="location-options">{locations.filter(Boolean).map(location => <option key={location} value={location} />)}</datalist></label>
    <label>Describe your desired work<textarea name="desired_jd" maxLength={5000} rows={6} defaultValue={preferences.desired_jd} placeholder="Paste a job description or describe responsibilities and skills you want, e.g. build LLM/RAG applications, agent workflows, Python APIs…" /></label>
    <fieldset className="level-options"><legend>Experience level <span>(choose all that fit)</span></legend>
      {levels.map(level => <label key={level}><input type="checkbox" name="seniority_level" value={level} defaultChecked={preferences.seniority.split(',').map(item => item.trim().toLowerCase()).includes(level.toLowerCase())} />{level}</label>)}
    </fieldset>
    <p className="muted">Preferences apply to future syncs. Leave all fields blank to discover roles without filters.</p>
  </EditableForm>
}

function CVPanel({ mutate, disabled }: { mutate: Mutate; disabled: boolean }) {
  const [cv, setCV] = useState<CVProfile>({ active: false, consented: false, updated_at: null, text: '', sanitized_preview: '' })
  const [text, setText] = useState('')
  const [approve, setApprove] = useState(false)
  const [error, setError] = useState('')

  async function refresh() {
    const value = await request<CVProfile>('cv')
    setCV(value)
    setText(value.text || '')
  }
  useEffect(() => { void refresh().catch(cause => setError(cause instanceof Error ? cause.message : 'Could not load CV profile.')) }, [])

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    if (!file) return
    setError('')
    await mutate(async () => { setCV(await uploadCV(file)); setText((await request<CVProfile>('cv')).text || '') }, 'CV extracted locally. Review and redact it before enabling matching.')
    event.target.value = ''
  }
  async function saveText() {
    setError('')
    await mutate(async () => {
      const updated = await request<CVProfile>('cv', 'PUT', { text })
      setCV(updated)
      setText(updated.text || '')
      setApprove(false)
    }, 'CV text saved. Review consent again before matching.')
  }
  async function consent(value: boolean) {
    setError('')
    await mutate(async () => { setCV(await request<CVProfile>('cv/consent', 'POST', { consented: value })); setApprove(false) }, value ? 'CV matching consent enabled.' : 'CV matching consent withdrawn.')
  }
  async function remove() {
    setError('')
    await mutate(async () => { await request('cv', 'DELETE'); setCV({ active: false, consented: false, updated_at: null, text: '', sanitized_preview: '' }); setText(''); setApprove(false) }, 'Local CV and extracted text deleted.')
  }

  return <section className="panel form cv-panel" aria-labelledby="cv-heading">
    <h2 id="cv-heading">Private CV profile</h2>
    <p className="muted">PDF extraction runs on this computer. The PDF and its local path are never sent to providers. Review the text and redacted preview before granting matching consent.</p>
    <label>Upload or replace PDF<input type="file" accept="application/pdf,.pdf" onChange={event => void upload(event)} disabled={disabled} /></label>
    {error && <p className="notice error" role="alert">{error}</p>}
    {cv.active ? <>
      <label>Extracted text · edit or remove personal details<textarea rows={12} value={text} maxLength={100000} onChange={event => setText(event.target.value)} /></label>
      <button className="secondary" disabled={disabled || text === (cv.text || '')} onClick={() => void saveText()}>Save CV edits</button>
      <div><h3>Provider preview with automatic PII redaction</h3><pre className="cv-preview">{cv.sanitized_preview || 'No text available.'}</pre></div>
      <p className="muted">Direct email addresses, phone numbers, labelled addresses, and LinkedIn/GitHub profile links are removed from provider text. Review this preview before consenting.</p>
      {cv.consented ? <div className="consent-row"><span className="badge green">CV matching consent active</span><button className="text-button" disabled={disabled} onClick={() => void consent(false)}>Withdraw consent</button></div> : <>
        <label className="check"><input type="checkbox" checked={approve} onChange={event => setApprove(event.target.checked)} /> I approve sending only the redacted CV text to Jev and DeepSeek for job matching and explanations.</label>
        <button className="secondary" disabled={disabled || !approve} onClick={() => void consent(true)}>Enable CV matching</button>
      </>}
      <button className="text-button danger-text" disabled={disabled} onClick={() => void remove()}>Delete local CV</button>
    </> : <p className="muted">No CV stored. Matching will use your career preferences only.</p>}
  </section>
}

function App() {
  const [page, setPage] = useState<Page>('Discover')
  const [state, setState] = useState<State>()
  const [loadError, setLoadError] = useState('')
  const [message, setMessage] = useState<{ text: string; error?: boolean }>()
  const [query, setQuery] = useState('')
  const [unreadOnly, setUnreadOnly] = useState(false)
  const [postedWithin, setPostedWithin] = useState<PostedWindow>('30d')
  const [includeUnknownDates, setIncludeUnknownDates] = useState(true)
  const [showOtherDecisions, setShowOtherDecisions] = useState(false)
  const [jobSort, setJobSort] = useState<JobSort>('posted')
  const [writing, setWriting] = useState(false)
  const mutationVersion = useRef(0)
  const mutationPending = useRef(false)

  useEffect(() => {
    let active = true
    let timer: ReturnType<typeof setTimeout>
    async function refresh() {
      const version = mutationVersion.current
      try {
        if (mutationPending.current) return
        const value = await request<State>('state')
        if (active && version === mutationVersion.current) { setState(value); setLoadError('') }
      } catch (error) {
        if (active && version === mutationVersion.current) setLoadError(error instanceof Error ? error.message : 'Could not connect to TinyJobRadar.')
      } finally {
        if (active) timer = setTimeout(refresh, 1800)
      }
    }
    void refresh()
    return () => { active = false; clearTimeout(timer) }
  }, [])

  const mutate: Mutate = async (operation, success) => {
    if (mutationPending.current) return false
    mutationPending.current = true
    mutationVersion.current++
    setWriting(true)
    setMessage(undefined)
    try {
      await operation()
      setState(await request<State>('state'))
      setMessage({ text: success })
      return true
    } catch (error) {
      setMessage({ text: error instanceof Error ? error.message : 'Request failed.', error: true })
      return false
    } finally {
      mutationPending.current = false
      setWriting(false)
    }
  }

  async function sync(id?: string) {
    if (await mutate(() => request(id ? 'sync?source_id=' + encodeURIComponent(id) : 'sync', 'POST'), 'Sync started.')) {
      setPage('Sync history')
    }
  }

  function change(job: Job, flag: Flag) {
    const payload = { url: job.url, [flag]: !job[flag] }
    const success = {
      saved: job.saved ? 'Job removed from saved.' : 'Job saved.',
      applied: job.applied ? 'Application status cleared.' : 'Job marked applied.',
      is_new: 'Job marked read.',
    }
    void mutate(() => request('jobs/state', 'POST', payload), success[flag])
  }

  const syncing = state?.runs.some(pending) ?? false
  const activeSources = state?.sources.filter(source => source.active).length ?? 0
  const availableSources = state?.sources.filter(source => source.active && !source.blocked).length ?? 0
  const canSync = !!state && (state.mode === 'demo' || state.configured) && !writing && !syncing
  const jobs = state?.jobs.filter(job =>
    (page === 'Discover' || (page === 'Saved' ? job.saved : job.applied)) &&
    (page !== 'Discover' || state.preferences.search_mode !== 'jd' || showOtherDecisions ||
      (job.match_profile === state.search_profile && ['strong', 'possible'].includes(job.match_decision || ''))) &&
    (!unreadOnly || job.is_new) &&
    (reliablePostedDate(job) ? withinPostedWindow(job, postedWithin) : includeUnknownDates) &&
    [job.title, job.company, job.location, job.employment_type, job.description, job.match_reason].join(' ').toLowerCase().includes(query.trim().toLowerCase())
  ).sort((a, b) => {
    if (jobSort === 'discovered') return Date.parse(b.first_seen) - Date.parse(a.first_seen)
    if (jobSort === 'fit' && state?.preferences.search_mode === 'jd') {
      const aRank = a.match_profile === state.search_profile ? (decisionRank[a.match_decision || ''] ?? 5) : 6
      const bRank = b.match_profile === state.search_profile ? (decisionRank[b.match_decision || ''] ?? 5) : 6
      const bandDifference = aRank - bRank
      if (bandDifference) return bandDifference
      const freshnessDifference = freshnessBand(a) - freshnessBand(b)
      if (freshnessDifference) return freshnessDifference
      const scoreDifference = aRank < 5 ? (b.fit_score ?? -1) - (a.fit_score ?? -1) : 0
      if (scoreDifference) return scoreDifference
    }
    const aDate = reliablePostedDate(a) && a.posted_at ? Date.parse(a.posted_at) : Number.NEGATIVE_INFINITY
    const bDate = reliablePostedDate(b) && b.posted_at ? Date.parse(b.posted_at) : Number.NEGATIVE_INFINITY
    return bDate - aDate
  }) ?? []
  const datedJobs = jobs.filter(reliablePostedDate)
  const unknownDateJobs = jobs.filter(job => !reliablePostedDate(job))

  function navigate(next: Page) {
    setPage(next)
    setMessage(undefined)
    setQuery('')
    setUnreadOnly(false)
    setPostedWithin('30d')
    setIncludeUnknownDates(true)
    setShowOtherDecisions(false)
    setJobSort('posted')
  }

  return <div className="shell">
    <aside className="sidebar">
      <button className="brand" onClick={() => navigate('Discover')}><span><Radar size={24} /></span>TinyJobRadar</button>
      <nav aria-label="Workspace">
        {menu.map(({ title, icon: Icon }) => <button key={title} className={page === title ? 'selected' : ''}
          aria-current={page === title ? 'page' : undefined} onClick={() => navigate(title)}><Icon size={18} />{title}</button>)}
      </nav>
      <div className="sidebar-foot"><i />{state?.mode === 'demo' ? 'Demo · simulated data' : state?.mode === 'live' ? 'Live · TinyFish' : 'Connecting'}</div>
    </aside>
    <main>
      <header className="topbar"><span>Workspace <b>/</b> {page}</span><button className="primary" disabled={!canSync || !availableSources}
        onClick={() => void sync()}><RefreshCw size={16} className={syncing ? 'spin' : ''} />{syncing ? 'Sync in progress' : 'Sync sources'}</button></header>
      <div className="content">
        <h1>{titles[page]}</h1>
        {message && <div role={message.error ? 'alert' : 'status'} className={message.error ? 'notice error' : 'notice'}>{message.text}</div>}
        {loadError && <div role="alert" className="notice error">{loadError}</div>}
        {!state && !loadError && <p role="status" className="muted">Loading workspace…</p>}
        {state?.mode === 'live' && !state.configured && <p role="alert" className="notice error">Set TINYFISH_API_KEY in .env and restart to enable sync.</p>}
        {state && feed.has(page) && <>
          {page === 'Discover' && <div className="stats">
            {[
              { icon: BriefcaseBusiness, label: 'Discovered', value: state.jobs.length },
              { icon: Compass, label: 'Unread', value: state.jobs.filter(job => job.is_new).length },
              { icon: Building2, label: 'Active sources', value: activeSources },
            ].map(({ icon: Icon, label, value }) => <div className="stat" key={label}><span><Icon size={19} /></span><div><small>{label}</small><strong>{value}</strong></div></div>)}
          </div>}
          <div className="toolbar">
            <label className="search"><Search size={18} /><input aria-label="Search jobs" value={query} onChange={event => setQuery(event.target.value)}
              placeholder="Filter collected jobs by title, company, location or JD" /></label>
            <label className="filter-select">Posted within<select aria-label="Posted within" value={postedWithin} onChange={event => setPostedWithin(event.target.value as PostedWindow)}>
              <option value="24h">24 hours</option><option value="3d">3 days</option><option value="7d">7 days</option><option value="14d">14 days</option><option value="30d">30 days</option><option value="any">Any time</option>
            </select></label>
            <label className="filter-select">Sort by<select aria-label="Sort jobs" value={jobSort} onChange={event => setJobSort(event.target.value as JobSort)}>
              <option value="posted">Newest posting</option><option value="fit">Best fit + recency</option><option value="discovered">Recently discovered</option>
            </select></label>
            <label className="check"><input type="checkbox" checked={includeUnknownDates} onChange={event => setIncludeUnknownDates(event.target.checked)} /> Include date unavailable</label>
            {page === 'Discover' && state.preferences.search_mode === 'jd' && <label className="check"><input type="checkbox" checked={showOtherDecisions} onChange={event => setShowOtherDecisions(event.target.checked)} /> Show other decisions</label>}
            <label className="check"><input type="checkbox" checked={unreadOnly} onChange={event => setUnreadOnly(event.target.checked)} /> Unread only</label>
          </div>
          <p className="result-count">{jobs.length} {jobs.length === 1 ? 'job' : 'jobs'}{page === 'Discover' ? ` · ${state.preferences.search_mode === 'jd' ? 'Next sync: desired JD' : 'Next sync: title search'} · ${state.preferences.location || 'anywhere'}` : ''}</p>
          {jobs.length ? <>
            {datedJobs.length > 0 && <section className="feed-group" aria-label="Jobs with posting dates"><h2 className="feed-section-title">Posted within selected period</h2><div className="job-grid">{datedJobs.map(job => <JobCard key={job.url} job={job} change={flag => change(job, flag)} disabled={writing} profile={state.search_profile} />)}</div></section>}
            {unknownDateJobs.length > 0 && <section className="feed-group" aria-label="Jobs without a verified posting date"><h2 className="feed-section-title">Date unavailable · newly discovered or undated</h2><div className="job-grid">{unknownDateJobs.map(job => <JobCard key={job.url} job={job} change={flag => change(job, flag)} disabled={writing} profile={state.search_profile} />)}</div></section>}
          </>
            : <Empty title="No jobs to show" detail={query || unreadOnly || postedWithin !== '30d' || !includeUnknownDates ? 'Try a different search or adjust the date filters.'
              : page === 'Discover' ? 'Add a source to your watchlist and run a sync.' : 'Track roles from your Discover feed.'} />}
        </>}
        {state && page === 'Watchlist' && <>
          <EditableForm action="sources" mutate={mutate} success="Source added." disabled={writing} button="Add source">
            <h2>Add a source</h2>
            <label>Name<input name="name" required maxLength={100} placeholder="Company or job board" /></label>
            <label>Public career or listings URL<input name="url" type="url" maxLength={2000} placeholder="https://…" required /></label>
            <label>Source type<select name="kind"><option value="company">Company career page</option><option value="board">Recruitment platform</option></select></label>
          </EditableForm>
          <section className="stack" aria-label="Sources">
            {state.sources.map(source => <article className="panel line-item" key={source.id}>
              <div><h3>{source.name}</h3><small>{source.kind === 'company' ? 'Company careers' : 'Recruitment platform'} · <ExternalLink url={source.url}>Open source <ArrowUpRight size={13} /></ExternalLink></small></div>
              <div className="flex flex-wrap gap-2">{source.blocked ? <span className="source-blocked">Blocked · {source.blocked_reason || 'Access restriction'}</span> : null}
                <button className="secondary" disabled={!canSync || !source.active} onClick={() => void sync(source.id)}>{source.blocked ? 'Retry source' : 'Sync source'}</button>
                {state.mode === 'live' && source.active && !source.blocked && <button className="secondary" disabled={!canSync} onClick={() => {
                  if (window.confirm(`Start a potentially billable TinyAgent fallback for ${source.name}? It will only reveal first page listing links and stop at access restrictions.`)) {
                    void mutate(() => request('sources/' + encodeURIComponent(source.id) + '/agent-fallback', 'POST', {confirm_paid_run: true}), 'Approved TinyAgent fallback started.')
                  }
                }}>Interactive fallback…</button>}
                <button className="secondary" disabled={writing} onClick={() => void mutate(
                  () => request('sources/' + encodeURIComponent(source.id) + '/toggle', 'POST'), source.active ? 'Source paused.' : 'Source followed.'
                )}>{source.active ? 'Pause' : 'Follow'}</button>
                <button className="danger" disabled={writing} onClick={() => {
                  if (window.confirm(`Delete ${source.name} from your watchlist?`)) {
                    void mutate(
                      () => request('sources/' + encodeURIComponent(source.id), 'DELETE'),
                      `${source.name} deleted.`,
                    )
                  }
                }}><Trash2 size={15} />Delete</button></div>
            </article>)}
            {!state.sources.length && <Empty title="No sources yet" detail="Add a public careers page or recruitment board." />}
          </section>
        </>}
        {state && page === 'Sync history' && (state.runs.length ? <section className="stack" aria-label="Recent runs">
          {state.runs.map(run => <article className="panel run" key={run.id}>
            <div className="run-heading"><h3>{run.name}</h3><span className={'badge ' + (run.status === 'completed' ? 'green' : ['failed', 'blocked'].includes(run.status) ? 'red' : 'neutral')}>{run.status}</span></div>
            <p>{run.progress}</p>
            {pending(run) && <progress aria-label={run.name + ' progress'} />}
            <small>{run.found} stored · {run.added} new · {run.discovered_urls} discovered · {run.fetched_urls} fetched · {run.matched_jobs} matched · {run.rejected_jobs} rejected · {run.needs_review_jobs} needs review · {run.failed_urls} failed{run.elapsed_seconds != null ? ' · ' + run.elapsed_seconds + ' s' : ''} · {new Date(run.started).toLocaleString()}</small>
            {(run.jev_input_tokens || run.jev_output_tokens || run.deepseek_input_tokens || run.deepseek_output_tokens) > 0 && <small>Jev tokens: {run.jev_input_tokens.toLocaleString()} in / {run.jev_output_tokens.toLocaleString()} out · DeepSeek tokens: {run.deepseek_input_tokens.toLocaleString()} in / {run.deepseek_output_tokens.toLocaleString()} out</small>}
            {(run.agent_steps != null || run.agent_estimated_cost_usd != null) && <small>Agent steps: {run.agent_steps ?? 'not reported'}{run.agent_estimated_cost_usd != null ? ` · estimated cost $${run.agent_estimated_cost_usd.toFixed(3)} USD` : ''}</small>}
            {run.remote_id && <small className="run-id">Remote run {run.remote_id}</small>}
            {run.error && <p className="run-error">{run.error}</p>}
          </article>)}
        </section> : <Empty title="No sync runs yet" detail="Run a sync to see source progress and results." />)}
        {state && page === 'Preferences' && <div className="preferences-stack"><PreferencesForm preferences={state.preferences} mutate={mutate} disabled={writing} /><CVPanel mutate={mutate} disabled={writing} /></div>}
        {state && page === 'Manual import' && <EditableForm action="jobs/import" mutate={mutate} success="Job imported." disabled={writing} button="Import job">
          <label>Job URL<input name="job_url" type="url" maxLength={2000} required /></label>
          <label>Title<input name="title" maxLength={300} required /></label>
          <label>Company<input name="company" maxLength={200} /></label>
          <label>Location<input name="location" maxLength={200} /></label>
        </EditableForm>}
    </div>
    </main>
  </div>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
