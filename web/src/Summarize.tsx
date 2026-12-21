import { useEffect, useState } from 'react'
import {
  chapterPages,
  describeJob,
  getSummaries,
  summarizeBook,
  unfinished,
  type Book,
  type Job,
  type Summaries,
} from './api.ts'

function Summarize({ book, job, onStart }: { book: Book; job?: Job; onStart: (job: Job) => void }) {
  const [summaries, setSummaries] = useState<Summaries>()
  const [error, setError] = useState('')
  const showError = (e: Error) => setError(e.message)

  // also when the job changes, since a finished one has replaced them
  useEffect(() => {
    async function load() {
      setSummaries(book.summarized ? await getSummaries(book.name) : undefined) // replacing a book deletes them
      setError('')
    }
    load().catch(showError)
  }, [book.name, book.summarized, job?.status])

  function start() {
    if (book.summarized && !confirm('Write new summaries in place of these? It can take minutes.')) return
    setError('')
    summarizeBook(book.name).then(onStart, showError)
  }

  return (
    <section>
      <header>
        <h2>Summary</h2>
        <button className={book.summarized ? 'quiet' : undefined} onClick={start} disabled={job && unfinished(job)}>
          {book.summarized ? 'Summarize again' : 'Summarize'}
        </button>
      </header>
      <p role="status">{job && describeJob(job)}</p>
      {error && <p role="alert">{error}</p>}
      {summaries && (
        <>
          <p>{summaries.book.text}</p>
          {summaries.chapters.map((chapter, i) => (
            <details key={i}>
              <summary>
                <b>{chapterPages(chapter)}</b> {chapter.chapter ?? 'No chapter'}
              </summary>
              <p>{chapter.text}</p>
            </details>
          ))}
        </>
      )}
    </section>
  )
}

export default Summarize
