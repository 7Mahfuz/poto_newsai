import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { auth } from './lib/api'
import { Dashboard } from './pages/Dashboard'
import { Login } from './pages/Login'
import { Queue } from './pages/Queue'
import { Review } from './pages/Review'
import { Settings } from './pages/Settings'
import { Sources } from './pages/Sources'
import { Stories } from './pages/Stories'

export default function App() {
  const qc = useQueryClient()
  const [signedIn, setSignedIn] = useState(Boolean(auth.token))

  useEffect(() => {
    const onLogout = () => setSignedIn(false)
    window.addEventListener('newsai:logout', onLogout)
    return () => window.removeEventListener('newsai:logout', onLogout)
  }, [])

  if (!signedIn) return <Login onLogin={() => setSignedIn(true)} />

  const logout = () => {
    auth.set(null)
    qc.clear()
    setSignedIn(false)
  }

  return (
    <Routes>
      <Route element={<Layout onLogout={logout} />}>
        <Route index element={<Dashboard />} />
        <Route path="queue" element={<Queue />} />
        <Route path="review/:id" element={<Review />} />
        <Route path="stories" element={<Stories />} />
        <Route path="sources" element={<Sources />} />
        <Route path="settings" element={<Settings />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
