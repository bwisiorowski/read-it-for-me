import { useState, type FormEvent } from 'react'
import { bookName, describeJob, unfinished, uploadBook, type Book, type Job } from './api.ts'

function Upload({ books, job, onStart }: { books: Book[]; job?: Job; onStart: (job: Job) => void }) {
  const [file, setFile] = useState<File>()
  const [dragging, setDragging] = useState(false)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const reading = job && unfinished(job)
  const existing = file && books.find(({ name }) => name === bookName(file.name))

  function choose(file?: File) {
    setFile(file)
    setError('')
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    setError('')
    setSending(true)
    try {
      onStart(await uploadBook(new FormData(form)))
      form.reset()
      setFile(undefined)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSending(false)
    }
  }

  return (
    <form className={dragging ? 'dragging' : undefined} onSubmit={upload}>
      {/* the logo's book: an arrow points into it, its rays glow while a PDF is being read */}
      <svg viewBox="140 296 434 384" aria-hidden="true">
        <path d="M152 462c68-10 158 28 205 93c47-65 137-103 205-93v159c-78-21-158-6-205 47c-47-53-127-68-205-47z" />
        <path
          className="pages"
          d="M193 406c67 6 132 44 164 99c32-55 97-93 164-99v36c-69 2-127 36-164 83c-37-47-95-81-164-83z"
        />
        {reading ? (
          <g className="rays">
            <path d="M270 356l40 43" />
            <path d="M357 321v60" />
            <path d="M444 356l-40 43" />
          </g>
        ) : (
          <path className="arrow" d="M357 310v126m-46-46 46 46 46-46" />
        )}
      </svg>
      {!reading && (
        <label>
          <strong>{file ? file.name : 'Add a book'}</strong>
          {file ? 'Click to choose another' : 'Drop a PDF here, or click to choose one'}
          <input
            type="file"
            name="file"
            accept=".pdf,application/pdf"
            required
            onChange={(event) => choose(event.target.files?.[0])}
            onDragEnter={() => setDragging(true)}
            onDragLeave={() => setDragging(false)}
            onDrop={() => setDragging(false)}
          />
        </label>
      )}
      {existing && (
        <p>
          You already have {existing.title}. To keep both, rename the file first.
          <input type="hidden" name="replace" value="true" />
        </p>
      )}
      {file && <button disabled={sending}>{existing ? 'Replace it' : 'Upload'}</button>}
      {error && <p role="alert">{error}</p>}
      <p role={job?.status === 'failed' ? 'alert' : 'status'}>{!file && job && describeJob(job)}</p>
    </form>
  )
}

export default Upload
