import assert from 'node:assert/strict'
import { test } from 'node:test'
import { indexFailureMessage, indexSuccessNote } from './indexingMessages.js'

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
