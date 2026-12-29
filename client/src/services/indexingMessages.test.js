import assert from 'node:assert/strict'
import { test } from 'node:test'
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
