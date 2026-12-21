import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  chapterTitle,
  citationLabel,
  describeJob,
  errorMessage,
  pdfUrl,
  request,
  unfinished,
  type Citation,
  type Job,
} from './api.ts'

const job = (status: Job['status']): Job => ({ id: 'abc', book: 'white_nights', kind: 'ingest', status })

test('an error shows the detail the API sent', () => {
  const detail = 'white_nights already has an unfinished summarize job: abc'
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

test('a job says what it is doing to its book', () => {
  assert.equal(describeJob(job('queued')), 'white_nights is waiting for another job to finish...')
  assert.equal(describeJob(job('running')), 'Reading and indexing white_nights...')
  assert.equal(
    describeJob({ ...job('running'), kind: 'summarize' }),
    'Summarizing white_nights, which can take minutes...',
  )
})

test('a finished job says how it went', () => {
  const result = { pages: 57, chunks: 66 }
  assert.equal(describeJob({ ...job('done'), result }), 'white_nights is ready: 57 pages, 66 chunks')
  assert.equal(describeJob({ ...job('done'), kind: 'summarize' }), 'white_nights is summarized')
  assert.equal(describeJob({ ...job('failed'), error: 'no text' }), 'white_nights failed: no text')
})

test('a job is unfinished while it waits or runs', () => {
  const statuses = ['queued', 'running', 'done', 'failed'] as const
  assert.deepEqual(statuses.filter((status) => unfinished(job(status))), ['queued', 'running'])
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

test('a chapter is titled with its pages', () => {
  const chapter = { chapter: 'Second Night', first_page: '14', last_page: '26', text: '' }
  assert.equal(chapterTitle(chapter), 'Second Night, pages 14-26')
  assert.equal(chapterTitle({ ...chapter, last_page: '14' }), 'Second Night, page 14')
  assert.equal(chapterTitle({ ...chapter, chapter: null }), 'pages 14-26') // before the first chapter, or no chapters
})
