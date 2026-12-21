import { clsx } from 'clsx'
import { ArrowDown, ArrowUp, GripVertical, RotateCcw } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import { Button, Toggle } from './ui'

export interface OrderItem {
  key: string
  name: string
  on: boolean
  /** Has what it needs (a key, a server ...). Providers that aren't ready can be placed but not switched on. */
  ready: boolean
  /** Small grey line under the name. */
  note?: ReactNode
}

const signature = (items: OrderItem[]) => items.map((i) => `${i.key}:${i.on ? 1 : 0}`).join(',')

/**
 * A short list an editor can reorder (drag a row, or the arrows) and switch on or off, saved with one button. Used for the AI order and the
 * web searches. The first row is asked first. Mount it with `key` set to the saved list, so it starts from what is saved.
 */
export function ProviderOrder({
  items,
  customized,
  saving,
  resetting,
  noun,
  onSave,
  onReset,
  beforeSwitchOn,
}: {
  items: OrderItem[]
  customized: boolean
  saving: boolean
  resetting: boolean
  /** "AI" or "search": used in messages. */
  noun: string
  onSave: (items: OrderItem[]) => void
  onReset: () => void
  /** Return false to stop a provider being switched on (e.g. after asking about cost). */
  beforeSwitchOn?: (item: OrderItem) => Promise<boolean>
}) {
  const [draft, setDraft] = useState(items)
  const dirty = signature(draft) !== signature(items)
  const working = draft.filter((i) => i.on && i.ready)

  const [dragKey, setDragKey] = useState<string | null>(null)
  const [overIndex, setOverIndex] = useState<number | null>(null)

  const move = (index: number, by: -1 | 1) =>
    setDraft((d) => {
      const next = [...d]
      ;[next[index], next[index + by]] = [next[index + by], next[index]]
      return next
    })

  /** Drop the dragged row at `to` (the row it was dropped on). */
  const moveTo = (key: string, to: number) =>
    setDraft((d) => {
      const from = d.findIndex((i) => i.key === key)
      if (from < 0 || from === to) return d
      const next = [...d]
      const [row] = next.splice(from, 1)
      next.splice(to, 0, row)
      return next
    })

  const endDrag = () => {
    setDragKey(null)
    setOverIndex(null)
  }

  const setOn = async (item: OrderItem, on: boolean) => {
    if (!on && item.ready && working.length === 1 && working[0].key === item.key) {
      toast.error(`Keep at least one ${noun} switched on`, {
        description: `${item.name} is the only one that works right now. Switch another on first.`,
      })
      return
    }
    if (on && beforeSwitchOn && !(await beforeSwitchOn(item))) return
    setDraft((d) => d.map((i) => (i.key === item.key ? { ...i, on } : i)))
  }

  return (
    <div>
      <ol className="divide-y divide-line-soft">
        {draft.map((item, index) => {
          const active = item.on && item.ready
          return (
            <li
              key={item.key}
              draggable
              onDragStart={(e) => {
                e.dataTransfer.effectAllowed = 'move'
                e.dataTransfer.setData('text/plain', item.key)
                setDragKey(item.key)
              }}
              onDragOver={(e) => {
                if (!dragKey) return
                e.preventDefault()
                e.dataTransfer.dropEffect = 'move'
                if (overIndex !== index) setOverIndex(index)
              }}
              onDrop={(e) => {
                e.preventDefault()
                if (dragKey) moveTo(dragKey, index)
                endDrag()
              }}
              onDragEnd={endDrag}
              className={clsx(
                'flex items-center gap-2 py-2 text-sm transition-colors',
                dragKey === item.key && 'opacity-40',
                dragKey && overIndex === index && dragKey !== item.key && 'bg-accent/10',
              )}
            >
              <span
                className="grid size-6 shrink-0 cursor-grab place-items-center rounded text-faint hover:bg-panel-2 hover:text-ink active:cursor-grabbing"
                title="Drag to change the order"
                aria-hidden
              >
                <GripVertical className="size-4 shrink-0" />
              </span>
              <span className="w-4 shrink-0 text-center font-mono text-[0.6875rem] text-faint">{index + 1}</span>
              <div className="min-w-0 flex-1">
                <div className={clsx('truncate', active ? 'text-ink' : 'text-muted')}>{item.name}</div>
                <div className="text-xs text-faint">
                  {!item.ready ? item.note : item.on ? (index === 0 ? 'Asked first' : item.note) : 'Switched off'}
                </div>
              </div>
              <Button
                size="sm"
                variant="ghost"
                className="!size-8 shrink-0 !px-0"
                icon={<ArrowUp className="size-4 shrink-0" />}
                aria-label={`Move ${item.name} up`}
                disabled={index === 0}
                tip={{ title: 'Move up', description: 'Ask this one earlier.' }}
                disabledReason="It is already first."
                onClick={() => move(index, -1)}
              />
              <Button
                size="sm"
                variant="ghost"
                className="!size-8 shrink-0 !px-0"
                icon={<ArrowDown className="size-4 shrink-0" />}
                aria-label={`Move ${item.name} down`}
                disabled={index === draft.length - 1}
                tip={{ title: 'Move down', description: 'Ask this one later.' }}
                disabledReason="It is already last."
                onClick={() => move(index, 1)}
              />
              {item.ready ? (
                <Toggle
                  checked={item.on}
                  onChange={(v) => void setOn(item, v)}
                  label={`${item.name} ${item.on ? 'on' : 'off'}`}
                  tip={{ title: item.on ? 'Switch off' : 'Switch on', description: item.on ? 'Skip this one.' : 'Use this one again.' }}
                />
              ) : (
                <span className="w-9 shrink-0 text-center font-mono text-[0.625rem] text-faint">not set</span>
              )}
            </li>
          )
        })}
      </ol>
      {working.length === 0 && (
        <p className="mt-2 text-xs text-danger">Nothing switched on is set up yet, so this can't work. Switch on one that has its key.</p>
      )}
      <div className="mt-3 flex items-center justify-end gap-2">
        <Button
          size="sm"
          variant="ghost"
          icon={<RotateCcw className="size-3.5" />}
          loading={resetting}
          disabled={!customized}
          disabledReason="You are already using the built-in order."
          tip={{ title: 'Back to the built-in order', description: 'Forget your order and switches. Every provider is on again, in the built-in order.' }}
          onClick={onReset}
        >
          Built-in order
        </Button>
        <Button
          size="sm"
          variant="primary"
          loading={saving}
          disabled={!dirty || working.length === 0}
          disabledReason={!dirty ? 'Move or switch something first.' : 'Switch on a provider that is set up first.'}
          tip={{ title: 'Save', description: 'Applies at once, also to jobs already waiting.' }}
          onClick={() => onSave(draft)}
        >
          Save order
        </Button>
      </div>
    </div>
  )
}
