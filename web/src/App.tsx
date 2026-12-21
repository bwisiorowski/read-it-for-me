import { Fragment, useEffect, useState } from 'react'
import { getBooks, getJobs, pdfUrl, unfinished, type Book, type Job } from './api.ts'
import Ask from './Ask.tsx'
import Summarize from './Summarize.tsx'
import Upload from './Upload.tsx'
import logo from './logo.png'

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
      <aside>
        <h1>
          <img src={logo} alt="Read It For Me" />
        </h1>
        <nav aria-label="Books">
          {books?.map((book) => (
            <button key={book.name} aria-current={book === open} onClick={() => select(book)}>
              {book.title}
            </button>
          ))}
        </nav>
        <Upload books={books ?? []} job={jobs.findLast(({ kind }) => kind === 'ingest')} onStart={follow} />
      </aside>
      <main>
        {error && <p role="alert">{error}</p>}
        {books && !open && (
          <p className="hint">
            <svg viewBox="0 0 160 64" aria-hidden="true">
              <path d="M152 32H12M36 8 12 32l24 24" />
            </svg>
            {books.length ? 'Pick a book to ask about it' : 'No books yet. Add a PDF to start'}
          </p>
        )}
        {open && (
          <Fragment key={open.name}>
            <h2 className="title">{open.title}</h2>
            <Ask book={open} onCite={showPage} />
            <Summarize
              book={open}
              job={jobs.findLast(({ kind, book }) => kind === 'summarize' && book === open.name)}
              onStart={follow}
            />
          </Fragment>
        )}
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
