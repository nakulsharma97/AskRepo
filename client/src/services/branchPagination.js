export async function loadNextBranchPage({
  repositoryId,
  page,
  inFlight,
  getBranches,
  appendBranches,
  setPage,
  setHasMore,
  setLoading,
  setError,
}) {
  if (inFlight.current) return false
  inFlight.current = true
  setLoading(true)
  setError('')
  try {
    const nextPage = page + 1
    const result = await getBranches(repositoryId, nextPage)
    appendBranches(result.items || [])
    setPage(nextPage)
    setHasMore(result.hasNext)
    return true
  } catch (requestError) {
    setError(requestError instanceof Error ? requestError.message : 'More branches could not be loaded.')
    return false
  } finally {
    inFlight.current = false
    setLoading(false)
  }
}
