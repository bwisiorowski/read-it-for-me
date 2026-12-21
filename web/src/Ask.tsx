import { useState, type FormEvent } from 'react'
import { askBook, citationLabel, pdfUrl, type Answer, type Book } from './api.ts'

function Ask({ book }: { book: Book }) {
  const [answer, setAnswer] = useState<Answer>()
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  async function ask(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const question = new FormData(event.currentTarget).get('question') as string
    setBusy(true)
    setAnswer(undefined)
    setMessage('Looking for the answer...')
    try {
      setAnswer(await askBook(book.name, question))
    } catch (e) {
      setMessage((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section>
      <form onSubmit={ask}>
        <h2>Ask {book.title}</h2>
        <label>
          Question <input name="question" size={60} required autoFocus />
        </label>
        <button disabled={busy}>Ask</button>
      </form>
      <p role="status">{answer ? answer.answer : message}</p>
      {answer && (
        <ul className="citations">
          {answer.citations.map((citation) => (
            <li key={citation.n}>
              <a href={pdfUrl(book.name, citation.page_index)} target="_blank">
                {citationLabel(citation)}
              </a>
            </li>
          ))}
        </ul>
      )}
      {answer?.problems.map((problem, i) => (
        <p role="alert" key={i}>
          Warning: {problem}
        </p>
      ))}
    </section>
  )
}

export default Ask
