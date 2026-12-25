export function shortRepoName(urlOrId) {
  if (!urlOrId) return ''
  const cleaned = String(urlOrId).trim().replace(/\/+$/, '').replace(/\.git$/, '')
  const parts = cleaned.split('/')
  if (parts.length >= 2) {
    return `${parts[parts.length - 2]}/${parts[parts.length - 1]}`
  }
  return parts[parts.length - 1] || cleaned
}

export function groupFilesByDirectory(files = []) {
  const groups = {}
  for (const file of files) {
    const normalized = String(file.file_path || '').replace(/\\/g, '/')
    const idx = normalized.lastIndexOf('/')
    const dir = idx === -1 ? '(root)' : normalized.slice(0, idx)
    if (!groups[dir]) groups[dir] = []
    groups[dir].push({ ...file, normalized_path: normalized })
  }
  return Object.entries(groups)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([directory, items]) => ({
      directory,
      files: items.sort((a, b) => a.normalized_path.localeCompare(b.normalized_path)),
      totalLines: items.reduce((sum, f) => sum + (Number(f.total_lines) || 0), 0),
    }))
}

export function isValidGithubUrl(value) {
  const trimmed = String(value || '').trim()
  return /^https:\/\/github\.com\/[^/\s]+\/[^/\s]+/i.test(trimmed)
}
