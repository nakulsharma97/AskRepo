export function indexFailureMessage(code) {
  switch (code) {
    case 'GITHUB_RATE_LIMITED':
      return 'GitHub rate limit reached. Wait a little, then retry indexing.'
    case 'GITHUB_AUTHORIZATION_EXPIRED':
      return 'GitHub authorization expired. Sign in again, then retry indexing.'
    case 'GITHUB_ACCESS_DENIED':
      return 'GitHub denied access to this public repository. Reconnect GitHub or verify the repository is still public.'
    case 'REPOSITORY_TREE_TOO_LARGE':
      return 'The repository tree is larger than the current indexing limit.'
    case 'REPOSITORY_FILE_LIMIT_EXCEEDED':
      return 'The repository has more eligible files than the current indexing limit.'
    case 'REPOSITORY_CONTENT_LIMIT_EXCEEDED':
      return 'Eligible source content exceeds the configured indexing limit.'
    case 'INDEXING_TIMEOUT':
      return 'Indexing took too long. Try a smaller repository or retry later.'
    case 'INDEX_QUEUE_FULL':
    case 'ACTIVE_INDEX_JOB_LIMIT':
      return 'The indexing queue is busy. Wait for active jobs to finish, then retry.'
    case 'SERVER_RESTARTED':
      return 'The server restarted before indexing finished. Start a new indexing job.'
    case 'EMBEDDING_SERVICE_UNAVAILABLE':
      return 'The local embedding service or vector store is unavailable. Start Ollama and Chroma, confirm the embedding model is installed, then retry indexing.'
    case 'INDEXING_FAILED':
      return 'The AI service rejected part of the repository content. Retry indexing. If it fails again, check the AI service logs.'
    default:
      return 'Indexing did not complete. Retry indexing. If it fails again, check the backend logs.'
  }
}

export function indexSuccessNote(job) {
  if (job?.status === 'SUCCEEDED' && job.filesIndexed === 0) {
    return 'No indexable files were found. The repository may contain only files that were skipped as binary, generated, too large, or likely to contain secrets.'
  }

  return ''
}

export function indexProgressLabel(job) {
  return `${job.filesIndexed}/${job.filesSeen} files · ${job.chunksWritten} chunks · ${job.filesSkipped} skipped · ${job.indexedBytes ?? 0} bytes indexed`
}
