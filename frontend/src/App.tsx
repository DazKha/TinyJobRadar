import { useCallback, useEffect, useState } from 'react'
import {
  Activity, ArrowDownUp, ArrowRight, ArrowUpRight, Bookmark, BriefcaseBusiness,
  Building2, Check, CheckCheck, ChevronDown, Clock3, ExternalLink, FileText,
  Globe2, LoaderCircle, MapPin, MoreHorizontal, Plus, Radar, RefreshCw,
  Settings2, ShieldCheck, Sparkles, Trash2, Upload, X,
} from 'lucide-react'
import { api } from './api'
import type { Job, Preferences, Source, SyncSummary } from './types'

type Screen = 'radar' | 'watchlist' | 'saved' | 'settings'

const navItems: { id: Screen; label: string; icon: typeof Radar }[] = [
  { id: 'radar', label: 'Radar', icon: Radar },
  { id: 'watchlist', label: 'Watchlist', icon: Bookmark },
  { id: 'saved', label: 'Saved', icon: Bookmark },
  { id: 'settings', label: 'Settings', icon: Settings2 },
]

const emptyPreferences: Preferences = {
  roles: [], desired_work: '', location: [], seniority: [], employment_type: [],
  interactive_fallback_enabled: false,
  daily_refresh_enabled: false, daily_refresh_time: '08:00', timezone: 'Asia/Ho_Chi_Minh',
}

function formatDate(value?: string | null) {
  if (!value) return 'Posting date unavailable'
  return new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric', year: 'numeric' }).format(new Date(`${value}T12:00:00`))
}

function formatLocation(value?: string | null) {
  return value?.split(',').map((part) => part.trim()).filter(Boolean).join(', ') ?? ''
}

function timeAgo(value?: string | null) {
  if (!value) return 'Never checked'
  const minutes = Math.max(0, Math.floor((Date.now() - new Date(value).getTime()) / 60000))
  if (minutes < 1) return 'Just now'
  if (minutes < 60) return `${minutes}m ago`
  if (minutes < 1440) return `${Math.floor(minutes / 60)}h ago`
  return `${Math.floor(minutes / 1440)}d ago`
}

function toLines(value: string) {
  return value.split(/[\n,]/).map((part) => part.trim()).filter(Boolean)
}

