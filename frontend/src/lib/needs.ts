/** What a draft still needs before approving: the same three states as the server (services/review_state.py). */
import { Camera, ShieldAlert, ShieldCheck } from 'lucide-react'
import { reviewRisks, type ArticleDetail, type DraftNeeds } from './types'

export const NEEDS: Record<DraftNeeds, { label: string; desc: string; icon: typeof ShieldCheck; iconTone: string; tone: string }> = {
  ready: { label: 'Ready', desc: 'The fact check passed, the wording is original and the pictures are cleared.', icon: ShieldCheck, iconTone: 'text-success', tone: 'border-success/30 bg-success/10 text-success' },
  photo: { label: 'Photo rights', desc: "The text passed its checks. A picture is someone else's photo: confirm we may use it, or pick another.", icon: Camera, iconTone: 'text-info', tone: 'border-info/30 bg-info/10 text-info' },
  text: { label: 'Check the text', desc: 'The fact check or the wording check found something to look at, or has not run on this text.', icon: ShieldAlert, iconTone: 'text-warning', tone: 'border-warning/30 bg-warning/10 text-warning' },
}
export const NEEDS_ORDER: DraftNeeds[] = ['ready', 'photo', 'text']

export function needsOf(a: ArticleDetail): DraftNeeds {
  const risks = reviewRisks(a)
  if (a.fact_check?.verdict !== 'pass' || a.fact_check?.background?.length || risks.some((r) => r !== 'image_rights_unconfirmed')) return 'text'
  return risks.length ? 'photo' : 'ready'
}
