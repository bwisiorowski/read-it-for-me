import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  bookName,
  chapterPages,
  citedPages,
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

test('a server that is down is named', async (t) => {
  t.mock.method(globalThis, 'fetch', () => Promise.reject(new TypeError('Failed to fetch')))
  await assert.rejects(request('/api/books'), { message: 'no answer from the API: is python -m api running?' })
})

test('a job says what it is doing to its book', () => {
  assert.equal(describeJob(job('queued')), 'White Nights is in the queue...')
  assert.equal(describeJob(job('running')), 'Reading and indexing White Nights...')
  assert.equal(
    describeJob({ ...job('running'), kind: 'summarize' }),
    'Summarizing White Nights, which can take minutes...',
  )
})

test('a finished job says how it went', () => {
  const result = { pages: 57, chunks: 66 }
  assert.equal(describeJob({ ...job('done'), result }), 'White Nights is ready: 57 pages, 66 chunks')
  assert.equal(describeJob({ ...job('done'), kind: 'summarize' }), 'White Nights is summarized')
  assert.equal(describeJob({ ...job('failed'), error: 'no text' }), 'White Nights failed: no text')
})

test('a job is unfinished while it waits or runs', () => {
  const statuses = ['queued', 'running', 'done', 'failed'] as const
  assert.deepEqual(statuses.filter((status) => unfinished(job(status))), ['queued', 'running'])
})

const citation: Citation = { n: 2, pages: ['27', '28'], page_index: 26, chapter: 'Second Night' }

test('a citation names its pages', () => {
  assert.equal(citedPages(citation), 'pages 27, 28')
  assert.equal(citedPages({ ...citation, pages: ['27'] }), 'page 27')
})

test('a citation opens the PDF at its first page', () => {
  assert.equal(pdfUrl('white_nights', citation.page_index), '/api/books/white_nights/pdf#page=27&navpanes=0')
})

test('a PDF gives its book the name the API will', () => {
  assert.equal(bookName('White Nights.pdf'), 'white_nights')
  assert.equal(bookName('Pan_Tadeusz - ks. XII (1834).PDF'), 'pan_tadeusz_ks_xii_1834')
})

test("a book's name is escaped in its address", () => {
  assert.equal(pdfUrl('100%_c#', 0), '/api/books/100%25_c%23/pdf#page=1&navpanes=0')
})

test('a chapter shows its first and last page', () => {
  const chapter = { chapter: 'Second Night', first_page: '14', last_page: '26', text: '' }
  assert.equal(chapterPages(chapter), '14-26')
  assert.equal(chapterPages({ ...chapter, last_page: '14' }), '14')
})
