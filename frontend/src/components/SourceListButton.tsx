/** Review and Daily Desk pages: "Source list" opens the page's list in a popup, with links and a way to add new ones. */
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ListChecks } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../lib/api'
import { MedtechSourceList } from '../pages/MedtechSourceList'
import { SourceListDialog } from '../pages/Potomac24SourceList'
import { Modal } from '../pages/workspace/shared'
import { Button, Skeleton } from './ui'

export function SourceListButton({ stream }: { stream: 'p24' | 'medtech' }) {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const close = () => {
    setOpen(false)
    // The page behind counts and lists the same organizations.
    for (const queryKey of [['desk-orgs', stream], ['articles', 'by-org', stream], ['desk', stream]]) qc.invalidateQueries({ queryKey })
  }
  return (
    <>
      <Button
        icon={<ListChecks className="size-4" />}
        onClick={() => setOpen(true)}
        tip={{
          title: 'Source list',
          description: stream === 'medtech' ? 'See the people and organizations this news comes from, with their links, and add new ones.' : 'See the organizations this news comes from, with their links, and add new ones.',
        }}
      >
        Source list
      </Button>
      {open && (stream === 'medtech' ? <MedtechSourceList onClose={close} /> : <Potomac24List onClose={close} />)}
    </>
  )
}

function Potomac24List({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const list = useQuery({ queryKey: ['potomac24-sources'], queryFn: api.potomac24Sources })
  if (!list.data)
    return (
      <Modal open wide title="Potomac24 source list" onClose={onClose}>
        {list.isError ? (
          <div className="space-y-3 p-5 text-sm" role="alert">
            <p>The list didn't load: {list.error.message}</p>
            <Button size="sm" loading={list.isFetching} onClick={() => list.refetch()}>Try again</Button>
          </div>
        ) : (
          <div className="space-y-3 p-5" aria-label="Loading the list">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-20" />)}</div>
        )}
      </Modal>
    )
  return (
    <SourceListDialog
      open
      data={list.data}
      onClose={onClose}
      onChanged={() => {
        qc.invalidateQueries({ queryKey: ['potomac24-sources'] })
        qc.invalidateQueries({ queryKey: ['sources'] })
      }}
      onShowFeeds={(id) => {
        onClose()
        navigate(`/sources/potomac24?feeds=${encodeURIComponent(id)}`)
      }}
    />
  )
}
