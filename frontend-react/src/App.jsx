import React from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { CodeSageProvider } from './context/CodeSageContext'
import AppLayout from './components/layout/AppLayout'
import WorkspacePage from './pages/WorkspacePage'
import ChatPage from './pages/ChatPage'
import ArchitecturePage from './pages/ArchitecturePage'
import BugInvestigationPage from './pages/BugInvestigationPage'

export default function App() {
  return (
    <CodeSageProvider>
      <BrowserRouter>
        <AppLayout>
          <Routes>
            <Route path="/" element={<WorkspacePage />} />
            <Route path="/chat" element={<ChatPage />} />
            <Route path="/architecture" element={<ArchitecturePage />} />
            <Route path="/bugs" element={<BugInvestigationPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </AppLayout>
      </BrowserRouter>
    </CodeSageProvider>
  )
}
