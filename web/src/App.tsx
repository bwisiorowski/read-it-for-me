import { Fragment, useEffect, useState } from 'react'
import { getBooks, getJobs, pdfUrl, unfinished, type Book, type Job } from './api.ts'
import Ask from './Ask.tsx'
import Summarize from './Summarize.tsx'
import Upload from './Upload.tsx'

function App() {
  const [books, setBooks] = useState<Book[]>()
  const [jobs, setJobs] = useState<Job[]>([])
  const [selected, setSelected] = useState('')
  const [view, setView] = useState({ pageIndex: 0, loads: 0 })
  const [error, setError] = useState('')

  function load() {
    Promise.all([getBooks(), getJobs()]).then(
      ([books, jobs]) => {
        setBooks(books)
        setJobs(jobs)
        setError('')
      },
      (e: Error) => setError(e.message),
    )
  }

  // a job outlives the page that started it, so any unfinished one is followed, then its result is loaded
  const working = jobs.some(unfinished)
  useEffect(() => {
    load()
    if (!working) return
    const timer = setInterval(load, 1000)
    return () => clearInterval(timer)
  }, [working])

  // Chrome's PDF viewer ignores a new #page once it's open, so each jump loads it again under a new key
  function showPage(pageIndex: number) {
    setView({ pageIndex, loads: view.loads + 1 })
  }

  function select(book: Book) {
    setSelected(book.name)
    showPage(0)
  }

  const open = books?.find(({ name }) => name === selected)
  const follow = (job: Job) => setJobs((jobs) => [...jobs, job])
  // replacing the open book gives it a new PDF to show
  const newPdf = jobs.findLast(({ kind, book, status }) => kind === 'ingest' && book === selected && status === 'done')

  return (
    <>
      <main>
        <h1>read-it-for-me</h1>
        {error && <p role="alert">{error}</p>}
        {books?.length === 0 && <p>No books yet. Upload a PDF to start.</p>}
        {!!books?.length && (
          <table>
            <thead>
              <tr>
                <th>Book</th>
                <th>Chunks</th>
                <th>Summary</th>
              </tr>
            </thead>
            <tbody>
              {books.map((book) => (
                <tr key={book.name}>
                  <td>
                    <button onClick={() => select(book)}>{book.title}</button>
                  </td>
                  <td>{book.chunks}</td>
                  <td>{book.summarized ? 'yes' : 'not yet'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {open && (
          <Fragment key={open.name}>
            <Ask book={open} onCite={showPage} />
            <Summarize
              book={open}
              job={jobs.findLast(({ kind, book }) => kind === 'summarize' && book === open.name)}
              onStart={follow}
            />
          </Fragment>
        )}
        <Upload job={jobs.findLast(({ kind }) => kind === 'ingest')} onStart={follow} />
      </main>
      {open && (
        <iframe
          key={`${view.loads} ${newPdf?.id}`}
          title={`${open.title} PDF`}
          src={pdfUrl(open.name, view.pageIndex)}
        />
      )}
    </>
  )
}

export default App
