import type { components } from './schema.ts'

export type Answer = components['schemas']['Answer']
export type Book = components['schemas']['Book']
export type Citation = components['schemas']['Citation']
export type Job = components['schemas']['Job']
export type Summaries = components['schemas']['Summaries']
export type Summary = components['schemas']['Summary']
type ValidationError = components['schemas']['ValidationError']

export function errorMessage(status: number, body: unknown): string {
  const detail = (body as { detail?: string | ValidationError[] } | null)?.detail
  if (typeof detail === 'string') return detail
  // a request that didn't validate lists its problems
  if (Array.isArray(detail)) return detail.map((p) => `${p.loc.at(-1)}: ${p.msg}`).join('; ')
  if (status === 502) return 'no answer from the API: is python -m api running?' // the Vite proxy's answer then
  return `the API answered ${status}: see its terminal for the error` // a 500 is plain text, not JSON
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init)
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(errorMessage(response.status, body))
  return body as T
}

const post = <T>(path: string, body: object) =>
  request<T>(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })

// the CLI names a book after its file, so a name can hold a # or a %
const bookPath = (book: string) => `/api/books/${encodeURIComponent(book)}`

export const getBooks = () => request<Book[]>('/api/books')
export const getJobs = () => request<Job[]>('/api/jobs')
export const getSummaries = (book: string) => request<Summaries>(`${bookPath(book)}/summaries`)
export const uploadBook = (form: FormData) => request<Job>('/api/books', { method: 'POST', body: form })
export const askBook = (book: string, question: string) => post<Answer>(`${bookPath(book)}/ask`, { question })
export const summarizeBook = (book: string) => post<Job>(`${bookPath(book)}/summaries`, {})
// navpanes=0 hides the viewer's thumbnails, which take up more than half of it
export const pdfUrl = (book: string, pageIndex: number) => `${bookPath(book)}/pdf#page=${pageIndex + 1}&navpanes=0`

// worded as the CLI prints it
export function citationLabel({ n, pages, chapter }: Citation): string {
  const label = `[${n}] ${pages.length === 1 ? 'page' : 'pages'} ${pages.join(', ')}`
  return chapter ? `${label}, ${chapter}` : label
}

export function chapterTitle({ chapter, first_page, last_page }: Summary): string {
  const pages = first_page === last_page ? `page ${first_page}` : `pages ${first_page}-${last_page}`
  return chapter ? `${chapter}, ${pages}` : pages
}

export const unfinished = (job: Job) => job.status === 'queued' || job.status === 'running'

export function describeJob({ book, kind, status, result, error }: Job): string {
  switch (status) {
    case 'queued':
      return `${book} is waiting for another job to finish...`
    case 'running':
      return kind === 'ingest'
        ? `Reading and indexing ${book}...`
        : `Summarizing ${book}, which can take minutes...`
    case 'done':
      return kind === 'ingest'
        ? `${book} is ready: ${result?.pages} pages, ${result?.chunks} chunks`
        : `${book} is summarized`
    case 'failed':
      return `${book} failed: ${error}`
  }
}