function App() {
  const [screen, setScreen] = useState<Screen>('radar')
  const [sources, setSources] = useState<Source[]>([])
  const [preferences, setPreferences] = useState<Preferences>(emptyPreferences)
  const [jobs, setJobs] = useState<Job[]>([])
  const [selectedJob, setSelectedJob] = useState<Job | null>(null)
  const [loadingJob, setLoadingJob] = useState(false)
  const [jobTab, setJobTab] = useState('for_you')
  const [sort, setSort] = useState('posted')
  const [syncing, setSyncing] = useState(false)
  const [syncProgress, setSyncProgress] = useState('')
  const [summary, setSummary] = useState<SyncSummary | null>(null)
  const [lastRefresh, setLastRefresh] = useState<string | null>(null)
  const [toast, setToast] = useState('')
  const [loadError, setLoadError] = useState('')

  const refreshSources = useCallback(async () => {
    const data = await api.sources()
    setSources(data)
  }, [])

  const refreshJobs = useCallback(async (tab = jobTab, order = sort) => {
    const data = await api.jobs(tab, order)
    setJobs(data)
  }, [jobTab, sort])

  const refreshStatus = useCallback(async () => {
    const data = await api.syncStatus()
    setSyncing(data.active)
    setSyncProgress(data.progress?.message ?? '')
    if (data.result) {
      const result = data.result as SyncSummary & { ended_at?: string }
      setSummary(result)
      setLastRefresh(result.ended_at ?? null)
    }
  }, [])

  useEffect(() => {
    Promise.all([refreshSources(), api.preferences(), refreshStatus()])
      .then(([, prefs]) => setPreferences(prefs))
      .catch((error: Error) => setLoadError(error.message))
  }, [refreshSources, refreshStatus])

  useEffect(() => {
    refreshJobs().catch((error: Error) => setLoadError(error.message))
  }, [refreshJobs, screen, jobTab, sort])

  useEffect(() => {
    if (!syncing) return
    const timer = window.setInterval(() => {
      refreshStatus().then(() => {
        api.jobs(jobTab, sort).then(setJobs).catch(() => undefined)
        api.sources().then(setSources).catch(() => undefined)
      }).catch(() => undefined)
    }, 1800)
    return () => window.clearInterval(timer)
  }, [syncing, refreshStatus, jobTab, sort])

  useEffect(() => {
    if (!toast) return
    const timer = window.setTimeout(() => setToast(''), 6000)
    return () => window.clearTimeout(timer)
  }, [toast])

  const handleRefresh = async () => {
    setLoadError('')
    setSummary(null)
    try {
      await api.startSync()
      setSyncing(true)
      setSyncProgress('Checking watched websites')
    } catch (error) {
      setToast(error instanceof Error ? error.message : 'Could not start refresh')
    }
  }

  const handleDiscover = async () => {
    setLoadError('')
    setSummary(null)
    try {
      await api.discover()
      setSyncing(true)
      setSyncProgress('Searching public job postings')
      setJobTab('all')
    } catch (error) { setToast(error instanceof Error ? error.message : 'Could not start discovery') }
  }

  const handleSourceRefresh = async (source: Source) => {
    try {
      await api.refreshSource(source.id)
      setSyncing(true)
      setSyncProgress(`Checking ${source.name}`)
      setToast(`Checking ${source.name}…`)
    } catch (error) { setToast(error instanceof Error ? error.message : 'Could not start source check') }
  }

  const openJob = async (job: Job) => {
    setLoadingJob(true)
    setSelectedJob(job)
    try { setSelectedJob(await api.job(job.id)) }
    catch (error) { setToast(error instanceof Error ? error.message : 'Could not open job') }
    finally { setLoadingJob(false) }
  }

  const updateJob = async (job: Job, patch: { saved?: boolean; applied?: boolean }) => {
    try {
      const updated = await api.updateJob(job.id, patch)
      setJobs((items) => items.map((item) => item.id === job.id ? { ...item, ...updated } : item))
      setSelectedJob((current) => current?.id === job.id ? { ...current, ...updated } : current)
    } catch (error) { setToast(error instanceof Error ? error.message : 'Could not update job') }
  }

  const dismissJob = async (job: Job) => {
    try {
      await api.deleteJob(job.id)
      setJobs((items) => items.filter((item) => item.id !== job.id))
      setSelectedJob((current) => current?.id === job.id ? null : current)
      setToast('Job and its saved/applied history were deleted. It can be discovered again later.')
    } catch (error) { setToast(error instanceof Error ? error.message : 'Could not remove job from Radar') }
  }

  const navigate = (item: Screen) => {
    setScreen(item)
    if (item === 'radar') setJobTab('for_you')
    if (item === 'saved') setJobTab('saved')
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-lockup">
          <span className="brand-mark"><Radar size={18} strokeWidth={1.8} /></span>
          <span className="brand-name">TinyJob<span>Radar</span></span>
        </div>
        <div className="workspace-label">PERSONAL WORKSPACE</div>
        <nav className="side-nav" aria-label="Main navigation">
          {navItems.map(({ id, label, icon: Icon }) => (
            <button key={id} className={`nav-item ${screen === id ? 'active' : ''}`} onClick={() => navigate(id)}>
              <Icon size={17} strokeWidth={1.8} /> <span>{label}</span>
              {id === 'watchlist' && sources.length > 0 && <span className="nav-count">{sources.length}</span>}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="privacy-note"><ShieldCheck size={15} /><span>Private by default</span></div>
          <button className="sidebar-history" onClick={() => setToast('Sync history is available from the refresh status below.') }>
            <Activity size={15} /><span>Sync history</span><ArrowUpRight size={13} />
          </button>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="mobile-brand"><span className="brand-mark"><Radar size={17} /></span><span>TinyJobRadar</span></div>
          <div className="topbar-status">
            <span className={`status-dot ${syncing ? 'busy' : ''}`} />
            <span>{syncing ? syncProgress || 'Refreshing' : lastRefresh ? `Last checked ${timeAgo(lastRefresh)}` : 'Ready when you are'}</span>
          </div>
          <button className="top-refresh" onClick={handleRefresh} disabled={syncing}>
            {syncing ? <LoaderCircle size={15} className="spin" /> : <RefreshCw size={15} />}
            <span>{syncing ? 'Refreshing' : 'Refresh'}</span>
          </button>
        </header>

        <div className="content-wrap">
          {loadError && <div className="inline-alert"><span>{loadError}</span><button onClick={() => setLoadError('')} aria-label="Dismiss"><X size={15} /></button></div>}
          {toast && <div className="toast-note"><Check size={15} /><span>{toast}</span><button onClick={() => setToast('')} aria-label="Dismiss"><X size={15} /></button></div>}
          {summary?.status === 'partial' && summary.source_results?.some((source) => source.status !== 'success') && (
            <div className="partial-banner"><Activity size={16} /><span>Some sources could not be fully checked. Results below include verified postings only.</span><button onClick={() => setScreen('watchlist')}>Review sources <ArrowRight size={13} /></button></div>
          )}

          {screen === 'radar' && <RadarScreen
            jobs={jobs} tab={jobTab} setTab={setJobTab} sort={sort} setSort={setSort}
            sources={sources} preferences={preferences} summary={summary} syncing={syncing} onOpen={openJob}
            onToggleSave={(job) => updateJob(job, { saved: !job.saved })} onDismiss={dismissJob} onGoSettings={() => navigate('settings')} onGoWatchlist={() => navigate('watchlist')} onDiscover={handleDiscover}
          />}
          {screen === 'watchlist' && <WatchlistScreen sources={sources} onRefresh={refreshSources} onToast={setToast} onCheck={handleSourceRefresh} />}
          {screen === 'saved' && <SavedScreen jobs={jobs} view={jobTab} onView={setJobTab} onOpen={openJob} onToggleSave={(job) => updateJob(job, { saved: !job.saved })} onMarkApplied={(job) => updateJob(job, { applied: !job.applied })} />}
          {screen === 'settings' && <SettingsScreen preferences={preferences} onPreferences={setPreferences} onSave={async (next) => { const saved = await api.savePreferences(next); setPreferences(saved); try { await api.refreshMatching(); setSyncing(true); setSyncProgress('Refreshing fit against saved jobs'); setToast('Preferences saved. Rechecking existing verified jobs without fetching them again.') } catch (error) { setToast(error instanceof Error && error.message.includes('already running') ? 'Preferences saved. The active refresh will use them on its next run.' : 'Preferences saved. Fit will update on the next refresh.') } }} onToast={setToast} />}
        </div>
      </main>

      <nav className="mobile-nav" aria-label="Mobile navigation">
        {navItems.map(({ id, label, icon: Icon }) => <button key={id} className={screen === id ? 'active' : ''} onClick={() => navigate(id)}><Icon size={18} /><span>{label}</span></button>)}
      </nav>

      {selectedJob && <JobDrawer job={selectedJob} loading={loadingJob} onClose={() => setSelectedJob(null)} onSave={() => updateJob(selectedJob, { saved: !selectedJob.saved })} onApplied={() => updateJob(selectedJob, { applied: !selectedJob.applied })} onExplain={async () => {
        try { const updated = await api.explainJob(selectedJob.id); setSelectedJob(updated); if (updated.explanation_error) setToast(updated.explanation_error) }
        catch (error) { setToast(error instanceof Error ? error.message : 'Could not generate explanation') }
      }} />}
    </div>
  )
}

function PageHeading({ title, subtitle, actions }: { title: string; subtitle: string; actions?: React.ReactNode }) {
  return <div className="page-heading"><div><h1>{title}</h1><p>{subtitle}</p></div>{actions && <div className="page-heading-actions">{actions}</div>}</div>
}

function RadarScreen({ jobs, tab, setTab, sort, setSort, sources, preferences, summary, syncing, onOpen, onToggleSave, onDismiss, onGoSettings, onGoWatchlist, onDiscover }: {
  jobs: Job[]; tab: string; setTab: (v: string) => void; sort: string; setSort: (v: string) => void; sources: Source[]; preferences: Preferences; summary: SyncSummary | null; syncing: boolean; onOpen: (job: Job) => void; onToggleSave: (job: Job) => void; onDismiss: (job: Job) => void; onGoSettings: () => void; onGoWatchlist: () => void; onDiscover: () => Promise<void>
}) {
  const tabs = [{ id: 'for_you', label: 'For you' }, { id: 'worth_exploring', label: 'Worth exploring' }, { id: 'all', label: 'All jobs' }, { id: 'new', label: 'New' }]
  const recommended = jobs.filter((job) => ['priority', 'worth_exploring'].includes(job.evaluation?.recommendation_group ?? '')).length
  const headline = summary?.message ?? (summary ? `${summary.new_discoveries ?? 0} new jobs · ${recommended} recommended · ${summary.sources_checked ?? 0} sources checked` : `${sources.filter((source) => source.enabled).length} sources on your watchlist`)
  const hasSetup = sources.length > 0 && (!!summary || jobs.length > 0)
  return <>
    <PageHeading title="Your radar" subtitle={headline} actions={<><button className="button-secondary" onClick={onDiscover} disabled={syncing}>{syncing ? <LoaderCircle size={15} className="spin" /> : <Globe2 size={15} />}Discover jobs</button><button className="button-primary" onClick={() => document.querySelector<HTMLButtonElement>('.top-refresh')?.click()} disabled={syncing}>{syncing ? <LoaderCircle size={15} className="spin" /> : <RefreshCw size={15} />}{syncing ? 'Refreshing' : 'Refresh watchlist'}</button></>} />
    {summary && <div className="summary-line"><span><CheckCheck size={15} /> {summary.new_discoveries ?? 0} new discoveries</span><span>{summary.recently_posted ?? 0} verified recent</span><span>{summary.detail_fetches_avoided ?? 0} detail fetches avoided</span></div>}
    <div className="list-toolbar">
      <div className="segmented-tabs">{tabs.map((item) => <button key={item.id} className={tab === item.id ? 'selected' : ''} onClick={() => setTab(item.id)}>{item.label}</button>)}</div>
      <label className="sort-control"><ArrowDownUp size={14} /><select value={sort} onChange={(event) => setSort(event.target.value)}><option value="posted">Posting date</option><option value="fit">Job fit</option></select><ChevronDown size={13} /></label>
    </div>
    {jobs.length ? <div className="job-list">{jobs.map((job) => <JobRow key={job.id} job={job} onOpen={() => onOpen(job)} onToggleSave={() => onToggleSave(job)} onDismiss={() => onDismiss(job)} />)}</div> : (
      <div className="empty-state">
        <div className="empty-icon"><Radar size={22} /></div>
        <h2>{!hasSetup ? 'Set up your radar' : tab === 'for_you' ? 'No recommendations yet' : tab === 'worth_exploring' ? 'Nothing to explore yet' : tab === 'new' ? 'Nothing new on your radar' : 'No verified jobs yet'}</h2>
        <p>{!sources.length ? 'Add a career site or job board, then tell TinyJobRadar what kind of work you want.' : !preferences.roles.length && !preferences.desired_work ? 'Add a few role preferences so each verified posting can be assessed for fit.' : syncing ? 'Your watched websites are being checked. Verified results will appear here.' : 'The last check found no verified jobs for this view. Refresh again after updating your watchlist or preferences.'}</p>
        <div className="empty-actions">{!sources.length && <button className="button-primary" onClick={onGoWatchlist}><Plus size={15} /> Add a source</button>}<button className="button-secondary" onClick={onGoSettings}>{!preferences.roles.length ? 'Set preferences' : 'Review settings'} <ArrowRight size={14} /></button></div>
      </div>
    )}
    {!sources.length && jobs.length > 0 && <div className="quiet-footer">Add another company or job board from <button onClick={onGoWatchlist}>Watchlist</button>.</div>}
  </>
}

function JobRow({ job, onOpen, onToggleSave, onDismiss }: { job: Job; onOpen: () => void; onToggleSave: () => void; onDismiss?: () => void }) {
  const fit = job.evaluation
  const reason = job.explanation?.summary.text ?? (fit ? fit.qualification_evidence_status === 'unknown' ? `${fit.career_alignment}% career alignment; qualifications are unverified without candidate evidence.` : `${(fit.recommendation_group || fit.decision).replaceAll('_', ' ')} based on the verified responsibilities.` : 'Fit assessment pending.')
  return <article className="job-row" onClick={onOpen} tabIndex={0} onKeyDown={(event) => event.key === 'Enter' && onOpen()}>
    <div className="job-row-main">
      <div className="job-row-titleline"><h3>{job.title}</h3>{job.discovery_state === 'new_since_last_refresh' && <span className="new-pill">Newly discovered</span>}{job.freshness === 'recently_posted' && <span className="new-pill">Newly posted</span>}{job.lifecycle_status === 'active' && <span className="new-pill">Active at check</span>}{job.lifecycle_status === 'closed' && <span className="new-pill">Expired</span>}{job.lifecycle_status === 'possibly_unavailable' && <span className="new-pill">Possibly unavailable</span>}{(!job.lifecycle_status || job.lifecycle_status === 'unknown') && <span className="new-pill">Availability unknown</span>}</div>
      <div className="job-meta"><span className="company-name">{job.company}</span>{formatLocation(job.location) && <><span className="meta-dot">·</span><span>{formatLocation(job.location)}</span></>}{job.employment_type && <><span className="meta-dot">·</span><span>{job.employment_type}</span></>}</div>
      <p className="job-reason">{reason}</p>
    </div>
    <div className="job-row-side">
      <div className="job-side-date"><span>{formatDate(job.posted_at)}</span>{fit && <span className={`fit-label ${fit.recommendation_group || fit.decision}`}>{(fit.recommendation_group || fit.decision).replaceAll('_', ' ')}</span>}</div>
      {fit && <div className="career-meter-label">Responsibility alignment {fit.responsibility_alignment ?? fit.career_alignment}</div>}
      {fit && <div className="fit-meter" aria-label={`${fit.responsibility_alignment ?? fit.career_alignment}% responsibility alignment`}><span style={{ width: `${fit.career_alignment}%` }} /></div>}
      <div className="job-row-actions">
        <button className={`icon-button save-button ${job.saved ? 'saved' : ''}`} onClick={(event) => { event.stopPropagation(); onToggleSave() }} aria-label={job.saved ? 'Remove saved job' : 'Save job'} title={job.saved ? 'Saved' : 'Save job'}><Bookmark size={16} fill={job.saved ? 'currentColor' : 'none'} /></button>
        {onDismiss && <button className="icon-button dismiss-button" onClick={(event) => { event.stopPropagation(); onDismiss() }} aria-label="Delete job and history" title="Delete job and history"><X size={16} /></button>}
      </div>
    </div>
  </article>
}

function JobDrawer({ job, loading, onClose, onSave, onApplied, onExplain }: { job: Job; loading: boolean; onClose: () => void; onSave: () => void; onApplied: () => void; onExplain: () => Promise<void> }) {
  const [explaining, setExplaining] = useState(false)
  const explanation = job.explanation
  const generateExplanation = async () => {
    setExplaining(true)
    await onExplain()
    setExplaining(false)
  }
  return <div className="drawer-backdrop" onClick={onClose}>
    <aside className="job-drawer" onClick={(event) => event.stopPropagation()} aria-label="Job details">
      <div className="drawer-header"><span className="drawer-label"><BriefcaseBusiness size={14} /> JOB DETAILS</span><button className="icon-button" onClick={onClose} aria-label="Close"><X size={18} /></button></div>
      {loading ? <div className="drawer-loading"><LoaderCircle className="spin" size={22} /> Loading verified job details…</div> : <>
        <div className="drawer-title"><h2>{job.title}</h2><p>{job.company}</p></div>
        <div className="drawer-facts"><span><MapPin size={14} /> {formatLocation(job.location) || 'Location unavailable'}</span><span><Clock3 size={14} /> {job.employment_type || 'Employment type unavailable'}</span><span><Activity size={14} /> {formatDate(job.posted_at)}</span><span>{job.lifecycle_status === 'active' ? 'Active at last check' : job.lifecycle_status === 'closed' ? 'Expired or closed' : job.lifecycle_status === 'possibly_unavailable' ? 'Possibly unavailable' : 'Availability unknown'}</span></div>
        <div className="drawer-actions"><button className={`button-secondary ${job.saved ? 'active-save' : ''}`} onClick={onSave}><Bookmark size={15} fill={job.saved ? 'currentColor' : 'none'} />{job.saved ? 'Saved' : 'Save job'}</button><button className={`button-secondary ${job.applied ? 'active-save' : ''}`} onClick={onApplied}>{job.applied ? <Check size={15} /> : <CheckCheck size={15} />}{job.applied ? 'Applied' : 'Mark applied'}</button><button className="button-secondary" onClick={generateExplanation} disabled={explaining}>{explaining ? <LoaderCircle className="spin" size={15} /> : <Sparkles size={15} />}{explaining ? 'Generating' : explanation ? 'Refresh explanation' : 'Explain fit'}</button></div>
        {job.evaluation && <section className="drawer-section fit-section"><div className="section-titleline"><h3>Application recommendation and fit</h3><span className={`decision-badge ${job.evaluation.recommendation_group || job.evaluation.decision}`}>{(job.evaluation.recommendation_group || job.evaluation.decision).replaceAll('_', ' ')}</span></div><div className="fit-score-line"><strong>{job.evaluation.application_recommendation ?? job.evaluation.recommendation_group?.replaceAll('_', ' ')}</strong><span>Application recommendation</span><small>Responsibility alignment: {job.evaluation.responsibility_alignment ?? job.evaluation.career_alignment}/100 · Seniority: {job.evaluation.seniority_alignment ?? 'historical / unknown'}</small></div><div className="score-grid"><div><span>Qualification evidence</span><strong>{qualificationLabel(job.evaluation.qualification_evidence_status)}</strong></div><div><span>Qualification alignment</span><strong>{job.evaluation.qualification_evidence_status === 'unknown' ? 'Not verified' : job.evaluation.qualification_alignment}</strong></div></div>{explanation && <>{!explanation.fallback && <small className="ai-analysis-label">AI-generated career analysis</small>}<p className="fit-summary">{explanation.summary.text}</p>{explanation.fallback && <small className="fallback-label">Fallback explanation · Use “Refresh explanation” to try DeepSeek again.</small>}<ClaimEvidence claim={explanation.summary} />{explanation.strengths.length > 0 && <><h4>Why it fits</h4><ul className="evidence-list">{explanation.strengths.map((item, index) => <li key={index}><span>{item.text}</span><ClaimEvidence claim={item} /></li>)}</ul></>}{explanation.gaps.length > 0 && <><h4>Gaps to consider</h4><ul className="evidence-list gap-list">{explanation.gaps.map((item, index) => <li key={index}><span>{item.text}</span><ClaimEvidence claim={item} /></li>)}</ul></>}<p className="recommendation-line"><Sparkles size={14} aria-hidden="true" /><span>{explanation.recommendation.text}</span></p><ClaimEvidence claim={explanation.recommendation} /></>}</section>}
        {job.evaluation?.decision === 'not_relevant' && <section className="drawer-section"><h3>Fit assessment</h3><p className="muted-copy">Jev marked this job as not relevant to the current preferences.</p></section>}
        <section className="drawer-section"><div className="section-titleline"><h3>Job description</h3><span className="verified-tag"><ShieldCheck size={13} /> Verified page</span></div><div className="description-text">{job.description || 'A full job description was not available.'}</div></section>
        <section className="drawer-section date-evidence"><h3>Posting date evidence</h3>{job.posted_at ? <><p>{job.posted_at_raw || formatDate(job.posted_at)}</p><small>From {job.posted_at_source?.replace('_', ' ') || 'source page'} · {job.posted_at_confidence} confidence</small></> : <p>Posting date unavailable. First discovered {formatDate(job.first_seen_at.slice(0, 10))}; discovery time is not treated as publication time.</p>}{job.publication_history?.length ? <div className="history-list">{job.publication_history.map((entry, index) => <div key={index}><span>{entry.event_type === 'repost' ? 'Reposted evidence' : entry.event_type === 'conflict' ? 'Conflicting date ignored' : 'First date evidence'}</span><small>{entry.posted_at_raw || 'Date unavailable'} · {timeAgo(entry.observed_at)}</small></div>)}</div> : null}</section>
        <div className="drawer-footer"><a className="button-primary apply-button" href={job.apply_url || job.job_url} target="_blank" rel="noreferrer">Open job posting <ExternalLink size={14} /></a><a className="source-link" href={job.job_url} target="_blank" rel="noreferrer">Source page <ArrowUpRight size={13} /></a></div>
      </>}
    </aside>
  </div>
}

function ClaimEvidence({ claim }: { claim: import('./types').GroundedClaim }) {
  return <details className="claim-evidence"><summary>Evidence · {claim.evidence.map((item) => item.source === 'jd' ? 'JD' : item.source === 'cv' ? 'CV' : item.source === 'profile' ? 'Profile' : item.source === 'preferences' ? 'Preferences' : item.source === 'job' ? 'Verified job data' : 'Jev').filter((value, index, all) => all.indexOf(value) === index).join(', ')}</summary>{claim.evidence.map((item) => <blockquote key={item.id}>{item.quote}</blockquote>)}</details>
}

function qualificationLabel(value?: string) {
  return value === 'confirmed' ? 'Supported by profile' : value === 'explicit_gaps' ? 'Explicit gaps' : value === 'mixed' ? 'Mixed evidence' : 'Unknown without evidence'
}

function WatchlistScreen({ sources, onRefresh, onToast, onCheck }: { sources: Source[]; onRefresh: () => Promise<void>; onToast: (message: string) => void; onCheck: (source: Source) => Promise<void> }) {
  const [showForm, setShowForm] = useState(false)
  const [editing, setEditing] = useState<Source | null>(null)
  const [sourceBusy, setSourceBusy] = useState<string | null>(null)
  const [history, setHistory] = useState<{ id: string; status: string; started_at: string; trigger_type: string; summary: SyncSummary }[]>([])
  const [showHistory, setShowHistory] = useState(false)
  useEffect(() => { api.history().then((data) => setHistory(data as typeof history)).catch(() => undefined) }, [])

  const toggle = async (source: Source) => {
    setSourceBusy(source.id)
    try { await api.updateSource(source.id, { enabled: !source.enabled }); await onRefresh() }
    catch (error) { onToast(error instanceof Error ? error.message : 'Could not update source') }
    finally { setSourceBusy(null) }
  }
  const remove = async (source: Source) => {
    if (!window.confirm(`Remove ${source.name} from your watchlist?`)) return
    try { await api.deleteSource(source.id); await onRefresh(); onToast('Source removed from your watchlist.') }
    catch (error) { onToast(error instanceof Error ? error.message : 'Could not remove source') }
  }
  const checkOne = async (source: Source) => {
    setSourceBusy(source.id)
    try { await onCheck(source) }
    catch (error) { onToast(error instanceof Error ? error.message : 'Could not start source check') }
    finally { setSourceBusy(null) }
  }
  return <>
    <PageHeading title="Watchlist" subtitle="The companies and public job boards your radar checks." actions={<button className="button-primary" onClick={() => { setEditing(null); setShowForm(true) }}><Plus size={15} /> Add source</button>} />
    <div className="watchlist-intro"><Globe2 size={16} /><span>TinySearch finds public posting links; TinyFetch verifies each individual job page before it reaches your radar.</span></div>
    <div className="source-list">
      {sources.map((source) => <div className="source-row" key={source.id}>
        <div className="source-icon">{source.source_type === 'company' ? <Building2 size={18} /> : <Globe2 size={18} />}</div>
        <div className="source-info"><div className="source-name-line"><strong>{source.name}</strong><span className={`source-health ${source.health}`}><i />{source.health === 'unchecked' ? 'Not checked' : source.health === 'success' ? 'Healthy' : source.health === 'partial' ? 'Partial' : source.health === 'blocked' ? 'Blocked' : 'Issue'}</span></div><a href={source.url} target="_blank" rel="noreferrer">{new URL(source.url).host}{new URL(source.url).pathname !== '/' ? new URL(source.url).pathname : ''} <ArrowUpRight size={12} /></a><small>{source.source_type === 'company' ? 'Company career site' : 'Job board'} <span>·</span> Last successful check {timeAgo(source.last_successful_check)} · Last attempt {timeAgo(source.last_check)} · Checked scope {source.last_checked_scope || source.country_scope || 'not restricted'}</small>{source.interaction_required && <small className="source-error">Public interaction required · {source.retry_eligible ? 'recheck eligible' : 'recheck manually'}</small>}{source.failure_category && <small className="source-error">{source.failure_category}{source.access_restricted ? ' · access restricted' : ''}</small>}{source.last_error && <div className="source-error">{source.last_error}</div>}</div>
        <div className="source-row-actions"><label className="toggle-switch" title={source.enabled ? 'Disable source' : 'Enable source'}><input type="checkbox" checked={source.enabled} disabled={sourceBusy === source.id} onChange={() => toggle(source)} /><span /></label><button className="icon-button" onClick={() => checkOne(source)} disabled={!source.enabled || sourceBusy === source.id} title={source.access_restricted ? 'User-initiated recheck' : 'Refresh this source'} aria-label={source.access_restricted ? 'Recheck source' : 'Refresh source'}>{sourceBusy === source.id ? <LoaderCircle size={16} className="spin" /> : <RefreshCw size={15} />}</button><button className="icon-button" onClick={() => { setEditing(source); setShowForm(true) }} title="Edit source"><MoreHorizontal size={17} /></button></div>
      </div>)}
      {!sources.length && <div className="empty-small"><div className="empty-icon"><Globe2 size={20} /></div><h3>No sources yet</h3><p>Add a company career page or a public job board.</p><button className="button-secondary" onClick={() => setShowForm(true)}><Plus size={14} /> Add your first source</button></div>}
    </div>
    <section className="history-panel"><button className="history-trigger" onClick={() => setShowHistory(!showHistory)}><span><Activity size={15} /> Sync history</span><ChevronDown size={15} className={showHistory ? 'rotate' : ''} /></button>{showHistory && <div className="history-content">{history.length ? history.map((run) => <div className="history-run" key={run.id}><span className={`history-status ${run.status}`} /><div><strong>{run.trigger_type === 'scheduled' ? 'Daily refresh' : 'Manual refresh'}</strong><small>{new Date(run.started_at).toLocaleString()} · {run.summary?.new_discoveries ?? 0} new · {run.summary?.sources_checked ?? 0} sources</small></div><span className="history-result">{run.status}</span></div>) : <p className="muted-copy">Your completed refreshes will appear here.</p>}</div>}</section>
    {showForm && <SourceModal source={editing} onClose={() => setShowForm(false)} onSaved={async () => { setShowForm(false); await onRefresh(); onToast(editing ? 'Source updated.' : 'Source added to your watchlist.') }} onDelete={editing ? async () => { await remove(editing); setShowForm(false) } : undefined} />}
  </>
}

function SourceModal({ source, onClose, onSaved, onDelete }: { source: Source | null; onClose: () => void; onSaved: () => Promise<void>; onDelete?: () => Promise<void> }) {
  const [name, setName] = useState(source?.name ?? '')
  const [url, setUrl] = useState(source?.url ?? '')
  const [type, setType] = useState<Source['source_type']>(source?.source_type ?? 'job_board')
  const [countryScope, setCountryScope] = useState(source?.country_scope ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const save = async (event: React.FormEvent) => {
    event.preventDefault(); setBusy(true); setError('')
    try {
      if (source) await api.updateSource(source.id, { name, url, source_type: type, country_scope: countryScope || null })
      else await api.addSource({ name, url, source_type: type, enabled: true, country_scope: countryScope || null })
      await onSaved()
    } catch (err) { setError(err instanceof Error ? err.message : 'Could not save this source') }
    finally { setBusy(false) }
  }
  return <div className="modal-backdrop" onClick={onClose}><form className="source-modal" onSubmit={save} onClick={(event) => event.stopPropagation()}>
    <div className="modal-heading"><div><span className="eyebrow">WATCHLIST</span><h2>{source ? 'Edit source' : 'Add a source'}</h2></div><button type="button" className="icon-button" onClick={onClose}><X size={17} /></button></div>
    <label className="field-label">Source name<input value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. Company careers" required maxLength={120} autoFocus /></label>
    <label className="field-label">Public listing URL<input type="url" value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://example.com/jobs?keyword=AI&location=HCMC" required /><small className="form-hint">Filtered public listings are supported. The full URL, including its filters, is checked by TinyFetch.</small></label>
    <label className="field-label">Country scope <span className="optional-label">Optional</span><input value={countryScope} onChange={(event) => setCountryScope(event.target.value.toUpperCase().slice(0, 2))} placeholder="Auto from location preferences" maxLength={2} /><small className="form-hint">ISO-2 code, for example VN or SG. Leave blank to infer one clear country from your preferred locations.</small></label>
    <div className="field-label">Source type<div className="source-type-choice"><button type="button" className={type === 'company' ? 'selected' : ''} onClick={() => setType('company')}><Building2 size={15} />Company</button><button type="button" className={type === 'job_board' ? 'selected' : ''} onClick={() => setType('job_board')}><Globe2 size={15} />Job board</button></div></div>
    <p className="form-hint">Use a public careers or listings page. TinyJobRadar won’t bypass sign-in, CAPTCHA, or access blocks.</p>
    {error && <div className="form-error">{error}</div>}
    <div className="modal-footer">{onDelete && <button type="button" className="button-danger" onClick={() => void onDelete()}><Trash2 size={14} /> Remove</button>}<div /><button type="button" className="button-secondary" onClick={onClose}>Cancel</button><button className="button-primary" disabled={busy}>{busy ? <LoaderCircle size={15} className="spin" /> : <Check size={15} />}{source ? 'Save changes' : 'Add source'}</button></div>
  </form></div>
}

function SavedScreen({ jobs, view, onView, onOpen, onToggleSave, onMarkApplied }: { jobs: Job[]; view: string; onView: (value: string) => void; onOpen: (job: Job) => void; onToggleSave: (job: Job) => void; onMarkApplied: (job: Job) => void }) {
  return <>
    <PageHeading title="Saved" subtitle="Keep a short list of opportunities you want to revisit." />
    <div className="list-toolbar saved-toolbar"><div className="segmented-tabs"><button className={view === 'saved' ? 'selected' : ''} onClick={() => onView('saved')}>Saved</button><button className={view === 'applied' ? 'selected' : ''} onClick={() => onView('applied')}>Applied</button></div><span className="saved-hint">A lightweight place to keep track of your next steps.</span></div>
    {jobs.length ? <div className="job-list">{jobs.map((job) => <div className="saved-row-wrap" key={job.id}><JobRow job={job} onOpen={() => onOpen(job)} onToggleSave={() => onToggleSave(job)} /><button className={`applied-action ${job.applied ? 'done' : ''}`} onClick={() => onMarkApplied(job)}>{job.applied ? <Check size={14} /> : <CheckCheck size={14} />}{job.applied ? 'Applied' : 'Mark applied'}</button></div>)}</div> : <div className="empty-state compact-empty"><div className="empty-icon"><Bookmark size={21} /></div><h2>{view === 'saved' ? 'No saved jobs' : 'No applications marked yet'}</h2><p>{view === 'saved' ? 'Save a job from your radar to find it here later.' : 'Mark a saved opportunity as applied when you submit your application.'}</p></div>}
  </>
}

function SettingsScreen({ preferences, onPreferences, onSave, onToast }: { preferences: Preferences; onPreferences: (prefs: Preferences) => void; onSave: (prefs: Preferences) => Promise<void>; onToast: (message: string) => void }) {
  const [draft, setDraft] = useState(preferences)
  const [roles, setRoles] = useState(preferences.roles.join(', '))
  const [locations, setLocations] = useState(preferences.location.join(', '))
  const [seniority, setSeniority] = useState(preferences.seniority.join(', '))
  const [employment, setEmployment] = useState(preferences.employment_type.join(', '))
  const [cv, setCv] = useState('')
  const [cvExists, setCvExists] = useState(false)
  const [consented, setConsented] = useState(false)
  const [saving, setSaving] = useState(false)
  const [cvBusy, setCvBusy] = useState(false)
  const [cvNotice, setCvNotice] = useState('')
  const [schedule, setSchedule] = useState<{ enabled: boolean; time: string; timezone: string; next_at: string; host_must_be_running: boolean; last_status?: string | null; last_refresh_at?: string | null } | null>(null)
  useEffect(() => {
    setDraft(preferences); setRoles(preferences.roles.join(', ')); setLocations(preferences.location.join(', ')); setSeniority(preferences.seniority.join(', ')); setEmployment(preferences.employment_type.join(', '))
  }, [preferences])
  useEffect(() => { api.cv().then((value) => { setCv(value.text); setCvExists(value.exists); setConsented(value.consented) }).catch(() => undefined) }, [])
  useEffect(() => { api.schedule().then(setSchedule).catch(() => undefined) }, [preferences])

  const update = (key: keyof Preferences, value: string | boolean) => setDraft((current) => ({ ...current, [key]: value }))
  const saveAll = async () => {
    setSaving(true)
    const next = { ...draft, roles: toLines(roles), location: toLines(locations), seniority: toLines(seniority), employment_type: toLines(employment) }
    try { await onSave(next); onPreferences(next); api.schedule().then(setSchedule).catch(() => undefined) }
    catch (error) { onToast(error instanceof Error ? error.message : 'Could not save preferences') }
    finally { setSaving(false) }
  }
  const upload = async (file?: File) => {
    if (!file) return
    setCvBusy(true); setCvNotice('')
    try { const result = await api.uploadCv(file); setCv(result.text); setCvExists(true); setConsented(false); setCvNotice('Text extracted locally. Review it below before enabling external evaluation.') }
    catch (error) { setCvNotice(error instanceof Error ? error.message : 'Could not read that PDF') }
    finally { setCvBusy(false) }
  }
  const saveCv = async () => {
    setCvBusy(true); setCvNotice('')
    try { const result = await api.saveCv(cv, consented) as { personal_data_removed?: boolean }; setCvExists(true); setCvNotice(result.personal_data_removed ? 'Saved. Email addresses and phone numbers are removed before external evaluation.' : 'CV text saved.') }
    catch (error) { setCvNotice(error instanceof Error ? error.message : 'Could not save CV text') }
    finally { setCvBusy(false) }
  }
  const removeCv = async () => {
    try { await api.deleteCv(); setCv(''); setCvExists(false); setConsented(false); setCvNotice('CV deleted from local storage.') }
    catch (error) { onToast(error instanceof Error ? error.message : 'Could not delete CV') }
  }
  return <>
    <PageHeading title="Settings" subtitle="Shape what you’re looking for and decide what gets shared." actions={<button className="button-primary" onClick={saveAll} disabled={saving}>{saving ? <LoaderCircle size={15} className="spin" /> : <Check size={15} />}{saving ? 'Saving' : 'Save preferences'}</button>} />
    <div className="settings-layout">
      <div className="settings-main">
        <section className="settings-section"><div className="settings-section-heading"><div className="settings-section-icon"><BriefcaseBusiness size={17} /></div><div><h2>Job preferences</h2><p>Match responsibilities and seniority, not just exact title text.</p></div></div>
          <label className="field-label">Desired job titles<input value={roles} onChange={(event) => setRoles(event.target.value)} placeholder="AI Engineer, Backend Engineer, Software Engineer" /></label>
          <label className="field-label">Work you want to do<textarea rows={3} value={draft.desired_work} onChange={(event) => update('desired_work', event.target.value)} placeholder="Build AI agents, LLM applications, RAG systems and backend APIs" /></label>
          <div className="form-grid"><label className="field-label">Preferred locations<input value={locations} onChange={(event) => setLocations(event.target.value)} placeholder="Ho Chi Minh City, Remote" /></label><label className="field-label">Seniority<input value={seniority} onChange={(event) => setSeniority(event.target.value)} placeholder="Intern, Fresher, Junior" /></label></div>
          <label className="field-label">Employment type<input value={employment} onChange={(event) => setEmployment(event.target.value)} placeholder="Internship, Full-time" /></label>
          <p className="form-hint">Comma separated. Nearby titles can still match when the verified responsibilities align.</p>
        </section>



        <section className="settings-section"><div className="settings-section-heading"><div className="settings-section-icon"><FileText size={17} /></div><div><h2>CV evidence <span className="optional-label">Optional</span></h2><p>Your PDF stays on this computer. Extracted text is reviewed before any AI use.</p></div></div>
          <label className="upload-control"><input type="file" accept="application/pdf,.pdf" onChange={(event) => upload(event.target.files?.[0])} /><span className="upload-button">{cvBusy ? <LoaderCircle size={15} className="spin" /> : <Upload size={15} />}{cvBusy ? 'Working…' : cvExists ? 'Replace PDF CV' : 'Upload PDF CV'}</span><span className="upload-caption">Text-based PDF, up to 10 MB</span></label>
          {cvExists && <><label className="field-label cv-review-label">Review and edit extracted text<textarea className="cv-textarea" rows={10} value={cv} onChange={(event) => { setCv(event.target.value); setConsented(false) }} /></label><label className="consent-check"><input type="checkbox" checked={consented} onChange={(event) => setConsented(event.target.checked)} /><span><strong>Allow sanitized CV evidence for job-fit evaluation</strong><small>Only the text shown above is sent to Jev and DeepSeek. Email and phone patterns are removed automatically. You can remove names or other personal details above.</small></span></label><div className="cv-actions"><button className="button-secondary" onClick={saveCv} disabled={cvBusy}><Check size={14} />Save reviewed text</button><button className="text-danger" onClick={removeCv}><Trash2 size={14} />Delete CV</button></div></>}
          {cvNotice && <div className="cv-notice">{cvNotice}</div>}
          {!cvExists && <p className="private-note"><ShieldCheck size={14} /> Your original PDF and extracted text stay in the ignored local runtime folder.</p>}
        </section>
      </div>
      <aside className="settings-side">
        <section className="settings-section schedule-section"><div className="settings-section-heading"><div className="settings-section-icon"><Clock3 size={17} /></div><div><h2>Daily refresh</h2><p>Keep your watchlist current automatically.</p></div></div><label className="schedule-toggle"><span><strong>Refresh daily</strong><small>Uses the same pipeline as a manual refresh.</small></span><span className="toggle-switch"><input type="checkbox" checked={draft.daily_refresh_enabled} onChange={(event) => update('daily_refresh_enabled', event.target.checked)} /><span /></span></label><label className="field-label">Refresh time<input type="time" value={draft.daily_refresh_time} onChange={(event) => update('daily_refresh_time', event.target.value)} disabled={!draft.daily_refresh_enabled} /></label><div className="timezone-note"><span>Timezone</span><strong>{draft.timezone || 'Asia/Ho_Chi_Minh'}</strong></div>{schedule?.enabled && <><p className="form-hint">{new Date(schedule.next_at).getTime() <= Date.now() + 60000 ? 'Scheduled check is due when the app is available.' : `Next scheduled check ${new Date(schedule.next_at).toLocaleString()}`}</p>{schedule.last_status && <p className="form-hint">Last scheduled refresh {schedule.last_status.replaceAll('_', ' ')} · {timeAgo(schedule.last_refresh_at)}</p>}</>}<p className="schedule-warning"><Activity size={14} /> Automatic refresh runs only while this app and computer are on. Missed times are picked up after restart.</p></section>
        <section className="settings-section about-section"><div className="settings-section-heading"><div className="settings-section-icon"><Sparkles size={16} /></div><div><h2>How matching works</h2><p>Each provider has a focused role.</p></div></div><ul><li><strong>TinyFish</strong> discovers and verifies public postings.</li><li><strong>Jev</strong> returns the primary structured fit decision.</li><li><strong>DeepSeek Flash</strong> can explain a saved job when requested.</li></ul><small>Unchanged inputs reuse cached assessments.</small></section>
      </aside>
    </div>
  </>
}

export default App
