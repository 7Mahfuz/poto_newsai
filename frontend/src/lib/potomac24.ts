/** Display labels for the Potomac24 organization list. */
import { Check, Minus, TriangleAlert, X } from 'lucide-react'
import type { CapabilityLevel, Channel, OrgLinkKind, OrgStatus } from './types'

export const STATUS: Record<OrgStatus, { label: string; tone: string }> = {
  ready: { label: 'Ready', tone: 'text-success bg-success/10 border-success/25' },
  partial: { label: 'Partial', tone: 'text-warning bg-warning/10 border-warning/25' },
  unusable: { label: 'Not usable', tone: 'text-muted bg-panel-2 border-line' },
  blocked: { label: 'Blocked', tone: 'text-danger bg-danger/10 border-danger/25' },
  manual: { label: 'Manual', tone: 'text-info bg-info/10 border-info/25' },
}
export const STATUS_ORDER: OrgStatus[] = ['ready', 'partial', 'blocked', 'unusable', 'manual']

export const LINK_LABEL: Record<OrgLinkKind, string> = {
  website: 'Website',
  events: 'Events / news',
  linkedin: 'LinkedIn',
  facebook: 'Facebook',
  youtube: 'YouTube',
}
export const LINK_ORDER: OrgLinkKind[] = ['website', 'events', 'linkedin', 'facebook', 'youtube']

export const CHANNELS: { key: Channel; label: string }[] = [
  { key: 'website', label: 'Website' },
  { key: 'news', label: 'Own news' },
  { key: 'events', label: 'Events' },
  { key: 'mentions', label: 'News mentions' },
  { key: 'linkedin', label: 'LinkedIn' },
  { key: 'facebook', label: 'Facebook' },
  { key: 'youtube', label: 'YouTube' },
]

export const LEVEL: Record<CapabilityLevel, { label: string; icon: typeof Check; tone: string }> = {
  yes: { label: 'Works', icon: Check, tone: 'text-success bg-success/12' },
  partial: { label: 'Partly', icon: TriangleAlert, tone: 'text-warning bg-warning/12' },
  no: { label: "Can't", icon: X, tone: 'text-danger bg-danger/10' },
  none: { label: 'Nothing to try', icon: Minus, tone: 'text-faint' },
}
