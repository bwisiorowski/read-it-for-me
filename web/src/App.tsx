import { useEffect, useState } from 'react'
import { getBooks, pdfUrl, type Book } from './api.ts'
import Ask from './Ask.tsx'
import Upload from './Upload.tsx'

function App() {
  const [books, setBooks] = useState<Book[]>()
  const [selected, setSelected] = useState<Book>()
  const [view, setView] = useState({ pageIndex: 0, loads: 0 })
  const [error, setError] = useState('')

  function load() {
    getBooks().then(
      (books) => {
        setBooks(books)
        setError('')
      },
      (e: Error) => setError(e.message),
    )
  }

  useEffect(load, [])

  // Chrome's PDF viewer ignores a new #page once it's open, so each jump loads it again under a new key
  function showPage(pageIndex: number) {
    setView({ pageIndex, loads: view.loads + 1 })
  }

  function select(book: Book) {
    setSelected(book)
    showPage(0)
  }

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
        {selected && <Ask key={selected.name} book={selected} onCite={showPage} />}
        <Upload onDone={load} />
      </main>
      {selected && (
        <iframe key={view.loads} title={`${selected.title} PDF`} src={pdfUrl(selected.name, view.pageIndex)} />
      )}
    </>
  )
}

export default App
