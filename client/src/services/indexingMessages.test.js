import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadNextBranchPage } from './branchPagination.js'
import { indexFailureMessage, indexProgressLabel, indexSuccessNote } from './indexingMessages.js'

test('provides actionable messages for common asynchronous indexing failures', () => {
  assert.match(indexFailureMessage('SERVER_RESTARTED'), /Start a new indexing job/)
  assert.match(indexFailureMessage('INDEXING_TIMEOUT'), /smaller repository/)
  assert.match(indexFailureMessage('GITHUB_RATE_LIMITED'), /Wait a little/)
  assert.match(indexFailureMessage('EMBEDDING_SERVICE_UNAVAILABLE'), /Ollama and Chroma/)
  assert.match(indexFailureMessage('INDEXING_FAILED'), /AI service rejected/)
  assert.match(indexFailureMessage('unknown-error'), /check the backend logs/)
})

test('explains an index that finishes with zero indexable files', () => {
  assert.match(indexSuccessNote({ status: 'SUCCEEDED', filesIndexed: 0 }), /No indexable files were found/)
  assert.equal(indexSuccessNote({ status: 'SUCCEEDED', filesIndexed: 2 }), '')
  assert.equal(indexSuccessNote({ status: 'FAILED', filesIndexed: 0 }), '')
})

test('displays the completed progress values on a failed indexing job', () => {
  assert.equal(
    indexProgressLabel({ filesIndexed: 5, filesSeen: 9, chunksWritten: 0, filesSkipped: 2, indexedBytes: 1234 }),
    '5/9 files · 0 chunks · 2 skipped · 1234 bytes indexed',
  )
})

test('ignores repeated branch-page requests while one is in flight', async () => {
  let resolveRequest = result => {}
  const inFlight = { current: false }
  const requests = []
  const appended = []
  const pages = []
  const loading = []
  const errors = []
  const getBranches = (repositoryId, page) => {
    requests.push({ repositoryId, page })
    return new Promise(resolve => { resolveRequest = resolve })
  }
  const options = {
    repositoryId: 42,
    page: 0,
    inFlight,
    getBranches,
    appendBranches: items => appended.push(...items),
    setPage: page => pages.push(page),
    setHasMore: () => {},
    setLoading: value => loading.push(value),
    setError: value => errors.push(value),
  }

  const firstRequest = loadNextBranchPage(options)
  const repeatedRequest = await loadNextBranchPage(options)
  resolveRequest({ items: [{ name: 'feature' }], hasNext: false })
  const firstResult = await firstRequest

  assert.equal(repeatedRequest, false)
  assert.equal(firstResult, true)
  assert.deepEqual(requests, [{ repositoryId: 42, page: 1 }])
  assert.deepEqual(appended, [{ name: 'feature' }])
  assert.deepEqual(pages, [1])
  assert.deepEqual(loading, [true, false])
  assert.deepEqual(errors, [''])
  assert.equal(inFlight.current, false)
})
