import React, { useState } from 'react'
import { ChevronDown, ChevronRight, FileCode2 } from 'lucide-react'

export default function SourceCitations({ sources = [], title = 'source citations' }) {
  const [open, setOpen] = useState(false)

  if (!sources || sources.length === 0) return null

  return (
    <div className="mt-3 border border-border bg-paper/60">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between px-3 py-2 font-mono text-[12px] text-ink hover:bg-butter/30 transition-colors"
      >
        <span className="inline-flex items-center gap-1.5">
          {open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          {title} ({sources.length})
        </span>
      </button>

      {open ? (
        <div className="px-3 pb-3 flex flex-col gap-2">
          {sources.map((src, idx) => (
            <div
              key={`${src.file_path}-${src.start_line}-${idx}`}
              className="bg-surface border border-border border-l-4 border-l-muted-blue px-3 py-2"
            >
              <div className="flex items-center gap-1.5 font-mono text-[13px] font-medium text-ink break-all">
                <FileCode2 size={13} className="shrink-0 text-muted" />
                <span>{src.file_path}</span>
                <span className="text-muted font-normal">
                  (L{src.start_line}–{src.end_line})
                </span>
              </div>
              <div className="font-mono text-[11px] text-muted mt-0.5">
                symbol: {src.name || '—'} · type: {src.type || '—'}
                {src.rrf_score !== undefined ? ` · rrf: ${src.rrf_score}` : ''}
              </div>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  )
}
