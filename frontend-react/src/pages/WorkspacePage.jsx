import React, { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertCircle, CheckCircle2, FileText, Loader2 } from 'lucide-react'
import PageHeader from '../components/common/PageHeader'
import StickyCard from '../components/common/StickyCard'
import { useCodeSage } from '../context/CodeSageContext'
import { groupFilesByDirectory, shortRepoName } from '../utils/repo'

export default function WorkspacePage() {
  const {
    backendStatus,
    repoId,
    scannedUrl,
    scanStats,
    scanHistory,
    isScanning,
    scanError,
    runScan,
    selectRepository,
  } = useCodeSage()

  const [urlInput, setUrlInput] = useState(scannedUrl || '')
  const [showFiles, setShowFiles] = useState(false)

  // Keep input synced when switching repositories from session history
  useEffect(() => {
    setUrlInput(scannedUrl || '')
  }, [scannedUrl, repoId])

  const handleSubmit = async (e) => {
    e.preventDefault()
    await runScan(urlInput)
  }

  const fileGroups = useMemo(
    () => groupFilesByDirectory(scanStats?.files || []),
    [scanStats]
  )

  const heroTitle = repoId ? shortRepoName(repoId) : 'Open a new notebook'

  return (
    <>
      <PageHeader note="repository overview" title={heroTitle} />

      <form onSubmit={handleSubmit} className="flex flex-wrap gap-[10px]">
        <input
          type="url"
          aria-label="GitHub repository URL"
          placeholder="https://github.com/owner/repository"
          value={urlInput}
          onChange={(e) => setUrlInput(e.target.value)}
          disabled={isScanning}
          className="flex-1 basis-[320px] font-body text-[15px] text-ink bg-surface border border-border rounded-[2px] px-3 py-3 min-w-0 focus:outline-none focus:border-ink"
        />
        <button
          type="submit"
          disabled={isScanning}
          className="px-6 min-h-[46px] border-0 bg-ink text-surface font-body text-[14px] font-bold inline-flex items-center justify-center gap-2 hover:opacity-90 disabled:opacity-60 cursor-pointer"
        >
          {isScanning ? (
            <>
              <Loader2 size={15} className="animate-spin" />
              Scanning...
            </>
          ) : (
            'Scan repository ✶'
          )}
        </button>
      </form>

      {scanError ? (
        <div
          role="alert"
          className="flex items-start gap-2.5 bg-surface border border-border border-l-4 border-l-pink px-4 py-3 font-body text-[14px] text-ink"
        >
          <AlertCircle size={17} className="shrink-0 mt-0.5 text-ink" />
          <span>{scanError}</span>
        </div>
      ) : null}

      {scanStats && !isScanning && !scanError ? (
        <div className="flex items-center gap-2 bg-surface border border-border border-l-4 border-l-sage px-4 py-2.5 font-mono text-[12px] text-ink">
          <CheckCircle2 size={15} className="shrink-0" />
          <span>
            Indexed {scanStats.total_files} files ({scanStats.total_chunks} code chunks) · repo_id:{' '}
            <code>{repoId}</code>
          </span>
        </div>
      ) : null}

      <div className="flex flex-wrap gap-5">
        <StickyCard
          label="indexed files"
          value={scanStats ? String(scanStats.total_files ?? 0) : '—'}
          meta={scanStats ? `${fileGroups.length} directories` : ''}
          color="blue"
          tilt="-1deg"
        />
        <StickyCard
          label="code chunks"
          value={scanStats ? String(scanStats.total_chunks ?? 0) : '—'}
          meta={scanStats ? 'chromadb + bm25' : ''}
          color="sage"
          tilt="1deg"
        />
        <StickyCard
          label="architecture map"
          value={scanStats ? 'Indexed' : '—'}
          meta={scanStats ? 'persisted on backend' : ''}
          color="pink"
          tilt="-0.5deg"
        />
      </div>

      {!scanStats ? (
        <p className="m-0 text-muted text-[15px]">
          Repository name, URL and scan status appear here after your first scan.
        </p>
      ) : (
        <div className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="m-0 text-muted text-[14px]">
              Connected: <code className="font-mono text-ink">{scannedUrl}</code> · Backend{' '}
              <span className="font-mono text-ink">
                {backendStatus.online ? 'online' : 'offline'}
              </span>
            </p>
            <div className="flex flex-wrap gap-2">
              <Link
                to="/chat"
                className="font-body text-[13px] font-bold px-3.5 py-2 bg-butter text-ink no-underline hover:opacity-90"
              >
                Open Chat →
              </Link>
              <Link
                to="/architecture"
                className="font-body text-[13px] font-bold px-3.5 py-2 bg-sage text-ink no-underline hover:opacity-90"
              >
                Explore Map →
              </Link>
              <button
                type="button"
                onClick={() => setShowFiles((v) => !v)}
                className="font-mono text-[12px] px-3 py-2 border border-border bg-surface text-ink hover:bg-paper"
              >
                {showFiles ? 'Hide files' : `View files (${scanStats.files?.length || 0})`}
              </button>
            </div>
          </div>

          {showFiles && scanStats.files?.length ? (
            <div className="paper-sheet !p-4 max-h-[340px] overflow-y-auto">
              <div className="flex flex-col gap-1.5">
                {scanStats.files.map((file) => (
                  <div
                    key={file.file_path}
                    className="flex items-center justify-between gap-3 font-mono text-[12px] py-1.5 px-2.5 border border-border bg-paper/50"
                  >
                    <span className="inline-flex items-center gap-2 text-ink break-all">
                      <FileText size={13} className="shrink-0 text-muted" />
                      {file.file_path}
                    </span>
                    <span className="text-muted whitespace-nowrap">
                      {file.total_lines} lines · {file.extension}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {scanHistory.length > 1 ? (
            <div className="paper-sheet !p-4">
              <div className="font-mono text-[12px] text-muted mb-2">
                scanned repositories this session
              </div>
              <div className="flex flex-wrap gap-2">
                {scanHistory.map((item) => (
                  <button
                    key={item.repo_id}
                    type="button"
                    onClick={() => selectRepository(item.repo_id)}
                    className={[
                      'font-mono text-[12px] px-3 py-1.5 border border-border text-ink cursor-pointer',
                      item.repo_id === repoId ? 'bg-butter font-semibold' : 'bg-surface hover:bg-paper',
                    ].join(' ')}
                  >
                    {shortRepoName(item.repo_id)} ({item.total_files})
                  </button>
                ))}
              </div>
            </div>
          ) : null}
        </div>
      )}
    </>
  )
}
