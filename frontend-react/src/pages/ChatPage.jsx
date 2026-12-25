import React, { useEffect, useState } from 'react'
import { AlertCircle, Loader2, Trash2 } from 'lucide-react'
import PageHeader from '../components/common/PageHeader'
import MarkdownBlock from '../components/common/MarkdownBlock'
import SourceCitations from '../components/common/SourceCitations'
import { useCodeSage } from '../context/CodeSageContext'
import { askRepository } from '../services/api'

const SUGGESTED_QUESTIONS = [
  'Explain the execution flow of this repository.',
  'Which modules handle ingestion and retrieval?',
  'How does the API connect to the core logic?',
]

export default function ChatPage() {
  const { repoId, chatHistory, appendChatMessage, clearChatHistory } = useCodeSage()
  const [question, setQuestion] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    setError(null)
  }, [repoId])

  const submitQuestion = async (rawQuestion) => {
    const clean = String(rawQuestion || '').trim()
    if (!clean || isLoading) return

    const requestRepoId = repoId
    setQuestion('')
    setError(null)
    appendChatMessage({ role: 'user', content: clean }, requestRepoId)
    setIsLoading(true)

    try {
      const data = await askRepository(clean, requestRepoId)
      appendChatMessage(
        {
          role: 'assistant',
          content: data?.answer || 'No response generated.',
          sources: data?.sources || [],
        },
        requestRepoId
      )
    } catch (err) {
      setError(err.message || 'Failed to get answer from backend.')
      appendChatMessage(
        {
          role: 'assistant',
          content: `Error: ${err.message || 'Failed to connect to backend.'}`,
          isError: true,
        },
        requestRepoId
      )
    } finally {
      setIsLoading(false)
    }
  }

  const handleSubmit = (e) => {
    e.preventDefault()
    submitQuestion(question)
  }

  return (
    <>
      <PageHeader note="coding notebook" title="Ask your codebase" />

      <section className="paper-sheet border-t-[14px] border-t-muted-blue min-h-[260px] flex flex-col">
        {chatHistory.length === 0 ? (
          <>
            <h2 className="m-0 mb-2 font-display text-[30px] leading-tight text-ink font-normal">
              A blank page, ready for questions
            </h2>
            <p className="m-0 text-muted text-[15px]">
              Scan a repository first. Answers will cite their source files.
            </p>
            <div className="flex flex-wrap gap-3 mt-6">
              <div className="dashed-slot flex-1 basis-[200px]">your question</div>
              <div className="dashed-slot flex-1 basis-[200px]">answer + code block</div>
              <div className="dashed-slot flex-1 basis-[200px]">source citations</div>
            </div>

            {repoId ? (
              <div className="flex flex-wrap gap-2 mt-6">
                {SUGGESTED_QUESTIONS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => submitQuestion(q)}
                    className="font-mono text-[12px] px-3 py-1.5 border border-border bg-paper hover:bg-butter/50 text-ink cursor-pointer"
                  >
                    {q}
                  </button>
                ))}
              </div>
            ) : null}
          </>
        ) : (
          <div className="flex flex-col gap-4">
            <div className="flex items-center justify-between border-b border-border pb-2">
              <span className="font-mono text-[12px] text-muted">
                {chatHistory.length} messages
                {repoId ? ` · scoped to ${repoId}` : ''}
              </span>
              <button
                type="button"
                onClick={clearChatHistory}
                className="inline-flex items-center gap-1.5 font-mono text-[12px] px-2.5 py-1 border border-border bg-paper hover:bg-pink/50 text-ink cursor-pointer"
              >
                <Trash2 size={12} />
                Clear
              </button>
            </div>

            {chatHistory.map((msg, idx) => (
              <div
                key={idx}
                className={[
                  'border border-border p-4',
                  msg.role === 'user'
                    ? 'bg-paper border-t-4 border-t-butter'
                    : msg.isError
                      ? 'bg-surface border-t-4 border-t-pink'
                      : 'bg-surface border-t-4 border-t-muted-blue',
                ].join(' ')}
              >
                <div className="font-mono text-[11px] uppercase tracking-wider text-muted mb-1.5">
                  {msg.role === 'user' ? 'you' : 'codesage'}
                </div>
                {msg.role === 'user' ? (
                  <p className="m-0 text-[15px] text-ink whitespace-pre-wrap">{msg.content}</p>
                ) : (
                  <>
                    <MarkdownBlock content={msg.content} />
                    <SourceCitations sources={msg.sources} />
                  </>
                )}
              </div>
            ))}

            {isLoading ? (
              <div className="flex items-center gap-2 font-mono text-[13px] text-muted px-2 py-2">
                <Loader2 size={15} className="animate-spin" />
                Searching repository and drafting grounded answer...
              </div>
            ) : null}
          </div>
        )}
      </section>

      {error ? (
        <div
          role="alert"
          className="flex items-start gap-2.5 bg-surface border border-border border-l-4 border-l-pink px-4 py-3 text-[14px] text-ink"
        >
          <AlertCircle size={16} className="shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      ) : null}

      <form onSubmit={handleSubmit} className="flex flex-wrap gap-[10px]">
        <input
          type="text"
          aria-label="How does this function work?"
          placeholder="How does this function work?"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          disabled={isLoading}
          className="flex-1 basis-[320px] font-body text-[15px] text-ink bg-surface border border-border rounded-[2px] px-3 py-3 min-w-0 focus:outline-none focus:border-ink"
        />
        <button
          type="submit"
          disabled={isLoading || !question.trim()}
          className="min-h-[46px] px-7 border-0 bg-butter font-body text-[14px] font-bold text-ink hover:opacity-90 disabled:opacity-50 cursor-pointer"
        >
          {isLoading ? 'Asking...' : 'Ask'}
        </button>
      </form>
    </>
  )
}
