import React from 'react'
import { NavLink } from 'react-router-dom'
import { useCodeSage } from '../../context/CodeSageContext'
import { shortRepoName } from '../../utils/repo'

const NAV_ITEMS = [
  { to: '/', label: 'Workspace', end: true },
  { to: '/chat', label: 'Chat' },
  { to: '/architecture', label: 'Architecture' },
  { to: '/bugs', label: 'Bug Investigation' },
]

export default function TopNav() {
  const { repoId } = useCodeSage()
  const repoLabel = repoId ? shortRepoName(repoId) : 'no repository connected'

  return (
    <nav
      aria-label="Primary navigation"
      className="w-full flex flex-wrap gap-[6px] items-center px-6 py-[10px] bg-surface border-b border-border"
    >
      <NavLink
        to="/"
        className="font-display text-[28px] leading-none text-ink mr-5 no-underline hover:text-ink"
      >
        ✶ CodeSage
      </NavLink>

      <div className="flex flex-wrap gap-[6px] items-center">
        {NAV_ITEMS.map((item) => (
          <NavLink
            key={item.to}
            to={item.to}
            end={item.end}
            className={({ isActive }) =>
              [
                'min-h-[44px] px-4 inline-flex items-center font-body text-[14px] font-bold text-ink transition-colors no-underline',
                isActive ? 'bg-butter' : 'bg-transparent hover:bg-butter/40',
              ].join(' ')
            }
          >
            {item.label}
          </NavLink>
        ))}
      </div>

      <span
        className={[
          'ml-auto font-mono text-[12px] px-[10px] py-[6px] text-ink whitespace-nowrap',
          repoId ? 'bg-sage' : 'bg-pink',
        ].join(' ')}
        title={repoId || 'No repository connected'}
      >
        {repoId ? `● ${repoLabel}` : '○ no repository connected'}
      </span>
    </nav>
  )
}
