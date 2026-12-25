import React from 'react'
import TopNav from './TopNav'

export default function AppLayout({ children }) {
  return (
    <div className="min-h-screen flex flex-col">
      <TopNav />
      <main className="w-full max-w-[1040px] mx-auto px-6 py-10 flex flex-col gap-6 flex-1">
        {children}
      </main>
    </div>
  )
}
