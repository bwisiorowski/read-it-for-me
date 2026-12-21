import { useState, type FormEvent } from 'react'
import { uploadBook, waitForJob, type Job } from './api.ts'

function describe(job: Job): string {
  switch (job.status) {
    case 'queued':
      return `${job.book} is waiting for another job to finish...`
    case 'running':
      return `Reading and indexing ${job.book}...`
    case 'done':
      return `${job.book} is ready: ${job.result?.pages} pages, ${job.result?.chunks} chunks`
    case 'failed':
      return `${job.book} failed: ${job.error}`
  }
}

function Upload({ onDone }: { onDone: () => void }) {
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const show = (job: Job) => setMessage(describe(job))
    setBusy(true)
    try {
      const job = await uploadBook(new FormData(form))
      show(job)
      if ((await waitForJob(job, show)).status === 'done') {
        form.reset()
        onDone()
      }
    } catch (e) {
      setMessage((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={upload}>
      <h2>Add a book</h2>
      <label>
        PDF <input type="file" name="file" accept=".pdf,application/pdf" required />
      </label>
      <label>
        <input type="checkbox" name="replace" value="true" /> Replace a book with the same name
      </label>
      <button disabled={busy}>Upload</button>
      <p role="status">{message}</p>
    </form>
  )
}

export default Upload
