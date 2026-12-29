import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadNextBranchPage } from './branchPagination.js'

test('ignores repeated branch-page requests while one is in flight', async () => {
  let resolveRequest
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
