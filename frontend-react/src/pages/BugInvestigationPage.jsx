import React, { useEffect, useState } from 'react'
import { AlertCircle, ChevronDown, ChevronRight, FileWarning, Loader2 } from 'lucide-react'
import PageHeader from '../components/common/PageHeader'
import MarkdownBlock from '../components/common/MarkdownBlock'
import SourceCitations from '../components/common/SourceCitations'
import { useCodeSage } from '../context/CodeSageContext'
import { investigateBug } from '../services/api'

export default function BugInvestigationPage() {
  const { repoId, bugReport, setActiveBugReport } = useCodeSage()
  const [bugDescription, setBugDescription] = useState('')
  const [errorTrace, setErrorTrace] = useState('')
  const [showTrace, setShowTrace] = useState(false)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    setError(null)
  }, [repoId])

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!bugDescription.trim() || isLoading) return

    const requestRepoId = repoId
    setError(null)
    setIsLoading(true)
    try {
      const report = await investigateBug(bugDescription, errorTrace, requestRepoId)
      setActiveBugReport(report, requestRepoId)
    } catch (err) {
      setError(err.message || 'Bug investigation failed.')
    } finally {
      setIsLoading(false)
    }
  }

  return (
    <>
      <PageHeader note="field notes" title="Investigate a bug" />

      <section className="paper-sheet border-t-[14px] border-t-pink min-h-[260px]">
        <h2 className="m-0 mb-2 font-display text-[30px] leading-tight text-ink font-normal">
          Describe what went wrong
        </h2>
        <p className="m-0 text-muted text-[15px]">
          Code evidence is kept separate from the AI’s explanation.
        </p>
        <div className="flex flex-wrap gap-3 mt-6">
          <div className="dashed-slot flex-1 basis-[200px]">relevant files and evidence</div>
          <div className="dashed-slot flex-1 basis-[200px]">diagnosis</div>
          <div className="dashed-slot flex-1 basis-[200px]">suggested fixes, if returned</div>
        </div>
      </section>

      <form onSubmit={handleSubmit} className="flex flex-col gap-3">
        <div className="flex flex-wrap gap-[10px]">
          <input
            type="text"
            aria-label="Paste the error or describe the bug"
            placeholder="Paste the error or describe the bug"
            value={bugDescription}
            onChange={(e) => setBugDescription(e.target.value)}
            disabled={isLoading}
            className="flex-1 basis-[320px] font-body text-[15px] text-ink bg-surface border border-border rounded-[2px] px-3 py-3 min-w-0 focus:outline-none focus:border-ink"
          />
          <button
            type="submit"
            disabled={isLoading || !bugDescription.trim()}
            className="min-h-[46px] px-7 border-0 bg-butter font-body text-[14px] font-bold text-ink inline-flex items-center justify-center gap-2 hover:opacity-90 disabled:opacity-50 cursor-pointer"
          >
            {isLoading ? (
              <>
                <Loader2 size={14} className="animate-spin" />
                Investigating...
              </>
            ) : (
              'Investigate'
            )}
          </button>
        </div>

        <div>
          <button
            type="button"
            onClick={() => setShowTrace((v) => !v)}
            className="inline-flex items-center gap-1 font-mono text-[12px] text-muted hover:text-ink cursor-pointer"
          >
            {showTrace ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
            Optional: attach error log / stack trace
          </button>
          {showTrace ? (
            <textarea
              rows={4}
              aria-label="Error log or stack trace"
              placeholder="Paste full traceback or error log..."
              value={errorTrace}
              onChange={(e) => setErrorTrace(e.target.value)}
              className="mt-2 w-full font-mono text-[13px] text-ink bg-surface border border-border rounded-[2px] p-3 focus:outline-none focus:border-ink"
            />
          ) : null}
        </div>
      </form>

      {error ? (
        <div
          role="alert"
          className="flex items-start gap-2.5 bg-surface border border-border border-l-4 border-l-pink px-4 py-3 text-[14px] text-ink"
        >
          <AlertCircle size={16} className="shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      ) : null}

      {bugReport ? (
        <div className="flex flex-col gap-5">
          {(bugReport.affected_files?.length > 0 || bugReport.sources?.length > 0) ? (
            <section className="paper-sheet border-t-[10px] border-t-muted-blue !p-6">
              <span className="note-tag !bg-muted-blue mb-3">relevant files and evidence</span>
              {bugReport.affected_files?.length > 0 ? (
                <div className="flex flex-wrap gap-2 mt-2 mb-3">
                  {bugReport.affected_files.map((af) => (
                    <span
                      key={af}
                      className="inline-flex items-center gap-1.5 font-mono text-[12px] px-2.5 py-1 bg-sage text-ink"
                    >
                      <FileWarning size={12} />
                      {af}
                    </span>
                  ))}
                </div>
              ) : null}
              <SourceCitations sources={bugReport.sources} title="inspected code evidence" />
            </section>
          ) : null}

          <section className="paper-sheet border-t-[10px] border-t-pink !p-6">
            <span className="note-tag !bg-pink mb-3">diagnosis &amp; suggested fixes</span>
            <div className="mt-2">
              <MarkdownBlock content={bugReport.diagnosis || 'No diagnosis returned.'} />
            </div>
            {bugReport.suggested_fix ? (
              <div className="mt-4 pt-3 border-t border-border">
                <span className="note-tag !bg-butter mb-2">suggested fix</span>
                <p className="mt-2 mb-0 text-[15px] text-ink">{bugReport.suggested_fix}</p>
              </div>
            ) : null}
          </section>
        </div>
      ) : null}
    </>
  )
}
