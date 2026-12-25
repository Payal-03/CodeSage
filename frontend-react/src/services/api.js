const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/+$/, '')

async function request(path, options = {}, timeoutMs = 120000) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)

  try {
    const res = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      signal: controller.signal,
      headers: {
        'Content-Type': 'application/json',
        ...(options.headers || {}),
      },
    })

    let data = null
    const contentType = res.headers.get('content-type') || ''
    if (contentType.includes('application/json')) {
      data = await res.json()
    } else {
      const text = await res.text()
      data = text ? { detail: text } : null
    }

    if (!res.ok) {
      const detail = data?.detail || data?.message || `Request failed (${res.status})`
      const err = new Error(detail)
      err.status = res.status
      err.data = data
      throw err
    }

    return data
  } catch (err) {
    if (err.name === 'AbortError') {
      throw new Error('Request timed out waiting for the CodeSage backend.')
    }
    if (err instanceof TypeError && /fetch|network/i.test(err.message)) {
      throw new Error('Cannot reach CodeSage backend. Make sure FastAPI is running on :8000.')
    }
    throw err
  } finally {
    clearTimeout(timer)
  }
}

export const apiBaseUrl = API_BASE_URL

export async function checkHealth() {
  return request('/health', { method: 'GET' }, 4000)
}

export async function scanRepository(githubUrl) {
  return request(
    '/repository/scan',
    {
      method: 'POST',
      body: JSON.stringify({ github_url: githubUrl.trim() }),
    },
    300000
  )
}

export async function askRepository(question, repoId) {
  const payload = { question: question.trim() }
  // Preserve exact returned repo_id; never invent or reconstruct one
  if (repoId) {
    payload.repo_id = repoId
  }
  return request(
    '/repository/ask',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    180000
  )
}

export async function investigateBug(bugDescription, errorTrace, repoId) {
  const payload = {
    bug_description: bugDescription.trim(),
    error_trace: errorTrace && errorTrace.trim() ? errorTrace.trim() : null,
  }
  if (repoId) {
    payload.repo_id = repoId
  }
  return request(
    '/repository/investigate-bug',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    180000
  )
}
