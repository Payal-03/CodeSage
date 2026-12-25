import React, { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { checkHealth, scanRepository } from '../services/api'

const CodeSageContext = createContext(null)

export function CodeSageProvider({ children }) {
  const [backendStatus, setBackendStatus] = useState({
    online: false,
    checking: true,
    error: null,
  })

  // Exact repo_id returned by POST /repository/scan — never reconstructed
  const [repoId, setRepoId] = useState(null)
  const [scannedUrl, setScannedUrl] = useState('')
  const [scanStats, setScanStats] = useState(null)
  const [scanHistory, setScanHistory] = useState({})
  const [isScanning, setIsScanning] = useState(false)
  const [scanError, setScanError] = useState(null)

  // Keyed by exact repo_id so switching repos never leaks chat or bug reports
  const [chatsByRepo, setChatsByRepo] = useState({})
  const [bugsByRepo, setBugsByRepo] = useState({})

  const activeKey = repoId || '__none__'
  const chatHistory = chatsByRepo[activeKey] || []
  const bugReport = bugsByRepo[activeKey] || null

  const refreshHealth = useCallback(async () => {
    setBackendStatus((prev) => ({ ...prev, checking: true }))
    try {
      await checkHealth()
      setBackendStatus({ online: true, checking: false, error: null })
    } catch (err) {
      setBackendStatus({ online: false, checking: false, error: err.message })
    }
  }, [])

  useEffect(() => {
    refreshHealth()
  }, [refreshHealth])

  const runScan = useCallback(async (githubUrl) => {
    if (isScanning) return null
    const cleanUrl = String(githubUrl || '').trim()
    if (!/^https:\/\/github\.com\/[^/\s]+\/[^/\s]+/i.test(cleanUrl)) {
      setScanError('Please enter a valid HTTPS GitHub repository URL (https://github.com/owner/repo).')
      return null
    }

    setIsScanning(true)
    setScanError(null)
    try {
      const data = await scanRepository(cleanUrl)
      const returnedRepoId = data?.repo_id || null
      setScannedUrl(cleanUrl)
      setRepoId(returnedRepoId)
      setScanStats(data)
      if (returnedRepoId) {
        setScanHistory((prev) => ({
          ...prev,
          [returnedRepoId]: {
            repo_id: returnedRepoId,
            github_url: cleanUrl,
            total_files: data.total_files,
            total_chunks: data.total_chunks,
            scanned_at: new Date().toISOString(),
            data,
          },
        }))
      }
      setBackendStatus({ online: true, checking: false, error: null })
      return data
    } catch (err) {
      setScanError(err.message || 'Repository scanning failed.')
      return null
    } finally {
      setIsScanning(false)
    }
  }, [isScanning])

  const selectRepository = useCallback(
    (targetRepoId) => {
      const record = scanHistory[targetRepoId]
      if (!record) return
      setRepoId(record.repo_id)
      setScannedUrl(record.github_url)
      setScanStats(record.data)
      setScanError(null)
    },
    [scanHistory]
  )

  const appendChatMessage = useCallback(
    (message, targetRepoId = activeKey) => {
      const key = targetRepoId || '__none__'
      setChatsByRepo((prev) => ({
        ...prev,
        [key]: [...(prev[key] || []), message],
      }))
    },
    [activeKey]
  )

  const clearChatHistory = useCallback(() => {
    setChatsByRepo((prev) => ({
      ...prev,
      [activeKey]: [],
    }))
  }, [activeKey])

  const setActiveBugReport = useCallback(
    (report, targetRepoId = activeKey) => {
      const key = targetRepoId || '__none__'
      setBugsByRepo((prev) => ({
        ...prev,
        [key]: report,
      }))
    },
    [activeKey]
  )

  const value = {
    backendStatus,
    refreshHealth,
    repoId,
    scannedUrl,
    scanStats,
    scanHistory: Object.values(scanHistory),
    isScanning,
    scanError,
    setScanError,
    runScan,
    selectRepository,
    chatHistory,
    appendChatMessage,
    clearChatHistory,
    bugReport,
    setActiveBugReport,
  }

  return <CodeSageContext.Provider value={value}>{children}</CodeSageContext.Provider>
}

export function useCodeSage() {
  const ctx = useContext(CodeSageContext)
  if (!ctx) {
    throw new Error('useCodeSage must be used inside CodeSageProvider')
  }
  return ctx
}
