import { useState, type FormEvent } from 'react'
import { askBook, citedPages, type Answer, type Book } from './api.ts'

function Ask({ book, onCite }: { book: Book; onCite: (pageIndex: number) => void }) {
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
        <input name="question" aria-label="Question" placeholder={`Ask ${book.title} a question`} required autoFocus />
        <button disabled={busy}>Ask</button>
      </form>
      <p role="status" className="answer">
        {answer ? answer.answer : message}
      </p>
      {answer && (
        <ul className="citations">
          {answer.citations.map((citation) => (
            <li key={citation.n}>
              <button onClick={() => onCite(citation.page_index)}>
                <mark>{citedPages(citation)}</mark> [{citation.n}] {citation.chapter}
              </button>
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
