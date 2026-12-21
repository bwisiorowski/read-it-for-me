import type { components } from './schema.ts'

export type Book = components['schemas']['Book']
export type Job = components['schemas']['Job']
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

export const getBooks = () => request<Book[]>('/api/books')
export const getJob = (id: string) => request<Job>(`/api/jobs/${id}`)
export const uploadBook = (form: FormData) => request<Job>('/api/books', { method: 'POST', body: form })

export async function waitForJob(job: Job, onChange: (job: Job) => void, interval = 1000): Promise<Job> {
  while (job.status === 'queued' || job.status === 'running') {
    await new Promise((resolve) => setTimeout(resolve, interval))
    job = await getJob(job.id)
    onChange(job)
  }
  return job
}
