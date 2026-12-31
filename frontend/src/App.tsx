import { useQueryClient } from '@tanstack/react-query'
import { lazy, useEffect, useState } from 'react'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { Layout } from './components/Layout'
import { ServerWakeGate } from './components/ServerWakeGate'
import { auth } from './lib/api'
import { Login } from './pages/Login'
import { SetPassword } from './pages/SetPassword'

// Each page is its own chunk, so the first load only downloads the page being opened.
const Dashboard = lazy(() => import('./pages/Dashboard').then((m) => ({ default: m.Dashboard })))
const DailyDesk = lazy(() => import('./pages/DailyDesk').then((m) => ({ default: m.DailyDesk })))
const RegionalBrief = lazy(() => import('./pages/RegionalBrief').then((m) => ({ default: m.RegionalBrief })))
const Queue = lazy(() => import('./pages/Queue').then((m) => ({ default: m.Queue })))
const Review = lazy(() => import('./pages/Review').then((m) => ({ default: m.Review })))
const Settings = lazy(() => import('./pages/Settings').then((m) => ({ default: m.Settings })))
const Users = lazy(() => import('./pages/Users').then((m) => ({ default: m.Users })))
const Sources = lazy(() => import('./pages/Sources').then((m) => ({ default: m.Sources })))
const Stories = lazy(() => import('./pages/Stories').then((m) => ({ default: m.Stories })))
const Transcript = lazy(() => import('./pages/Transcript').then((m) => ({ default: m.Transcript })))
const RecordTranscribe = lazy(() => import('./pages/RecordTranscribe').then((m) => ({ default: m.RecordTranscribe })))
const Workspace = lazy(() => import('./pages/Workspace').then((m) => ({ default: m.Workspace })))
const Potomac24 = lazy(() => import('./pages/Potomac24').then((m) => ({ default: m.Potomac24 })))
const Magazine = lazy(() => import('./pages/Magazine').then((m) => ({ default: m.Magazine })))
const Opportunities = lazy(() => import('./pages/Opportunities').then((m) => ({ default: m.Opportunities })))
const Radar = lazy(() => import('./pages/Radar').then((m) => ({ default: m.Radar })))
const MarylandMedTech = lazy(() => import('./pages/MarylandMedTech').then((m) => ({ default: m.MarylandMedTech })))
const Ecosystem = lazy(() => import('./pages/Ecosystem').then((m) => ({ default: m.Ecosystem })))
const LiveDesk = lazy(() => import('./pages/LiveDesk').then((m) => ({ default: m.LiveDesk })))
const LetsChat = lazy(() => import('./pages/LetsChat').then((m) => ({ default: m.LetsChat })))

export default function App() {
  const qc = useQueryClient()
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const [signedIn, setSignedIn] = useState(Boolean(auth.token))

  useEffect(() => {
    const onLogout = () => {
      qc.clear() // the next person to sign in here must not see what this one loaded
      setSignedIn(false)
    }
    window.addEventListener('newsai:logout', onLogout)
    return () => window.removeEventListener('newsai:logout', onLogout)
  }, [qc])

  const logout = () => {
    auth.set(null)
    qc.clear()
    setSignedIn(false)
  }

  return (
    <ServerWakeGate>
      {pathname === '/set-password' ? (
        <SetPassword
          onDone={(token) => {
            qc.clear() // someone else may have been signed in here
            if (token) {
              auth.set(token)
              setSignedIn(true)
            }
            navigate('/', { replace: true })
          }}
        />
      ) : !signedIn ? (
        <Login onLogin={() => setSignedIn(true)} />
      ) : (
        <Routes>
          <Route element={<Layout onLogout={logout} />}>
            <Route index element={<Dashboard />} />
            <Route path="desk" element={<DailyDesk key="p24" />} />
            <Route path="queue" element={<Queue key="p24" />} />
            <Route path="general" element={<Queue key="general" stream="general" />} />
            <Route path="general/brief" element={<RegionalBrief />} />
            <Route path="general/desk" element={<DailyDesk key="general" stream="general" />} />
            <Route path="medtech-news" element={<Queue key="medtech" stream="medtech" />} />
            <Route path="medtech-news/desk" element={<DailyDesk key="medtech" stream="medtech" />} />
            <Route path="review/:id" element={<Review />} />
            <Route path="stories" element={<Stories />} />
            <Route path="write" element={<Transcript />} />
            <Route path="record" element={<RecordTranscribe />} />
            <Route path="workspace" element={<Workspace />} />
            <Route path="workspace/:id" element={<Workspace />} />
            <Route path="sources" element={<Sources />} />
            <Route path="sources/potomac24" element={<Potomac24 />} />
            <Route path="radar" element={<Radar />} />
            <Route path="ecosystem" element={<Ecosystem />} />
            <Route path="maryland-medtech" element={<MarylandMedTech />} />
            <Route path="live" element={<LiveDesk />} />
            <Route path="live/:id" element={<LiveDesk />} />
            <Route path="funding" element={<Opportunities key="funding" kind="funding" />} />
            <Route path="pitch-competitions" element={<Opportunities key="pitch" kind="pitch" />} />
            <Route path="events" element={<Opportunities key="event" kind="event" />} />
            <Route path="magazine" element={<Magazine />} />
            <Route path="users" element={<Users />} />
            <Route path="settings" element={<Settings />} />
            {/* AI key test chat: reachable by URL only, not in the menu. */}
            <Route path="letschat" element={<LetsChat />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      )}
    </ServerWakeGate>
  )
}
