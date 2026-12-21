import { useState, type FormEvent } from 'react'
import { describeJob, unfinished, uploadBook, type Job } from './api.ts'

function Upload({ job, onStart }: { job?: Job; onStart: (job: Job) => void }) {
  const [error, setError] = useState('')
  const [sending, setSending] = useState(false)

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    setError('')
    setSending(true)
    try {
      onStart(await uploadBook(new FormData(form)))
      form.reset()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSending(false)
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
      <button disabled={sending || (job && unfinished(job))}>Upload</button>
      <p role="status">{error || (job && describeJob(job))}</p>
    </form>
  )
}

export default Upload
