import { useEffect, useRef, useState } from 'react'
import Icon from './Icon.jsx'
import { askRepository, getBranches, getIndexJob, getRepositoryIndexStatus, searchRepository, startIndexJob } from '../services/api.js'
import RepositoryAnswerPanel from './RepositoryAnswerPanel.js'
import { loadNextBranchPage } from '../services/branchPagination.js'
import { indexFailureMessage, indexProgressLabel, indexSuccessNote } from '../services/indexingMessages.js'

function RepositoryCard({ repository, csrf }) {
  const [showIndexer, setShowIndexer] = useState(false)
  const [branches, setBranches] = useState([])
  const branchPageRef = useRef(0)
  const branchPageLoading = useRef(false)
  const [hasMoreBranches, setHasMoreBranches] = useState(false)
  const [branch, setBranch] = useState(repository.defaultBranch || '')
  const [branchLoading, setBranchLoading] = useState(false)
  const [branchError, setBranchError] = useState('')
  const [job, setJob] = useState(null)
  const [indexStatus, setIndexStatus] = useState(null)
  const [indexStatusLoading, setIndexStatusLoading] = useState(true)
  const [indexStatusError, setIndexStatusError] = useState('')
  const [jobLoading, setJobLoading] = useState(false)
  const [error, setError] = useState('')
  const [searchOpen, setSearchOpen] = useState(false)
  const [searchQuestion, setSearchQuestion] = useState('')
  const [searchLoading, setSearchLoading] = useState(false)
  const [searchError, setSearchError] = useState('')
  const [searchResponse, setSearchResponse] = useState(null)
  const [askOpen, setAskOpen] = useState(false)
  const [askQuestion, setAskQuestion] = useState('')
  const [pollError, setPollError] = useState('')
  const [askLoading, setAskLoading] = useState(false)
  const [askError, setAskError] = useState('')
  const [answerResponse, setAnswerResponse] = useState(null)

  useEffect(() => {
    let active = true
    setIndexStatusLoading(true)
    getRepositoryIndexStatus(repository.githubRepositoryId)
      .then(result => { if (active) setIndexStatus(result) })
      .catch(requestError => { if (active) setIndexStatusError(requestError.message || 'Index status could not be loaded.') })
      .finally(() => { if (active) setIndexStatusLoading(false) })
    return () => { active = false }
  }, [repository.githubRepositoryId])

  async function openIndexer() {
    setShowIndexer(true)
    setJob(null)
    setError('')
    setPollError('')
    setBranchLoading(true)
    setBranchError('')
    try {
      const result = await getBranches(repository.githubRepositoryId, 0)
      setBranches(result.items || [])
      branchPageRef.current = 0
      setHasMoreBranches(result.hasNext)
      const defaultBranch = (result.items || []).find(item => item.defaultBranch)?.name
      setBranch(defaultBranch || result.items?.[0]?.name || '')
    } catch (requestError) {
      setBranchError(requestError instanceof Error ? requestError.message : 'Branches could not be loaded.')
    } finally {
      setBranchLoading(false)
    }
  }

  async function loadMoreBranches() {
    await loadNextBranchPage({
      repositoryId: repository.githubRepositoryId,
      page: branchPageRef.current,
      inFlight: branchPageLoading,
      getBranches,
      appendBranches: items => setBranches(current => [...current, ...items]),
      setPage: page => { branchPageRef.current = page },
      setHasMore: setHasMoreBranches,
      setLoading: setBranchLoading,
      setError: setBranchError,
    })
  }

  async function submitIndexJob(event) {
    event.preventDefault()
    if (!csrf || !branch) return
    setJobLoading(true)
    setError('')
    setPollError('')
    try {
      setJob(await startIndexJob(repository.githubRepositoryId, branch, csrf))
      setShowIndexer(false)
    } catch (requestError) {
      setError(requestError.message || 'The indexing job could not be started.')
    } finally {
      setJobLoading(false)
    }
  }

  async function submitSearch(event) {
    event.preventDefault()
    if (!csrf || !searchQuestion.trim()) return
    setSearchLoading(true)
    setSearchError('')
    setSearchResponse(null)
    try {
      setSearchResponse(await searchRepository(repository.githubRepositoryId, searchQuestion.trim(), 8, csrf))
    } catch (requestError) {
      setSearchError(requestError.message || 'Code search could not be completed.')
    } finally {
      setSearchLoading(false)
    }
  }

  async function submitQuestion(event) {
    event.preventDefault()
    if (!csrf || !askQuestion.trim()) return
    setAskLoading(true)
    setAskError('')
    setAnswerResponse(null)
    try {
      setAnswerResponse(await askRepository(repository.githubRepositoryId, askQuestion.trim(), 6, csrf))
    } catch (requestError) {
      setAskError(requestError.message || 'AskRepo could not answer this question.')
    } finally {
      setAskLoading(false)
    }
  }

  const currentJob = job || indexStatus?.latestJob || null
  const activeJob = currentJob && ['QUEUED', 'RUNNING'].includes(currentJob.status)

  useEffect(() => {
    if (!currentJob || !['QUEUED', 'RUNNING'].includes(currentJob.status)) return undefined
    let active = true
    let timer
    const jobId = currentJob.id

    async function poll() {
      let keepPolling = true
      try {
        const updated = await getIndexJob(jobId)
        if (!active) return
        setPollError('')
        if (!['QUEUED', 'RUNNING'].includes(updated.status)) {
          keepPolling = false
          try {
            const refreshed = await getRepositoryIndexStatus(repository.githubRepositoryId)
            if (!active) return
            setIndexStatus(refreshed)
          } catch (requestError) {
            if (active) setPollError(requestError.message || 'Index status could not be refreshed.')
          }
        }
        if (!active) return
        setJob(updated)
      } catch (requestError) {
        if (active) setPollError(requestError.message || 'The indexing status could not be refreshed.')
      }
      if (active && keepPolling) {
        timer = window.setTimeout(poll, 1500)
      }
    }

    timer = window.setTimeout(poll, 1500)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [currentJob?.id, currentJob?.status, repository.githubRepositoryId])

  return (
    <article className="repository-card">
      <div className="repository-card-heading">
        <span className="repository-icon"><Icon name="repo" size={17} /></span>
        <a href={repository.url} target="_blank" rel="noreferrer">
          {repository.fullName}
        </a>
        <span className="repository-visibility">{repository.visibility || 'public'}</span>
      </div>
      <p className="repository-description">{repository.description || 'No description provided.'}</p>
      <div className="repository-meta">
        {repository.primaryLanguage && <span><i className="language-dot" />{repository.primaryLanguage}</span>}
        {repository.defaultBranch && <span><Icon name="branch" size={13} />{repository.defaultBranch}</span>}
        <span>GitHub</span>
      </div>
      <div className="repository-index-action">
        {!showIndexer && !activeJob && !indexStatusLoading && <button className="button button-secondary" type="button" onClick={openIndexer}>
          <Icon name="layers" size={14} /> {currentJob?.status === 'SUCCEEDED' ? 'Re-index repository' : currentJob?.status === 'FAILED' ? 'Retry indexing' : 'Index repository'}
        </button>}
      </div>
      {indexStatusLoading && <div className="indexer-help" role="status">Checking saved index status…</div>}
      {!indexStatusLoading && indexStatusError && <div className="indexer-error" role="alert">{indexStatusError}</div>}
      {!indexStatusLoading && !indexStatusError && !currentJob && <div className="indexer-help" role="status">Not indexed yet. Index a branch before searching or asking questions.</div>}
      <div className="repository-search-action">
        <button className="button button-secondary" type="button" onClick={() => { setSearchOpen(open => !open); setSearchError('') }}>
          {searchOpen ? 'Close code search' : 'Search indexed code'}
        </button>
        <button className="button button-secondary" type="button" onClick={() => { setAskOpen(open => !open); setAskError('') }}>
          {askOpen ? 'Close Q&A' : 'Ask a question'}
        </button>
      </div>
      {askOpen && <form className="search-panel" onSubmit={submitQuestion}>
        <label htmlFor={`ask-${repository.githubRepositoryId}`}>Ask a question about indexed code</label>
        <p className="indexer-help">Answers use this repository’s latest completed index snapshot. If none exists, index the repository first. Each answer shows the branch and commit it used.</p>
        <textarea id={`ask-${repository.githubRepositoryId}`} value={askQuestion} maxLength={1000} rows={2}
          placeholder="How does GitHub OAuth login work?" onChange={event => setAskQuestion(event.target.value)} />
        <button className="button button-primary" type="submit" disabled={!askQuestion.trim() || !csrf || askLoading}>
          {askLoading ? <><span className="loading-spinner" /> Generating answer…</> : 'Answer from repository code'}
        </button>
        <RepositoryAnswerPanel loading={askLoading} error={askError} response={answerResponse} repositoryUrl={repository.url} />
      </form>}
      {searchOpen && <form className="search-panel" onSubmit={submitSearch}>
        <label htmlFor={`search-${repository.githubRepositoryId}`}>Ask a question about this repository</label>
        <textarea id={`search-${repository.githubRepositoryId}`} value={searchQuestion} maxLength={1000} rows={2}
          placeholder="Where is authentication configured?" onChange={event => setSearchQuestion(event.target.value)} />
        <button className="button button-primary" type="submit" disabled={!searchQuestion.trim() || !csrf || searchLoading}>
          {searchLoading ? <><span className="loading-spinner" /> Searching…</> : 'Find relevant code'}
        </button>
        {searchError && <div className="indexer-error" role="alert">{searchError}</div>}
        {searchResponse && searchResponse.results.length === 0 && <div className="indexer-help" role="status">No relevant code chunks were found in the latest completed index.</div>}
        {searchResponse?.results?.length > 0 && <div className="search-results" aria-live="polite">
          {searchResponse.results.map((result, index) => <article className="search-result" key={`${result.filePath}-${result.lineStart}-${index}`}>
            <div className="search-result-heading"><strong>{result.filePath}:{result.lineStart}-{result.lineEnd}</strong><span>{Math.round(result.score * 100)}% match</span></div>
            <pre>{result.snippet}</pre>
            <small>{result.branch} · {result.commitSha.slice(0, 8)}</small>
          </article>)}
        </div>}
      </form>}
      {showIndexer && !job && <form className="indexer-panel" onSubmit={submitIndexJob}>
        <label htmlFor={`branch-${repository.githubRepositoryId}`}>Branch to index</label>
        {branchLoading ? <span className="indexer-help">Loading branches…</span> : branchError ? <div className="indexer-error" role="alert">{branchError}<button className="button button-secondary" type="button" onClick={openIndexer}>Retry</button></div> : branches.length === 0 ? <span className="indexer-help">No branches were returned for this repository.</span> : <div className="indexer-controls">
          <select id={`branch-${repository.githubRepositoryId}`} value={branch} onChange={event => setBranch(event.target.value)}>
            {branches.map(item => <option key={item.name} value={item.name}>{item.name}{item.defaultBranch ? ' (default)' : ''}</option>)}
          </select>
          <button className="button button-primary" type="submit" disabled={!branch || jobLoading || !csrf}>
            {jobLoading ? 'Starting…' : 'Start indexing'}
          </button>
        </div>}
        {!branchError && hasMoreBranches && <button className="button button-secondary load-branches-button" type="button" disabled={branchLoading} onClick={loadMoreBranches}>{branchLoading ? 'Loading branches…' : 'Load more branches'}</button>}
        {error && <div className="indexer-error" role="alert">{error}</div>}
      </form>}
      {currentJob && <div className={`index-job-status status-${currentJob.status.toLowerCase()}`} role="status">
        <div className="index-job-heading"><strong>{currentJob.status === 'SUCCEEDED' ? 'Index complete' : currentJob.status === 'FAILED' ? 'Index failed' : currentJob.status === 'QUEUED' ? 'Queued for indexing' : 'Indexing repository'}</strong><span>{currentJob.status}</span></div>
        <div className="index-job-counts">{indexProgressLabel(currentJob)}</div>
        {currentJob.branch && <small>{currentJob.branch}{currentJob.commitSha ? ` · ${currentJob.commitSha}` : ''}</small>}
        {currentJob.status === 'SUCCEEDED' && indexSuccessNote(currentJob) && <div className="indexer-help" role="status">{indexSuccessNote(currentJob)}</div>}
        {pollError && <div className="indexer-error" role="alert">{pollError}</div>}
        {currentJob.status === 'FAILED' && <div className="indexer-error">{indexFailureMessage(currentJob.errorCode)}</div>}
        {currentJob.status === 'FAILED' && indexStatus?.latestSuccessfulSnapshot && <div className="indexer-help">The previous completed snapshot remains available for Q&amp;A ({indexStatus.latestSuccessfulSnapshot.branch} · {indexStatus.latestSuccessfulSnapshot.commitSha}).</div>}
        {currentJob.status === 'FAILED' && <button className="button button-secondary retry-index-button" type="button" onClick={openIndexer}>Try another indexing job</button>}
      </div>}
      {error && <div className="indexer-error" role="alert">{error}</div>}
    </article>
  )
}

export default RepositoryCard
