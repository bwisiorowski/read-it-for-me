import { useEffect, useState } from 'react'
import { getBooks, type Book } from './api.ts'
import Ask from './Ask.tsx'
import Upload from './Upload.tsx'

function App() {
  const [books, setBooks] = useState<Book[]>()
  const [selected, setSelected] = useState<Book>()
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

  return (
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
                  <button onClick={() => setSelected(book)}>{book.title}</button>
                </td>
                <td>{book.chunks}</td>
                <td>{book.summarized ? 'yes' : 'not yet'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {selected && <Ask key={selected.name} book={selected} />}
      <Upload onDone={load} />
    </main>
  )
}

export default App
