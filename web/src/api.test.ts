import assert from 'node:assert/strict'
import { test } from 'node:test'
import { citationLabel, errorMessage, pdfUrl, request, waitForJob, type Citation, type Job } from './api.ts'

const job = (status: Job['status']): Job => ({ id: 'abc', book: 'white_nights', status, result: null, error: null })

test('an error shows the detail the API sent', () => {
  const detail = 'white_nights already has a job waiting or running: abc'
  assert.equal(errorMessage(409, { detail }), detail)
})

test('a request that does not validate lists its problems', () => {
  const body = { detail: [{ loc: ['body', 'file'], msg: 'Field required', type: 'missing' }] }
  assert.equal(errorMessage(422, body), 'file: Field required')
})

test('a proxy error says the API may be down', () => {
  assert.equal(errorMessage(502, null), 'no answer from the API: is python -m api running?')
})

test('an error the API did not expect points to its terminal', () => {
  assert.equal(errorMessage(500, null), 'the API answered 500: see its terminal for the error')
})

test('a failed request throws its message', async (t) => {
  const answer = Response.json({ detail: "c_novel isn't in the database" }, { status: 404 })
  t.mock.method(globalThis, 'fetch', async () => answer)
  await assert.rejects(request('/api/books/c_novel/summaries'), { message: "c_novel isn't in the database" })
})

test('a job is polled until it is done', async (t) => {
  const answers = [job('running'), job('running'), job('done')]
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json(answers.shift()))
  const seen: string[] = []
  const done = await waitForJob(job('queued'), (j) => seen.push(j.status), 0)
  assert.deepEqual([done.status, seen], ['done', ['running', 'running', 'done']])
  assert.equal(fetch.mock.calls[0].arguments[0], '/api/jobs/abc')
})

test('a finished job is not polled', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json(job('done')))
  assert.equal((await waitForJob(job('failed'), () => {}, 0)).status, 'failed')
  assert.equal(fetch.mock.callCount(), 0)
})

const citation: Citation = { n: 2, pages: ['27', '28'], page_index: 26, chapter: 'Second Night' }

test('a citation reads as it does in the CLI', () => {
  assert.equal(citationLabel(citation), '[2] pages 27, 28, Second Night')
  assert.equal(citationLabel({ ...citation, pages: ['27'], chapter: null }), '[2] page 27')
})

test('a citation opens the PDF at its first page', () => {
  assert.equal(pdfUrl('white_nights', citation.page_index), '/api/books/white_nights/pdf#page=27&navpanes=0')
})

test("a book's name is escaped in its address", () => {
  assert.equal(pdfUrl('100%_c#', 0), '/api/books/100%25_c%23/pdf#page=1&navpanes=0')
})
