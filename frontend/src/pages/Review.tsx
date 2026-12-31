import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import {
  ArrowLeft,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Copy,
  ExternalLink,
  Send,
  FileDown,
  FileText,
  HandHeart,
  ImageOff,
  LayoutTemplate,
  Link2,
  LoaderCircle,
  Maximize2,
  PanelRight,
  Pencil,
  RefreshCw,
  Search,
  Sparkles,
  ShieldAlert,
  ShieldCheck,
  ShieldQuestion,
  ThumbsDown,
  ThumbsUp,
  Type,
  Upload,
  X,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import Markdown from 'react-markdown'
import { useNavigate, useParams } from 'react-router-dom'
import { toast } from 'sonner'
import { dragKind, InStoryBadge, SourcePhotosButton, StoryBody } from '../components/StoryBody'
import { SitePage } from '../components/SitePage'
import { SocialPackCard } from '../components/SocialPack'
import { SocialBadge, SocialMark, WebsiteBadge } from '../components/SocialBadge'
import { ActionLinkButton, KeyDateChip, StoryTypeBadge } from '../components/StoryType'
import { ACTION_BOX_TITLE, ACTION_LINK_KINDS, STORY_TYPES, storyTypeMeta } from '../lib/storyTypes'
import { platformOf, PLATFORM_LABEL } from '../lib/social'
import { Tip } from '../components/Tooltip'
import { OpenedByButton } from '../components/OpenedBy'
import { GooglePanel } from '../components/GooglePanel'
import { NewsCardStudio } from '../components/cardstudio/NewsCardStudio'
import { ResearchCard } from '../components/ResearchCard'
import { ClaudeTools } from '../components/ClaudeTools'
import { claudeReason, money, useClaudeStatus } from '../lib/claude'
import { useSeconds } from '../lib/useSeconds'
import { Button, Card, Chip, BlockHeading, Field, ImageTextOption, imageTextMissing, imageTextToSend, Input, OriginalityMeter, SafeImg, Select, Skeleton, StatusPill, Textarea } from '../components/ui'
import { streamOf } from '../lib/streams'
import { onDeskTab, openDeskTab, type DeskTab } from '../lib/deskTabs'
import { NEEDS, needsOf } from '../lib/needs'
import { useReviewQueue } from '../lib/reviewQueue'
import { api, mediaUrl } from '../lib/api'
import { CATEGORY_NAMES, categoryMeta } from '../lib/categories'
import { useConfirm } from '../lib/confirm'
import { prepareImage, toBase64 } from '../lib/files'
import { storyPictures, fromEditable, samePicture, splitStory, swapMain, toEditable } from '../lib/bodyImages'
import { asPicture, creditOf, DRAG_PICTURE, DRAG_PLACED, kindOf, needsRights, ownerOf, shortCredit } from '../lib/pictures'
import type { StoryPicture } from '../lib/bodyImages'
import { ago, easternDate, host, isDateOnly, pct } from '../lib/format'
import { alpha, inkFor } from '../lib/ink'
import { LENGTH_PRESETS, loadRewritePrefs, MAX_WORDS, MIN_WORDS, rangeProblem, saveRewritePrefs, wordCount, wordsLabel } from '../lib/words'
import type { RewritePrefs } from '../lib/words'
import { chosenImage, DEFAULT_OVERLAP_THRESHOLD, reviewRisks } from '../lib/types'
import type { ArticleDetail, ArticlePatch, FactCheck, HeadlineIdea, ImageCandidate, PolishAction, RawArticleDetail, ReviewAction, ReviewRisk, SourceLink, StoryType } from '../lib/types'

/** Parts of a transcript pasted on the From transcript page, or Funding / Pitch cards: no web page to link to. */
const isSubmitted = (s: { url: string }) => s.url.startsWith('internal://')
/** A Funding / Pitch competition card the story was written from. */
const isCard = (s: { url: string }) => s.url.startsWith('internal://opportunities/')
/** Notes Claude added: web research, or the text read from the story's pictures. */
const claudeNote = (s: { url: string }) =>
  s.url.startsWith('internal://claude/research/') ? 'Claude web research' : s.url.startsWith('internal://claude/pictures/') ? 'Claude read the pictures' : null

export function Review() {
  const id = Number(useParams().id)
  const q = useQuery({ queryKey: ['article', id], queryFn: () => api.article(id) })
  if (q.error) return <p className="text-danger">Couldn't load this draft: {q.error.message}</p>
  if (!q.data) return <ReviewSkeleton />
  // Keyed by id only: saving changes updated_at, and remounting on that threw away unsaved edits,
  // notes and open panels.
  return <ReviewDesk key={q.data.id} article={q.data} />
}

type TextDraft = { headline: string; dek: string; body_md: string; summary: string; key_points: string; tags: string }

const toDraft = (a: ArticleDetail): TextDraft => ({
  headline: a.headline,
  dek: a.dek ?? '',
  body_md: toEditable(a.body_md), // pictures as short [Picture 1: …] lines
  summary: a.summary ?? '',
  key_points: (a.key_points ?? []).join('\n'),
  tags: (a.tags ?? []).join(', '),
})

const fromDraft = (d: TextDraft, saved: string): Partial<ArticleDetail> => ({
  headline: d.headline.trim(),
  dek: d.dek.trim() || null,
  body_md: fromEditable(d.body_md, saved),
  summary: d.summary.trim() || null,
  key_points: d.key_points.split('\n').map((k) => k.trim()).filter(Boolean),
  tags: d.tags.split(',').map((t) => t.trim().replace(/^#/, '')).filter(Boolean),
})

const RISK_TEXT: Record<ReviewRisk, string> = {
  fact_check_failed: 'The fact check found claims that are unsupported or contradict the sources.',
  fact_check_stale: 'The text was edited after the fact check ran, so its result may no longer be accurate.',
  too_close_to_source: 'The wording is too close to one of the source articles.',
  image_rights_unconfirmed: "A picture (the main one, or one inside the story) is another outlet's photo, or an AI remake of one, and nobody has confirmed we have rights to publish it.",
}

function ReviewDesk({ article }: { article: ArticleDetail }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [hoverSource, setHoverSource] = useState<number | null>(null)
  const [hoverClaim, setHoverClaim] = useState<number | null>(null)
  const [editing, setEditing] = useState(false)
  const [googleOpen, setGoogleOpen] = useState(false)
  const [draft, setDraft] = useState<TextDraft>(() => toDraft(article))
  const queue = useReviewQueue(article.stream ?? 'p24', article.id)
  const [tab, setTab] = useState<DeskTab>(loadTab)
  const panel = useRef<HTMLElement>(null)
  /** The whole site page without the tools beside it; stays on from one story to the next in this browser tab. */
  const [full, setFull] = useState(() => sessionStorage.getItem(FULL_KEY) === '1')
  const showFull = (on: boolean) => {
    setFull(on)
    sessionStorage.setItem(FULL_KEY, on ? '1' : '')
  }
  const wide = full && !editing
  /** Where StoryBody puts its "Add pictures" button: outside the page readers see. */
  const [pictureSlot, setPictureSlot] = useState<HTMLElement | null>(null)
  // Each story opens at its top, also when it follows another one.
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [])
  const chooseTab = (t: DeskTab) => {
    setTab(t)
    sessionStorage.setItem(TAB_KEY, t)
    panel.current?.scrollTo({ top: 0 })
  }
  useEffect(
    () =>
      onDeskTab((t) => {
        setFull(false) // the tools are hidden in the full page view
        sessionStorage.removeItem(FULL_KEY)
        setTab(t)
        sessionStorage.setItem(TAB_KEY, t)
        // On a phone the panel is below the story: go to it.
        if (window.matchMedia('(max-width: 1023px)').matches) requestAnimationFrame(() => panel.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
        else panel.current?.scrollTo({ top: 0 })
      }),
    [],
  )
  const dirty = editing && JSON.stringify(draft) !== JSON.stringify(toDraft(article))
  const startEditing = () => {
    setDraft(toDraft(article)) // always start from the latest saved text
    setEditing(true)
  }

  // Warn before closing the tab or reloading with unsaved edits.
  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  // Each source gets an ink by its position; claims reference sources by raw-article id.
  const inks = useMemo(() => new Map(article.sources.map((s, i) => [s.id, inkFor(i)])), [article.sources])
  // Sources that are social media posts: shown as "LinkedIn post" chips (linking to the post) in the header.
  const postSources = article.sources.filter((s) => platformOf(s.url))
  const websiteSource = article.sources.find((s) => s.url && !platformOf(s.url))
  const claimSources = hoverClaim !== null ? article.fact_map?.[hoverClaim]?.source_ids ?? [] : []

  /** Show what the server answered. Changes to the story's text or pictures still being saved are newer than an answer
   *  to anything else, so they stay. own: the answer is to such a change itself. */
  const refresh = (data: ArticleDetail, own = false) => {
    const newer = qc.isMutating({ mutationKey: ['story', article.id] }) > (own ? 1 : 0)
    qc.setQueryData<ArticleDetail>(['article', data.id], (now) =>
      newer && now ? { ...data, body_md: now.body_md, image_url: now.image_url, image_credit: now.image_credit } : data)
    for (const key of ['articles', 'article-counts', 'dashboard', 'stories', 'story-views']) qc.invalidateQueries({ queryKey: [key] })
  }
  // Small field changes (topic, image, rating, notes): stay in edit mode if the editor is in it.
  const save = useMutation({
    mutationFn: (body: ArticlePatch) => api.updateArticle(article.id, body),
    onSuccess: (d) => {
      refresh(d)
      toast.success('Changes saved')
    },
    onError: (e: Error) => toast.error("Changes weren't saved", { description: e.message }),
  })
  // Picking an image: show it at once, save in the background, and put the old one back if the save fails.
  const lastPick = useRef<string | null>(null)
  const pickImage = useMutation({
    mutationKey: ['story', article.id],
    scope: { id: `story-${article.id}` },
    mutationFn: ({ url, credit, body_md }: MainPick) => api.updateArticle(article.id, { image_url: url, image_credit: credit, body_md }),
    onMutate: async (c) => {
      lastPick.current = c.url
      await qc.cancelQueries({ queryKey: ['article', article.id] })
      const prev = qc.getQueryData<ArticleDetail>(['article', article.id])
      if (prev) qc.setQueryData<ArticleDetail>(['article', article.id], { ...prev, image_url: c.url, image_credit: c.credit, body_md: c.body_md ?? prev.body_md })
      return { prev }
    },
    onSuccess: (d, c) => {
      // A quicker second click wins: don't let this older answer switch the picture back.
      if (lastPick.current !== c.url) return
      refresh(d, true)
      toast.success('Main picture changed', {
        description: c.body_md === undefined ? undefined : c.old ? 'The old one took its place in the story.' : 'It was taken out of the story, so it shows once.',
        action: c.old && c.body_md !== undefined ? { label: 'Undo', onClick: () => makeMain(c.old!) } : undefined,
      })
    },
    onError: (e: Error, c, ctx) => {
      if (lastPick.current === c.url && ctx?.prev) qc.setQueryData(['article', article.id], ctx.prev)
      void qc.invalidateQueries({ queryKey: ['article', article.id] })
      toast.error("Image wasn't changed", { description: `${e.message} The previous image is back.` })
    },
  })
  /** One already in the story changes places with the main picture, so no picture shows twice. */
  const makeMain = (p: { url: string; caption: string }) => {
    const now = qc.getQueryData<ArticleDetail>(['article', article.id]) ?? article
    const c = now.image_candidates?.find((x) => samePicture(x.url, p.url))
    const url = c?.url ?? p.url
    if (now.image_url === url) return
    const main = chosenImage(now)
    const drawn = main?.provider === 'card' || main?.provider === 'design' // a news card says nothing inside the story
    const old = now.image_url && !drawn ? (main ? asPicture(main) : { url: now.image_url, alt: '', caption: now.image_credit ?? '' }) : null
    const body = editing ? now.body_md : swapMain(now.body_md, url, old)
    pickImage.mutate({ url, credit: c ? creditOf(c) : p.caption, body_md: body === now.body_md ? undefined : body, old })
  }
  const saveText = useMutation({
    mutationKey: ['story', article.id],
    scope: { id: `story-${article.id}` },
    mutationFn: (body: Partial<ArticleDetail>) => api.updateArticle(article.id, body),
    onSuccess: (d) => {
      refresh(d, true)
      setEditing(false)
      if (d.fact_check?.stale) toast.success('Text saved', { description: 'Wording was re-checked. Re-run the fact check before approving.' })
      else toast.success('Text saved')
    },
    onError: (e: Error) => toast.error("Text wasn't saved", { description: e.message }),
  })
  const recheck = useMutation({
    mutationFn: () => api.recheck(article.id),
    onSuccess: (d) => {
      refresh(d)
      const v = d.fact_check?.verdict
      if (v === 'pass') toast.success('Checks passed', { description: 'Every claim traced to a source.' })
      else if (v === 'unknown') toast.warning('Fact check unavailable', { description: d.fact_check?.notes })
      else toast.warning('Checks finished with warnings', { description: 'See the Checks panel.' })
    },
    onError: (e: Error) => toast.error("Checks didn't run", { description: e.message }),
  })
  const review = useMutation({
    mutationFn: ({ action, override }: { action: ReviewAction; override?: boolean }) => api.review(article.id, action, { override }),
    onSuccess: (d, { action }) => {
      refresh(d)
      const label = { approve: 'Approved', reject: 'Rejected', publish: 'Marked as published', reopen: 'Moved back to review' }[action]
      if (action !== 'approve' && action !== 'reject') {
        if (action === 'reopen') queue.unmark()
        toast.success(label, { description: d.headline })
        return
      }
      // Decided: on to the next draft, with a way back.
      const { next, prev, url } = queue
      queue.markDone()
      toast.success(label, { description: d.headline, duration: 8000, action: { label: 'Undo', onClick: () => void undo() } })
      const to = next ?? prev
      navigate(to ? `/review/${to}` : url)
    },
    onError: (e: Error) => toast.error("Status didn't change", { description: e.message }),
  })
  const undo = async () => {
    try {
      refresh(await api.review(article.id, 'reopen'))
      queue.unmark()
      toast.success('Back in review', { description: article.headline })
      navigate(`/review/${article.id}`)
    } catch (e) {
      toast.error("That wasn't undone", { description: `${(e as Error).message} Open the story and press Move back to review.` })
    }
  }
  const confirm = useConfirm()
  // Leaving the story: ask first when there are unsaved text edits.
  const leave = async (to: string) => {
    if (dirty && !(await confirm({ title: 'Leave without saving?', body: <p>Your changes to this draft haven't been saved.</p>, confirmLabel: 'Leave', cancelLabel: 'Keep editing', tone: 'danger' }))) return
    navigate(to)
  }
  const confirmRights = async (c: ImageCandidate | null, credit?: string | null) => {
    if (!c) return
    // The other pictures this story uses from the same owner: one answer is enough for all of them.
    const placed = storyPictures(article.body_md)
    const same = (article.image_candidates ?? []).filter(
      (x) => needsRights(x) && ownerOf(x) === ownerOf(c) && (x.url === article.image_url || placed.some((p) => samePicture(p.url, x.url))),
    )
    if (same.length > 1) {
      const ok = await confirm({
        title: `Confirm we may publish these ${same.length} photos?`,
        body: (
          <>
            <p>
              This story uses {same.length} photos that belong to {ownerOf(c)}. Confirm only if Potomac24 has permission or a licence to publish them (for
              example a wire subscription or the owner's OK).
            </p>
            <p>Each is published with its credit, and your name is recorded with the confirmation.</p>
          </>
        ),
        confirmLabel: `Yes, for all ${same.length}`,
        cancelLabel: 'Not sure',
        alternative: { label: 'Only this one', onSelect: () => save.mutate({ image_rights_confirmed: true, image_rights_url: c.url }) },
      })
      if (ok) save.mutate({ image_rights_confirmed: true, image_rights_urls: same.map((x) => x.url) })
      return
    }
    const ok = await confirm({
      title: 'Confirm we may publish this image?',
      body: (
        <>
          <p>
            {c.ai_edited ? `This AI-edited image is based on a photo by ${ownerOf(c)}.` : `This photo belongs to ${ownerOf(c)}.`} Confirm only if
            Potomac24 has permission or a licence to publish it (for example a wire subscription or the owner's OK).
          </p>
          <p>It will be published with the credit “{credit || creditOf(c)}”, and your name is recorded with the confirmation.</p>
        </>
      ),
      confirmLabel: 'Yes, we have rights',
      cancelLabel: 'Not sure',
    })
    if (ok) save.mutate({ image_rights_confirmed: true, image_rights_url: c.url })
  }
  const send = useMutation({
    mutationFn: (override: boolean) => api.sendToWordPress(article.id, override),
    onSuccess: ({ article: d, created, warnings }) => {
      refresh(d)
      const open = d.wordpress ? { label: 'Open in WordPress', onClick: () => void window.open(d.wordpress!.edit_url, '_blank', 'noopener') } : undefined
      if (!created) toast.info('Already in WordPress', { description: 'Nothing was changed there. To send a new version, move the WordPress post to the Trash first.', duration: 10000, action: open })
      else if (warnings.length) toast.warning('Sent to WordPress as a draft, but check it', { description: warnings.join(' '), duration: 15000, action: open })
      else toast.success('Sent to WordPress as a draft', { description: 'It is under Posts > News AI Post. Publish it there.', duration: 10000, action: open })
    },
    onError: (e: Error) => toast.error("The story wasn't sent", { description: e.message, duration: 10000 }),
  })
  const sendToWordPress = async () => {
    const risks = reviewRisks(article)
    if (!risks.length) return send.mutate(false)
    const ok = await confirm({
      tone: 'danger',
      title: 'Send with open warnings?',
      body: (
        <>
          <ul className="list-disc space-y-1 pl-5">{risks.map((r) => <li key={r}>{RISK_TEXT[r]}</li>)}</ul>
          <p>It arrives in WordPress as a draft, not published. If you continue, the override is recorded on this article.</p>
        </>
      ),
      confirmLabel: 'Send anyway',
    })
    if (ok) send.mutate(true)
  }
  const decide = async (action: ReviewAction) => {
    const risks = action === 'approve' || action === 'publish' ? reviewRisks(article) : []
    if (!risks.length) return review.mutate({ action })
    const verb = action === 'approve' ? 'Approve' : 'Publish'
    const ok = await confirm({
      tone: 'danger',
      title: `${verb} with open warnings?`,
      body: (
        <>
          <ul className="list-disc space-y-1 pl-5">{risks.map((r) => <li key={r}>{RISK_TEXT[r]}</li>)}</ul>
          <p>If you continue, the override is recorded on this article.</p>
        </>
      ),
      confirmLabel: `${verb} anyway`,
      alternative: risks.includes('fact_check_stale') ? { label: 'Re-run checks first', onSelect: () => recheck.mutate() } : undefined,
    })
    if (ok) review.mutate({ action, override: true })
  }
  const remove = useMutation({
    mutationFn: () => api.deleteArticle(article.id),
    onSuccess: () => {
      toast.success('Draft deleted', { description: article.headline })
      qc.removeQueries({ queryKey: ['article', article.id] })
      for (const key of ['articles', 'article-counts', 'dashboard', 'stories']) qc.invalidateQueries({ queryKey: [key] })
      queue.markDone()
      const to = queue.next ?? queue.prev
      navigate(to ? `/review/${to}` : queue.url)
    },
    onError: (e: Error) => toast.error("Draft wasn't deleted", { description: e.message }),
  })

  const askDelete = async () => {
    const ok = await confirm({
      tone: 'danger',
      title: 'Delete this draft?',
      body: <p>The story stays in Stories, so you can write a fresh draft from it later. Your edits and notes on this draft are lost.</p>,
      confirmLabel: 'Delete draft',
    })
    if (ok) remove.mutate()
  }
  const place = streamOf(article.stream)
  const pictureCount = article.image_candidates?.length ?? 0

  return (
    <div>
      <ReviewBar
        article={article}
        queue={queue}
        backTo={place.review}
        pending={review.isPending}
        lockedReason={editing ? 'Save or cancel your text edits first.' : undefined}
        onLeave={(to) => void leave(to)}
        onReview={(action) => void decide(action)}
        sending={send.isPending}
        onSend={() => void sendToWordPress()}
      />

      <div className="mb-4 flex flex-wrap items-center gap-2 text-xs text-faint">
        {websiteSource && <WebsiteBadge href={websiteSource.url} />}
        {postSources.map((s) => <SocialBadge key={s.id} platform={platformOf(s.url)!} href={s.url} />)}
        <Tip tip={{ title: 'Written', description: `${new Date(article.created_at).toLocaleString()}${article.model_used ? `, by ${article.model_used} (prompt v${article.prompt_version})` : ''}.` }}>
          <span className="whitespace-nowrap">Written {ago(article.created_at)}</span>
        </Tip>
        <OpenedByButton id={article.id} draft={article.status === 'draft'} />
        {article.wordpress && (
          <span className="whitespace-nowrap">
            Sent to WordPress {ago(article.wordpress.sent_at)}
            {article.status === 'approved' && (
              <Tip disabled={send.isPending || editing} tip={{ title: 'Send again', description: 'For a new version: move the WordPress post to the Trash first. A post that is still there is never changed.', disabledReason: editing ? 'Save or cancel your text edits first.' : undefined }}>
                <button type="button" disabled={send.isPending || editing} onClick={() => void sendToWordPress()} className="ml-1.5 rounded px-1 py-1 font-medium text-muted underline underline-offset-2 hover:text-ink disabled:cursor-not-allowed disabled:opacity-50">
                  {send.isPending ? 'Sending…' : 'Send again'}
                </button>
              </Tip>
            )}
          </span>
        )}
        <Button
          size="sm"
          variant={googleOpen ? 'primary' : 'outline'}
          className="ml-auto"
          icon={<Search className="size-4" />}
          aria-expanded={googleOpen}
          tip={{ title: 'Top news from Google', description: "Opens a side window with Google's top results for this story. Search again with other words and add any page to the draft." }}
          onClick={() => setGoogleOpen(!googleOpen)}
        >
          Google top news
        </Button>
      </div>
      <GooglePanel article={article} open={googleOpen} onClose={() => setGoogleOpen(false)} onUpdated={refresh} />

      {/* The story, with the tools in one side panel (below the story on phones and small tablets). */}
      <div className={clsx('grid grid-cols-1 gap-6', !wide && 'lg:grid-cols-[minmax(0,1fr)_340px] xl:grid-cols-[minmax(0,1fr)_400px]')}>
        <div className="min-w-0 space-y-4">
          {/* What the editor sets for the story; readers don't see this part. */}
          <section aria-label="Story settings" className="rounded-2xl border border-line-soft bg-panel px-4 py-3">
            <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
              <div className="flex flex-wrap items-center gap-1">
                <StoryTypePicker value={article.story_type} onChange={(story_type) => save.mutate({ story_type })} />
                <TopicPicker value={article.category} onChange={(category) => save.mutate({ category })} />
                <Tip tip={{ title: 'Length', description: 'Words in the story body, not counting the headline, subheadline or the “How to get involved” box. Set a word range under Rewrite with AI.' }}>
                  <span className="ml-1 whitespace-nowrap text-xs text-muted">{wordsLabel(article.word_count)}</span>
                </Tip>
              </div>
              {!editing ? (
                <div className="flex flex-wrap items-center gap-2">
                  <span ref={setPictureSlot} className="contents" />
                  <Button
                    size="sm"
                    variant="outline"
                    className="max-lg:hidden"
                    icon={full ? <PanelRight className="size-4" /> : <Maximize2 className="size-4" />}
                    aria-pressed={full}
                    tip={full ? { title: 'Show the tools', description: 'Brings back Check, Pictures, Rewrite and Share beside the story.' } : { title: 'See the full page', description: "Hides the tools and shows the story at the site's full width, with the site's menu and latest news." }}
                    onClick={() => showFull(!full)}
                  >
                    {full ? 'Show tools' : 'Full page'}
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    icon={<Pencil className="size-3.5" />}
                    tip={{ title: 'Edit draft text', description: 'Change the headline, subheadline, story, summary, key points and tags yourself.' }}
                    onClick={startEditing}
                  >
                    Edit text
                  </Button>
                </div>
              ) : (
                <div className="flex items-center gap-2">
                  {dirty && <span className="hidden text-xs text-warning sm:inline">Unsaved changes</span>}
                  <Button
                    size="sm"
                    variant="ghost"
                    tip={{ title: 'Cancel editing', description: 'Leave edit mode (asks before discarding unsaved edits).' }}
                    onClick={async () => {
                      if (dirty && !(await confirm({ title: 'Discard your edits?', body: <p>Your changes to this draft haven't been saved.</p>, confirmLabel: 'Discard edits', cancelLabel: 'Keep editing', tone: 'danger' }))) return
                      setEditing(false)
                    }}
                  >
                    Cancel
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    loading={saveText.isPending}
                    disabled={!dirty || !draft.headline.trim() || !draft.body_md.trim()}
                    tip={{ title: 'Save text changes', description: 'Save edits and automatically re-score wording originality.' }}
                    disabledReason={!draft.headline.trim() || !draft.body_md.trim() ? 'Headline and body are required.' : !dirty ? 'No unsaved edits yet.' : undefined}
                    onClick={() => saveText.mutate(fromDraft(draft, article.body_md))}
                  >
                    Save changes
                  </Button>
                </div>
              )}
            </div>
            <P24CategoryPicker value={article.p24_categories ?? []} saving={save.isPending} onChange={(p24_categories) => save.mutate({ p24_categories })} />
          </section>

          {editing ? (
            <section aria-label="Edit the story" className="rounded-2xl border border-line-soft bg-panel p-5 sm:p-8">
              <div className="space-y-4">
                <Field label="Headline">
                  <Input value={draft.headline} onChange={(e) => setDraft({ ...draft, headline: e.target.value })} className="display h-auto py-2 text-2xl font-bold" maxLength={480} />
                </Field>
                <Field label="Subheadline">
                  <Input value={draft.dek} onChange={(e) => setDraft({ ...draft, dek: e.target.value })} placeholder="One sentence under the headline" />
                </Field>
                <Field label={`Body · ${wordCount(fromEditable(draft.body_md, article.body_md)).toLocaleString()} words`} hint={`Markdown: blank line between paragraphs, ## for subheads. ${storyPictures(article.body_md).length ? 'A [Picture 1: …] line is a picture: move the line to move it, delete the line to take it out. ' : ''}Saving re-checks the wording against the sources.`}>
                  <Textarea value={draft.body_md} onChange={(e) => setDraft({ ...draft, body_md: e.target.value })} rows={22} className="font-serif text-[1.0625rem]" />
                </Field>
                <Field label="Summary">
                  <Textarea value={draft.summary} onChange={(e) => setDraft({ ...draft, summary: e.target.value })} rows={3} placeholder="2–3 sentences" />
                </Field>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Key points" hint="One per line">
                    <Textarea value={draft.key_points} onChange={(e) => setDraft({ ...draft, key_points: e.target.value })} rows={5} />
                  </Field>
                  <Field label="Tags" hint="Comma-separated">
                    <Input value={draft.tags} onChange={(e) => setDraft({ ...draft, tags: e.target.value })} placeholder="congress, budget" />
                  </Field>
                </div>
              </div>
            </section>
          ) : (
            <>
              {article.image_url && <PictureRights article={article} onConfirmRights={() => void confirmRights(chosenImage(article), article.image_credit)} confirming={save.isPending} />}
              <SitePage article={article} full={full} picture={<SitePicture article={article} onMakeMain={makeMain} />}>
                <StoryBody article={article} toolbar={pictureSlot} onUpdated={refresh} onConfirmRights={(c) => void confirmRights(c)} onMakeMain={makeMain} />
              </SitePage>
            </>
          )}
        </div>

        {/* The panel's tabs stay mounted, so a typed note or a running search survives switching. */}
        <aside
          ref={panel}
          aria-label="Tools for this story"
          className={clsx('min-w-0 scroll-mt-32 lg:sticky lg:top-[7.75rem] lg:max-h-[calc(100dvh-8.5rem)] lg:self-start lg:overflow-y-auto lg:overscroll-contain', wide && 'lg:hidden')}
        >
          <DeskTabs tab={tab} onChange={chooseTab} pictures={pictureCount} open={article.status === 'draft' && needsOf(article) !== 'ready'} />
          <TabPanel id="check" tab={tab}>
            <BeforeApproving article={article} rechecking={recheck.isPending} onRecheck={() => recheck.mutate()} />
            <Checks article={article} inks={inks} onRecheck={() => recheck.mutate()} rechecking={recheck.isPending} />
            <section aria-label="Sources">
              <div className="mb-2 flex items-baseline justify-between">
                <BlockHeading>Sources · {article.sources.length}</BlockHeading>
                <span className="text-[0.6875rem] text-faint [@media(hover:none)]:hidden">hover one to see its claims</span>
              </div>
              <div className="space-y-3">
                {article.sources.map((s) => (
                  <SourceCard
                    key={s.id}
                    source={s}
                    ink={inks.get(s.id)!}
                    overlap={article.originality_detail?.per_source?.[String(s.id)]}
                    threshold={article.originality_detail?.threshold ?? DEFAULT_OVERLAP_THRESHOLD}
                    lit={hoverSource === s.id || claimSources.includes(s.id)}
                    dim={(hoverSource !== null && hoverSource !== s.id) || (hoverClaim !== null && !claimSources.includes(s.id))}
                    onHover={setHoverSource}
                  />
                ))}
              </div>
            </section>
            {/* For the editor: where the story and its facts come from. */}
            <section aria-label="Where the story comes from" className="rounded-2xl border border-line-soft bg-panel px-5 py-4">
              {!editing && article.dek && (
                <p className="mb-3 text-sm leading-snug">
                  <span className="text-muted">Subheadline (not shown on the story page): </span>
                  {article.dek}
                </p>
              )}
              <p className="text-sm text-muted">
                {article.sources.length > 0 && article.sources.every(isCard)
                  ? 'Based on Funding and Pitch competition cards checked by the newsroom.'
                  : article.sources.length > 0 && article.sources.every(isSubmitted)
                  ? 'Based on a transcript submitted to the newsroom.'
                  : `Based on reporting from ${[...new Set(article.sources.map((s) => s.source.name))].join(', ')}.`}
              </p>
              {article.fact_map && article.fact_map.length > 0 && (
                <div className="mt-4 border-t border-line-soft pt-4">
                  <h2 className="block-heading">Where each fact came from</h2>
                  <p className="mt-2 text-xs leading-relaxed text-faint">
                    The facts this draft states, each with coloured dots for the sources that back it (the colours match the source cards above).
                    Hover a claim to light up its sources. A hollow red dot means no source backs that claim: check it before you approve.
                  </p>
                  <ul className="-mx-3 mt-3 space-y-1">
                    {article.fact_map.map((c, i) => {
                      const lit = hoverClaim === i || (hoverSource !== null && c.source_ids.includes(hoverSource))
                      const dim = (hoverSource !== null && !c.source_ids.includes(hoverSource)) || (hoverClaim !== null && hoverClaim !== i)
                      return (
                        <li
                          key={i}
                          onMouseEnter={() => setHoverClaim(i)}
                          onMouseLeave={() => setHoverClaim(null)}
                          className={clsx('flex gap-3 rounded-lg px-3 py-2 text-sm transition-all duration-200', lit && 'bg-panel-2', dim && 'opacity-35')}
                        >
                          <span className="mt-1 flex shrink-0 gap-1">
                            {c.source_ids.length === 0 && (
                              <Tip tip={{ title: 'No source cited', description: 'This claim is not linked to any extracted source.' }}>
                                <span className="size-2.5 rounded-full border border-danger" />
                              </Tip>
                            )}
                            {c.source_ids.map((sid) => (
                              <span key={sid} className="size-2.5 rounded-full" style={{ background: inks.get(sid) ?? 'var(--c-faint)' }} />
                            ))}
                          </span>
                          <span className={clsx('leading-relaxed', lit ? 'text-ink' : 'text-muted')}>{c.claim}</span>
                        </li>
                      )
                    })}
                  </ul>
                </div>
              )}
            </section>
            <DatesAndLinks article={article} onUpdated={refresh} />
            <ResearchCard article={article} onUpdated={refresh} onOpenGoogle={() => setGoogleOpen(true)} />
            <Feedback article={article} onSave={(body) => save.mutate(body)} />
          </TabPanel>
          <TabPanel id="pictures" tab={tab}>
            <ImagePicker article={article} onPick={(c) => makeMain(asPicture(c))} onUpdated={refresh} />
          </TabPanel>
          <TabPanel id="rewrite" tab={tab}>
            <Regenerate article={article} onDone={refresh} editing={editing} onReopen={() => decide('reopen')} />
            <AiTools
              article={article}
              editing={editing}
              onUseHeadline={(h) => save.mutate({ headline: h.headline, ...(h.dek ? { dek: h.dek } : {}) })}
              onUseBody={(body_md) => saveText.mutate({ body_md })}
            />
            <ClaudeTools article={article} onUpdated={refresh} />
          </TabPanel>
          <TabPanel id="share" tab={tab}>
            <Card className="p-5">
              <BlockHeading>Copy or download</BlockHeading>
              <div className="-ml-2 mt-2 flex flex-wrap gap-1">
                <ExportButton id={article.id} format="md" />
                <PdfButton article={article} />
                <ExportButton id={article.id} format="json" />
              </div>
            </Card>
            <SocialPackCard articleId={article.id} headline={article.headline} />
            <Card className="p-5">
              <BlockHeading>Summary</BlockHeading>
              <p className="mt-2 text-sm leading-relaxed text-muted">{article.summary}</p>
              {article.key_points && article.key_points.length > 0 && (
                <ul className="mt-4 space-y-2">
                  {article.key_points.map((k, i) => (
                    <li key={i} className="flex gap-2.5 text-sm leading-snug">
                      <span className="mt-[7px] size-1.5 shrink-0 rounded-full bg-accent" />
                      {k}
                    </li>
                  ))}
                </ul>
              )}
              {article.tags && (
                <div className="mt-4 flex flex-wrap gap-1.5">{article.tags.map((t) => <Chip key={t}>#{t}</Chip>)}</div>
              )}
            </Card>
          </TabPanel>
          <div className="mt-4 pb-2 text-right">
            <Tip disabled={remove.isPending} tip={{ title: 'Delete draft', description: 'Delete this draft for good (you are asked first). The story stays in Stories.', disabledReason: 'Deleting draft…' }}>
              <button type="button" onClick={() => void askDelete()} disabled={remove.isPending} className="text-xs text-muted hover:text-danger disabled:opacity-50">{remove.isPending ? 'Deleting…' : 'Delete this draft'}</button>
            </Tip>
          </div>
        </aside>
      </div>
    </div>
  )
}

type MainPick = { url: string; credit: string; body_md?: string; old: StoryPicture | null }

const TAB_KEY = 'newsai.deskTab'
const FULL_KEY = 'newsai.review.fullPage'
const TABS: { key: DeskTab; label: string; desc: string }[] = [
  { key: 'check', label: 'Check', desc: 'What is open before you approve, the fact check, the sources, dates and links, and your notes.' },
  { key: 'pictures', label: 'Pictures', desc: 'Choose the main picture, drag one into the story, upload, or make a news card.' },
  { key: 'rewrite', label: 'Rewrite', desc: 'Have the AI write it again, suggest headlines, shorten or research more.' },
  { key: 'share', label: 'Share', desc: 'Copy, download, make social posts, and read the summary.' },
]
/** The tab stays the same from one story to the next in this browser tab. */
const loadTab = (): DeskTab => TABS.find((t) => t.key === sessionStorage.getItem(TAB_KEY))?.key ?? 'check'

function DeskTabs({ tab, onChange, pictures, open }: { tab: DeskTab; onChange: (t: DeskTab) => void; pictures: number; open: boolean }) {
  const move = (e: React.KeyboardEvent, i: number) => {
    const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    e.preventDefault()
    const next = TABS[(i + step + TABS.length) % TABS.length].key
    onChange(next)
    document.getElementById(`tab-${next}`)?.focus()
  }
  return (
    <div className="sticky top-0 z-10 bg-canvas pb-3 max-lg:static">
      <div role="tablist" aria-label="Tools" className="grid grid-cols-4 gap-1 rounded-xl border border-line-soft bg-panel p-1">
        {TABS.map((t, i) => (
          <Tip key={t.key} tip={{ title: t.label, description: t.desc }} block>
            <button
              type="button"
              role="tab"
              id={`tab-${t.key}`}
              aria-selected={tab === t.key}
              aria-controls={`panel-${t.key}`}
              tabIndex={tab === t.key ? 0 : -1}
              onClick={() => onChange(t.key)}
              onKeyDown={(e) => move(e, i)}
              className={clsx('flex h-9 w-full items-center justify-center gap-1.5 rounded-lg text-[0.8125rem] transition-colors', tab === t.key ? 'bg-panel-2 font-medium text-ink' : 'text-muted hover:text-ink')}
            >
              {t.label}
              {t.key === 'check' && open && <span className="size-1.5 rounded-full bg-warning" aria-label="something is open" />}
              {t.key === 'pictures' && pictures > 0 && <span className="text-xs tabular-nums text-muted">{pictures}</span>}
            </button>
          </Tip>
        ))}
      </div>
    </div>
  )
}

function TabPanel({ id, tab, children }: { id: DeskTab; tab: DeskTab; children: ReactNode }) {
  return (
    <div role="tabpanel" id={`panel-${id}`} aria-labelledby={`tab-${id}`} hidden={tab !== id} className={clsx(tab === id && 'space-y-4')}>
      {children}
    </div>
  )
}

/** What is still open on this draft, in plain words, each with the button that settles it. */
function BeforeApproving({ article, rechecking, onRecheck }: { article: ArticleDetail; rechecking: boolean; onRecheck: () => void }) {
  if (article.status !== 'draft' && article.status !== 'approved') return null
  const risks = reviewRisks(article)
  const fc = article.fact_check
  const items: { key: string; text: string; action?: ReactNode }[] = risks.map((r) => ({ key: r, text: RISK_TEXT[r] }))
  if (!fc?.stale && fc?.verdict === 'warn') items.push({ key: 'warn', text: 'The fact check found minor issues. They are listed below.' })
  if (!fc || fc.verdict === 'unknown') items.push({ key: 'unknown', text: "The fact check hasn't run on this draft." })
  if (fc?.background?.length) items.push({ key: 'background', text: `${fc.background.length === 1 ? 'One sentence is' : `${fc.background.length} sentences are`} general background from the AI, not from a source. Check ${fc.background.length === 1 ? 'it' : 'them'} below.` })
  const main = chosenImage(article)
  for (const it of items) {
    if (it.key === 'image_rights_unconfirmed') {
      it.text = `${main && needsRights(main) ? `The main picture belongs to ${ownerOf(main)}` : 'A picture inside the story belongs to someone else'}. Confirm the rights above the story, or choose another.`
      it.action = <Button size="sm" variant="outline" tip={{ title: 'Choose another picture', description: 'Opens the Pictures tab.' }} onClick={() => openDeskTab('pictures')}>See other pictures</Button>
    }
    if (it.key === 'fact_check_stale' || it.key === 'unknown')
      it.action = <Button size="sm" variant="outline" loading={rechecking} tip={{ title: 'Run the checks', description: 'Checks the wording and the facts of the saved text.', effect: 'ai' }} onClick={onRecheck}>Run the checks</Button>
    if (it.key === 'too_close_to_source')
      it.action = <Button size="sm" variant="outline" tip={{ title: 'Rewrite', description: 'Opens the Rewrite tab.' }} onClick={() => openDeskTab('rewrite')}>Go to Rewrite</Button>
  }
  if (!items.length)
    return (
      <div className="flex items-start gap-2.5 rounded-2xl border border-success/30 bg-success/10 p-4 text-sm">
        <ShieldCheck className="mt-0.5 size-4 shrink-0 text-success" />
        <p><span className="font-medium text-ink">Nothing is open.</span> <span className="text-muted">The automatic checks passed. Read the story, then approve it.</span></p>
      </div>
    )
  return (
    <section aria-label="Before you approve" className="rounded-2xl border border-warning/30 bg-warning/[0.06] p-4">
      <h2 className="block-heading">Before you approve</h2>
      <ul className="mt-2 divide-y divide-warning/15">
        {items.map((it) => (
          <li key={it.key} className="py-2.5 text-sm leading-relaxed text-muted last:pb-0">
            {it.text}
            {it.action && <div className="mt-2 flex flex-wrap gap-2">{it.action}</div>}
          </li>
        ))}
      </ul>
    </section>
  )
}

/** The article's topic, shown as an accent label that opens a topic list. */
function StoryTypePicker({ value, onChange }: { value: StoryType; onChange: (v: StoryType) => void }) {
  const m = storyTypeMeta(value)
  return (
    <Tip tip={{ title: 'Change type', description: `${m.desc} Pick News, Event, Funding or Pitch competition: it sets the badge and the Potomac24 News Review filter.` }}>
      <label className={clsx('relative inline-flex cursor-pointer items-center gap-1 rounded-md border px-1.5 py-0.5 text-[0.6875rem] font-semibold', m.chip)}>
        <m.icon className="size-3" strokeWidth={2.25} />
        {m.label}
        <ChevronDown className="size-3" />
        <select aria-label="Type" value={value} onChange={(e) => onChange(e.target.value as StoryType)} className="absolute inset-0 cursor-pointer opacity-0">
          {STORY_TYPES.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
        </select>
      </label>
    </Tip>
  )
}

/** When the source was published: the date (and time, when the source gave one), or when we found it. */
function SourceDate({ source }: { source: RawArticleDetail }) {
  const pub = source.published_at
  const exact = pub
    ? isDateOnly(pub)
      ? easternDate(pub)
      : new Date(pub).toLocaleString('en-US', { timeZone: 'America/New_York', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) + ' ET'
    : null
  return (
    <Tip
      tip={
        pub
          ? { title: 'Source published', description: `${new Date(pub).toLocaleString()}${isDateOnly(pub) ? ' (the source gave the date, no time)' : ''} · ${ago(pub)}` }
          : { title: 'No publish date', description: `The source didn't say when it was published. NewsAI read it ${ago(source.fetched_at)}.` }
      }
    >
      <span className="ml-auto whitespace-nowrap font-condensed text-[0.6875rem] text-faint">{exact ?? `read ${ago(source.fetched_at)}`}</span>
    </Tip>
  )
}

/**
 * Dates and links: the deadline and event day, how to apply or register, each source page with its publish date,
 * and every link found in the source pages.
 */
function DatesAndLinks({ article, onUpdated }: { article: ArticleDetail; onUpdated: (d: ArticleDetail) => void }) {
  const [showAll, setShowAll] = useState(false)
  const pages = article.sources.filter((s) => s.url.startsWith('http'))
  const seen = new Set<string>()
  const actions: SourceLink[] = []
  const official: SourceLink[] = []
  for (const s of article.sources)
    for (const l of s.links ?? []) {
      if (seen.has(l.url)) continue
      seen.add(l.url)
      if (ACTION_LINK_KINDS.includes(l.kind)) actions.push(l)
      else if (l.kind === 'source') official.push(l)
    }
  const other = article.sources
    .map((s) => ({ s, links: (s.links ?? []).filter((l) => l.kind === 'link') }))
    .filter((g) => g.links.length > 0)
  const otherCount = other.reduce((n, g) => n + g.links.length, 0)
  const unread = pages.some((s) => s.links == null && !platformOf(s.url))
  const find = useMutation({
    mutationFn: () => api.findLinks(article.id),
    onSuccess: (d) => {
      onUpdated(d)
      const n = d.sources.reduce((k, s) => k + (s.links?.length ?? 0), 0)
      toast.success(n ? `Found ${n} link${n === 1 ? '' : 's'}` : 'No links found in the source pages')
    },
    onError: (e: Error) => toast.error("Links weren't read", { description: e.message }),
  })
  const hasBox = article.body_md.includes(`> **${ACTION_BOX_TITLE}**`)
  const published = article.status === 'published'
  const box = useMutation({
    mutationFn: () => api.putActionBox(article.id),
    onSuccess: (d) => {
      onUpdated(d)
      toast.success(hasBox ? 'Link box updated' : 'Links added to the story', {
        description: `“${ACTION_BOX_TITLE}” is at the end of the story. Edit the text to change or remove it.`,
      })
    },
    onError: (e: Error) => toast.error("The links weren't added", { description: e.message }),
  })
  // Links of older social post sources are read from the post's text when the box is made.
  const canBox = actions.length > 0 || unread || article.sources.some((s) => s.links == null && platformOf(s.url))
  if (!article.key_dates.length && !pages.length && !actions.length && !official.length) return null
  return (
    <section className="rounded-2xl border border-line-soft bg-panel p-4" aria-label="Dates and links">
      <div className="mb-3 flex items-center justify-between gap-2">
        <BlockHeading>Dates & links</BlockHeading>
        <StoryTypeBadge type={article.story_type} />
      </div>
      {article.key_dates.length > 0 && (
        <ul className="mb-3 space-y-1 text-xs">
          {article.key_dates.map((d, i) => (
            <li key={i}>
              <KeyDateChip d={d} />
              {article.key_dates.some((x) => x.what !== d.what) && <span className="ml-1 text-faint">· {d.what}</span>}
            </li>
          ))}
        </ul>
      )}
      {(actions.length > 0 || official.length > 0) && (
        <div className="mb-3 flex flex-wrap gap-1.5">
          {actions.map((l) => <ActionLinkButton key={l.url} link={l} size="md" />)}
          {official.map((l) => <ActionLinkButton key={l.url} link={l} size="md" />)}
        </div>
      )}
      {canBox && (
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant={hasBox ? 'ghost' : 'primary'}
            icon={<HandHeart className="size-3.5" />}
            loading={box.isPending}
            disabled={published}
            disabledReason={published ? 'This story is published. Move it back to review to change its text.' : undefined}
            onClick={() => box.mutate()}
            tip={{
              title: hasBox ? 'Update the link box' : 'Add these links to the story',
              description: `Puts a highlighted “${ACTION_BOX_TITLE}” box at the end of the story with the apply, register, donate, volunteer and survey links from the sources. ${hasBox ? 'The box is rebuilt from the latest links.' : ''} No AI is used.`,
            }}
          >
            {hasBox ? 'Update link box' : 'Add links to story'}
          </Button>
          {hasBox && <span className="inline-flex items-center gap-1 text-xs text-success"><Check className="size-3.5" /> In the story</span>}
        </div>
      )}
      {pages.length > 0 && (
        <ul className="space-y-1.5 text-xs">
          {pages.map((s) => (
            <li key={s.id} className="flex items-start gap-2">
              {platformOf(s.url) ? <SocialMark platform={platformOf(s.url)!} className="mt-px" /> : <ExternalLink className="mt-0.5 size-3 shrink-0 text-faint" />}
              <span className="min-w-0 flex-1">
                <a href={s.url} target="_blank" rel="noreferrer" className="line-clamp-2 hover:text-accent">{s.title}</a>
                <span className="mt-0.5 flex gap-2 font-condensed text-[0.6875rem] text-faint">
                  <span className="truncate">{s.source.name} · {host(s.url)}</span>
                  <SourceDate source={s} />
                </span>
              </span>
            </li>
          ))}
        </ul>
      )}
      {otherCount > 0 && (
        <div className="mt-3 border-t border-line-soft pt-2">
          <button type="button" onClick={() => setShowAll(!showAll)} className="flex w-full items-center justify-between text-xs text-muted hover:text-ink">
            <span className="inline-flex items-center gap-1"><Link2 className="size-3.5" /> All links in the sources · {otherCount}</span>
            <ChevronDown className={clsx('size-3.5 transition-transform', showAll && 'rotate-180')} />
          </button>
          {showAll && (
            <div className="mt-2 space-y-2">
              {other.map(({ s, links }) => (
                <div key={s.id}>
                  {other.length > 1 && <p className="mb-1 font-condensed text-[0.6875rem] text-faint">{s.source.name}</p>}
                  <ul className="space-y-1 text-xs">
                    {links.map((l) => (
                      <li key={l.url} className="min-w-0">
                        <a href={l.url} target="_blank" rel="noreferrer" title={l.url} className="block truncate hover:text-accent">
                          {l.text || host(l.url)} <span className="text-faint">· {host(l.url)}</span>
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
      {unread && (
        <Button
          size="sm"
          variant="ghost"
          className="mt-3"
          icon={<Search className="size-3.5" />}
          loading={find.isPending}
          onClick={() => find.mutate()}
          tip={{ title: 'Find links in the source pages', description: 'This draft was written before links were kept. Read its source pages again to list apply / register links and every link in them. No AI is used.' }}
        >
          Find links
        </Button>
      )}
    </section>
  )
}

function TopicPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const Icon = categoryMeta(value).icon
  return (
    <Tip tip={{ title: 'Change topic', description: 'Reassign this story to a different news category.' }}>
      <label className="relative inline-flex cursor-pointer items-center gap-1.5 rounded-md px-1.5 py-1 font-condensed text-xs uppercase tracking-wide text-accent hover:bg-accent/10">
        <Icon className="size-3.5" />
        {value}
        <ChevronDown className="size-3" />
        <select
          aria-label="Topic"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="absolute inset-0 cursor-pointer opacity-0"
        >
          {CATEGORY_NAMES.map((c) => <option key={c}>{c}</option>)}
        </select>
      </label>
    </Tip>
  )
}

/** The potomac24.com categories the story will be filed under: chips to remove, a dropdown to add (max 3). */
function P24CategoryPicker({ value, saving, onChange }: { value: string[]; saving: boolean; onChange: (v: string[]) => void }) {
  const cats = useQuery({ queryKey: ['p24-categories'], queryFn: api.p24Categories, staleTime: 10 * 60_000 })
  const list = cats.data?.categories ?? []
  const parents = [...new Set(list.map((c) => c.parent ?? c.name))]
  const full = value.length >= 3
  return (
    <div className="mt-3 flex flex-wrap items-center gap-1.5">
      <Tip tip={{ title: 'potomac24.com categories', description: 'Where the story is filed on the site. The first is the main section. Up to three.' }}>
        <span className="mr-1 font-condensed text-xs uppercase tracking-wide text-faint">Filed under</span>
      </Tip>
      {value.length === 0 && <span className="text-xs text-faint">No category yet</span>}
      {value.map((c, i) => (
        <span key={c} className={clsx('inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs', i === 0 ? 'bg-accent/15 text-accent' : 'bg-panel-2 text-muted')}>
          {c}
          <button
            aria-label={`Remove ${c}`}
            disabled={saving}
            onClick={() => onChange(value.filter((x) => x !== c))}
            className="rounded p-0.5 hover:bg-canvas/60 disabled:opacity-50"
          >
            <X className="size-3" />
          </button>
        </span>
      ))}
      <Tip
        tip={{
          title: 'Add a category',
          description: full ? 'Up to three categories. Remove one to add another.' : cats.isError ? "The list didn't load. Reload the page to try again." : 'Pick a potomac24.com category.',
        }}
      >
        <label className={clsx('relative inline-flex items-center gap-1 rounded-md border border-dashed border-line px-2 py-0.5 text-xs text-muted', !full && 'cursor-pointer hover:border-faint hover:text-ink', full && 'opacity-50')}>
          + Add <ChevronDown className="size-3" />
          <select
            aria-label="Add a potomac24.com category"
            value=""
            disabled={full || saving || list.length === 0}
            onChange={(e) => e.target.value && onChange([...value, e.target.value])}
            className="absolute inset-0 cursor-pointer opacity-0 disabled:cursor-not-allowed"
          >
            <option value="">Choose a category…</option>
            {parents.map((p) => {
              const kids = list.filter((c) => c.parent === p)
              const top = list.find((c) => c.name === p && !c.parent)
              return (
                <optgroup key={p} label={p}>
                  {top && <option value={top.name} disabled={value.includes(top.name)}>{top.name}</option>}
                  {kids.map((c) => <option key={c.id} value={c.name} disabled={value.includes(c.name)}>{c.name}</option>)}
                </optgroup>
              )
            })}
          </select>
        </label>
      </Tip>
      {cats.data?.origin === 'snapshot' && (
        <span className="text-[0.6875rem] text-faint">(built-in list: potomac24.com couldn't be reached)</span>
      )}
    </div>
  )
}

function SourceCard({
  source,
  ink,
  overlap,
  threshold,
  lit,
  dim,
  onHover,
}: {
  source: RawArticleDetail
  ink: string
  overlap?: { overlap: number; copied_runs: string[] }
  threshold: number
  lit: boolean
  dim: boolean
  onHover: (id: number | null) => void
}) {
  const [open, setOpen] = useState(false)
  const facts = source.facts?.facts ?? []
  const platform = platformOf(source.url)
  return (
    <div
      onMouseEnter={() => onHover(source.id)}
      onMouseLeave={() => onHover(null)}
      className={clsx('rounded-xl border bg-panel transition-all duration-200', dim && 'opacity-40')}
      style={{ borderColor: lit ? ink : 'var(--color-line-soft)', boxShadow: lit ? `0 0 0 1px ${ink}, 0 10px 30px -12px ${alpha(ink, 0.5)}` : undefined }}
    >
      <div className="p-4">
        <div className="flex items-center gap-2">
          {platform ? <SocialMark platform={platform} /> : <span className="size-2.5 rounded-full" style={{ background: ink }} />}
          <span className="text-[0.8125rem] font-semibold" style={{ color: ink }}>{source.source.name}</span>
          <SourceDate source={source} />
        </div>
        {isSubmitted(source) ? (
          <p className="mt-2 text-sm leading-snug">{source.title}</p>
        ) : (
          <a href={source.url} target="_blank" rel="noreferrer" className="group mt-2 block text-sm leading-snug hover:text-accent">
            {source.title}
            <ExternalLink className="ml-1 inline size-3 opacity-50 group-hover:opacity-100" />
          </a>
        )}
        <div className="mt-2 flex items-center justify-between font-condensed text-[0.6875rem] text-faint">
          <span>
            {isCard(source)
              ? source.author ? `card · ${source.author}` : 'Funding / Pitch card'
              : claudeNote(source) ? `${claudeNote(source)} · see the Claude card`
              : isSubmitted(source) ? (source.author ? `transcript · ${source.author}` : 'submitted transcript') : platform ? `${PLATFORM_LABEL[platform]} post` : host(source.url)}
          </span>
          {overlap && (
            <span className={clsx(overlap.overlap > threshold ? 'text-danger' : overlap.overlap > threshold / 2 ? 'text-warning' : 'text-success')}>
              {pct(overlap.overlap)} wording overlap
            </span>
          )}
        </div>
      </div>
      <Tip
        tip={{
          title: open ? 'Hide fact sheet' : 'Inspect fact sheet',
          description: `View ${facts.length} extracted facts, quotes, and wording overlap for ${source.source.name}.`,
        }}
      >
        <button
          onClick={() => setOpen(!open)}
          className="flex w-full items-center justify-between border-t border-line-soft px-4 py-2 text-xs text-muted hover:text-ink"
        >
          Fact sheet · {facts.length} facts
          <ChevronDown className={clsx('size-3.5 transition-transform', open && 'rotate-180')} />
        </button>
      </Tip>
      {open && (
        <div className="space-y-3 border-t border-line-soft px-4 py-3 text-xs leading-relaxed text-muted">
          <ul className="space-y-1.5">
            {facts.map((f, i) => <li key={i} className="flex gap-2"><span style={{ color: ink }}>›</span>{f}</li>)}
          </ul>
          {source.facts?.quotes && source.facts.quotes.length > 0 && (
            <div className="space-y-1.5">
              {source.facts.quotes.map((q, i) => (
                <p key={i} className="border-l-2 pl-2 italic" style={{ borderColor: ink }}>“{q.text}” — {q.speaker}</p>
              ))}
            </div>
          )}
          {overlap && overlap.copied_runs.length > 0 && (
            <div>
              <p className="font-medium text-danger">Wording shared with this source:</p>
              {overlap.copied_runs.map((r, i) => <p key={i} className="mt-1 rounded bg-danger/10 px-2 py-1 font-condensed text-[0.6875rem] text-danger">…{r}…</p>)}
            </div>
          )}
          <details className="text-faint">
            <summary className="cursor-pointer hover:text-muted">Original text excerpt</summary>
            <p className="mt-2 whitespace-pre-line">{(source.text ?? source.feed_summary ?? '').slice(0, 1200)}…</p>
          </details>
        </div>
      )}
    </div>
  )
}

/** Stays in view while reading: back to the list, previous and next draft, what is open, and the decision. */
function ReviewBar({
  article,
  queue,
  backTo,
  pending,
  lockedReason,
  onLeave,
  onReview,
  sending,
  onSend,
}: {
  article: ArticleDetail
  queue: ReturnType<typeof useReviewQueue>
  backTo: string
  pending: boolean
  /** Set while something (e.g. unsaved text edits) must be finished before deciding. */
  lockedReason?: string
  onLeave: (to: string) => void
  onReview: (a: ReviewAction) => void
  sending: boolean
  onSend: () => void
}) {
  const locked = Boolean(lockedReason)
  const needs = NEEDS[needsOf(article)]
  const step = (to: number | null, label: string, icon: ReactNode, none: string) => (
    <Tip disabled={!to} tip={{ title: label, description: 'In the order of the list you came from.', disabledReason: to ? undefined : none }}>
      <button
        type="button"
        aria-label={label}
        disabled={!to}
        onClick={() => to && onLeave(`/review/${to}`)}
        className="grid size-9 place-items-center rounded-lg text-muted hover:bg-panel-2 hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
      >
        {icon}
      </button>
    </Tip>
  )
  return (
    <div className="sticky top-14 z-20 -mx-4 -mt-8 mb-4 flex flex-wrap items-center gap-1 border-b border-line-soft bg-canvas/95 px-4 py-2.5 backdrop-blur sm:-mx-8 sm:gap-2 sm:px-8">
      <Tip tip={{ title: `Back to ${backTo}`, description: 'The list as you left it: same tab, dates and filters.' }}>
        <a
          href={queue.url}
          onClick={(e) => {
            if (e.ctrlKey || e.metaKey || e.shiftKey) return
            e.preventDefault()
            onLeave(queue.url)
          }}
          aria-label={`Back to ${backTo}`}
          className="inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-lg px-2 font-condensed text-sm font-semibold text-muted hover:bg-panel-2 hover:text-ink"
        >
          <ArrowLeft className="size-4" /> <span className="hidden md:inline">{backTo}</span>
        </a>
      </Tip>
      <div className="flex items-center">
        {step(queue.prev, 'Previous draft', <ChevronLeft className="size-5" />, 'This is the first one on the list.')}
        {queue.position > 0 && <span className="hidden text-xs tabular-nums text-muted sm:inline">{queue.position} of {queue.total}</span>}
        {step(queue.next, 'Next draft', <ChevronRight className="size-5" />, 'This is the last one on the list.')}
      </div>
      {article.status !== 'draft' && <StatusPill status={article.status} />}
      <div className="ml-auto flex flex-wrap items-center justify-end gap-2">
        {article.status === 'draft' && (
          <Tip tip={{ title: needs.label, description: `${needs.desc} Press to see the checks.` }}>
            <button type="button" onClick={() => openDeskTab('check')} aria-label={`${needs.label}: see the checks`} className={clsx('inline-flex h-9 items-center gap-1.5 rounded-lg border px-2.5 font-condensed text-sm font-semibold', needs.tone)}>
              <needs.icon className="size-4" /> <span className="hidden sm:inline">{needs.label}</span>
            </button>
          </Tip>
        )}
        {article.status === 'draft' && (
          <>
            <Button
              variant="danger"
              className="h-9 px-3"
              disabled={pending || locked}
              tip={{ title: 'Reject draft', description: 'Moves it to Rejected and opens the next draft. You can undo it.' }}
              disabledReason={lockedReason}
              onClick={() => onReview('reject')}
            >
              Reject
            </Button>
            <Button
              variant="success"
              className="h-9 px-3 sm:px-4"
              loading={pending}
              disabled={locked}
              tip={{ title: 'Approve draft', description: 'Ready to publish. Opens the next draft; you can undo it. Asks first when something is still open.' }}
              disabledReason={lockedReason}
              icon={<Check className="size-4 max-sm:hidden" />}
              onClick={() => onReview('approve')}
            >
              Approve
            </Button>
          </>
        )}
        {article.status !== 'draft' && (
          <Button
            variant="outline"
            className="h-9 px-3"
            disabled={pending || locked || sending}
            tip={{ title: 'Move back to review', description: 'Return to Draft status so you can edit or rewrite with AI.' }}
            disabledReason={lockedReason}
            onClick={() => onReview('reopen')}
          >
            <span className="sm:hidden">Reopen</span><span className="hidden sm:inline">Move back to review</span>
          </Button>
        )}
        {article.status !== 'draft' && <WordPressButton article={article} sending={sending} blockedReason={lockedReason ?? (pending ? 'Wait for the status to change.' : undefined)} onSend={onSend} />}
        {article.status === 'approved' && (
          <Button
            variant="outline"
            className="h-9 px-3"
            loading={pending}
            disabled={locked || sending}
            tip={{ title: 'Mark as published', description: 'Record that this story has gone live.' }}
            disabledReason={lockedReason}
            onClick={() => onReview('publish')}
          >
            <span className="sm:hidden">Published</span><span className="hidden sm:inline">Mark as published</span>
          </Button>
        )}
      </div>
    </div>
  )
}

/** Not sent yet: send the story to potomac24.com as a draft. Sent: open that draft. */
function WordPressButton({ article, sending, blockedReason, onSend }: { article: ArticleDetail; sending: boolean; blockedReason?: string; onSend: () => void }) {
  const config = useQuery({ queryKey: ['config'], queryFn: api.config, staleTime: 5 * 60_000 })
  if (article.wordpress)
    return (
      <Tip tip={{ title: 'Open in WordPress', description: 'Check the draft there and press Publish. You need to be signed in to WordPress.' }}>
        <a
          href={article.wordpress.edit_url}
          target="_blank"
          rel="noreferrer"
          className="inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-lg border border-success/30 bg-success/10 px-3 font-condensed text-sm font-semibold text-success hover:bg-success/15"
        >
          <ExternalLink className="size-4" /> <span className="sm:hidden">WordPress</span><span className="hidden sm:inline">Open in WordPress</span>
        </a>
      </Tip>
    )
  if (article.status !== 'approved') return null
  const why = blockedReason ?? (config.data && !config.data.keys.wordpress ? 'WordPress isn’t connected yet. An admin has to add the key on the server.' : undefined)
  return (
    <Button
      variant="primary"
      className="h-9 px-3"
      loading={sending}
      disabled={Boolean(why)}
      disabledReason={why}
      icon={<Send className="size-4 max-sm:hidden" />}
      tip={{ title: 'Send to WordPress', description: 'Saves the story and its pictures as a draft on potomac24.com, under Posts > News AI Post. It is not published.' }}
      onClick={onSend}
    >
      <span className="sm:hidden">WordPress</span><span className="hidden sm:inline">Send to WordPress</span>
    </Button>
  )
}

function PdfButton({ article }: { article: ArticleDetail }) {
  const [busy, setBusy] = useState(false)
  return (
    <Button
      size="sm"
      variant="ghost"
      loading={busy}
      icon={<FileText className="size-3.5" />}
      tip={{ title: 'Export PDF', description: 'Download this article as a PDF. Saved edits are included; unsaved edits are not.' }}
      onClick={async () => {
        setBusy(true)
        try {
          const blob = await api.exportArticlePdf(article.id)
          const url = URL.createObjectURL(blob)
          const a = Object.assign(document.createElement('a'), { href: url, download: `${article.slug || 'article'}-${article.id}.pdf` })
          a.click()
          setTimeout(() => URL.revokeObjectURL(url), 1000)
          toast.success('PDF downloaded')
        } catch (e) {
          toast.error("The PDF wasn't created", { description: (e as Error).message })
        } finally {
          setBusy(false)
        }
      }}
    >
      PDF
    </Button>
  )
}

function ExportButton({ id, format }: { id: number; format: 'md' | 'json' }) {
  return (
    <Button
      size="sm"
      variant="ghost"
      icon={format === 'md' ? <Copy className="size-3.5" /> : <FileDown className="size-3.5" />}
      tip={
        format === 'md'
          ? { title: 'Copy Markdown', description: 'Copy the formatted headline and article body to your clipboard.' }
          : { title: 'Download JSON', description: 'Export the full structured article payload and metadata as JSON.' }
      }
      onClick={async () => {
        try {
          const text = await api.exportArticle(id, format)
          if (format === 'md') {
            await navigator.clipboard.writeText(text)
            toast.success('Markdown copied to clipboard')
          } else {
            const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }))
            const a = Object.assign(document.createElement('a'), { href: url, download: `article-${id}.json` })
            a.click()
            URL.revokeObjectURL(url)
          }
        } catch (e) {
          toast.error('Export failed', { description: (e as Error).message })
        }
      }}
    >
      {format === 'md' ? 'Copy Markdown' : 'JSON'}
    </Button>
  )
}

function Regenerate({
  article,
  onDone,
  editing,
  onReopen,
}: {
  article: ArticleDetail
  onDone: (d: ArticleDetail) => void
  editing: boolean
  onReopen: () => void
}) {
  const [tone, setTone] = useState('neutral')
  const [note, setNote] = useState('')
  const [prefs, setPrefs] = useState<RewritePrefs>(loadRewritePrefs)
  const update = (p: Partial<RewritePrefs>) =>
    setPrefs((cur) => {
      const next = { ...cur, ...p }
      saveRewritePrefs(next)
      return next
    })
  const problem = rangeProblem(prefs.min, prefs.max)
  const ranged = prefs.min !== null || prefs.max !== null
  const asked = prefs.min !== null && prefs.max !== null ? `${prefs.min}–${prefs.max}` : prefs.min !== null ? `at least ${prefs.min}` : prefs.max !== null ? `at most ${prefs.max}` : ''
  const seconds = useSeconds()
  const regen = useMutation({
    mutationFn: () => {
      seconds.start()
      return api.regenerate(article.id, { tone, note: note || undefined, min_words: prefs.min, max_words: prefs.max, use_web: prefs.useWeb })
    },
    onSuccess: (d) => {
      onDone(d)
      const n = d.word_count
      const short = prefs.min !== null && n < prefs.min * 0.9
      const long = prefs.max !== null && n > prefs.max * 1.1
      const bg = d.fact_check?.background?.length ?? 0
      const background = bg > 0 ? ` Includes ${bg} sentence${bg === 1 ? '' : 's'} of general background to check (listed under the fact check).` : ''
      const length = (ranged
        ? ` ${n.toLocaleString()} words (you asked ${asked}).${short ? ' Shorter than asked: rewrite again, or read the web first for more sources.' : long ? ' A bit long: use Shorter under AI tools, or rewrite again.' : ''}`
        : ` ${n.toLocaleString()} words.`) + background
      const web = prefs.useWeb ? d.fact_check?.web_rewrite : undefined
      if (web && web.added.length > 0) {
        const outlets = [...new Set(web.added.map((x) => x.outlet))].join(', ')
        toast.success(`Rewritten with ${web.added.length} more ${web.added.length === 1 ? 'page' : 'pages'} from the web`, {
          description: `Added to the sources: ${outlets}.${length}`,
        })
      } else if (web) {
        const failed = Object.keys(web.errors).length
        toast.info('Rewritten from the existing sources', {
          description: `${web.opened ? `No other page clearly told the same story (${web.opened} opened).` : 'The web search found no other pages.'}${failed ? ` ${failed} search${failed === 1 ? '' : 'es'} failed.` : ''} See Research for what was found.${length}`,
        })
      } else {
        toast.success('Draft rewritten', { description: `${d.headline}.${length}` })
      }
    },
    onError: (e: Error) => toast.error("Draft wasn't rewritten", { description: e.message }),
    onSettled: () => seconds.stop(),
  })
  const signedOff = article.status === 'approved' || article.status === 'published'
  const preset = LENGTH_PRESETS.find((p) => p.min === prefs.min && p.max === prefs.max)
  const num = (v: string) => (v.trim() === '' ? null : Math.round(Number(v)) || null)
  return (
    <Card className="scroll-mt-24 p-5">
      <BlockHeading>Rewrite with AI</BlockHeading>
      {signedOff ? (
        <div className="mt-3 space-y-3">
          <p className="text-sm text-muted">
            This article is {article.status}. Rewriting replaces its text, so move it back to review first.
          </p>
          <Button
            variant="outline"
            size="sm"
            className="w-full"
            tip={{ title: 'Move back to review', description: 'Return to Draft status so AI rewriting is unlocked.' }}
            onClick={onReopen}
          >
            Move back to review
          </Button>
        </div>
      ) : (
        <div className="mt-3 space-y-3">
          <Select
            value={tone}
            onChange={(e) => setTone(e.target.value)}
            aria-label="Style"
            disabled={regen.isPending}
            tip={{ title: 'Writing style', description: 'Choose the format for the rewritten draft. A word range below replaces the length of Brief and Detailed.' }}
          >
            <option value="neutral">Neutral news story</option>
            <option value="explanatory">Explainer (why it matters)</option>
            <option value="brief">Brief{ranged ? '' : ' (250–350 words)'}</option>
            <option value="detailed">Detailed{ranged ? ' (with subheads)' : ' (900–1,000 words)'}</option>
          </Select>

          <fieldset disabled={regen.isPending} className="space-y-2">
            <div className="flex items-baseline justify-between gap-2">
              <legend className="text-[0.8125rem] font-medium text-muted">Length</legend>
              <span className="text-xs text-faint">Now {article.word_count.toLocaleString()} words</span>
            </div>
            <div className="flex flex-wrap gap-1" role="radiogroup" aria-label="Length presets">
              {LENGTH_PRESETS.map((p) => (
                <button
                  key={p.label}
                  type="button"
                  role="radio"
                  aria-checked={preset === p}
                  onClick={() => update({ min: p.min, max: p.max })}
                  className={clsx(
                    'rounded-pill border px-2.5 py-0.5 text-xs transition-colors',
                    preset === p ? 'border-accent bg-accent/10 text-ink' : 'border-line text-muted hover:text-ink',
                  )}
                >
                  {p.label}
                  {p.min !== null && <span className="text-faint"> {p.min}–{p.max}</span>}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-2 text-sm text-muted">
              <span>From</span>
              <Input
                type="number"
                inputMode="numeric"
                min={MIN_WORDS}
                max={MAX_WORDS}
                step={50}
                value={prefs.min ?? ''}
                onChange={(e) => update({ min: num(e.target.value) })}
                placeholder="any"
                aria-label="Fewest words"
                className="h-8 w-20 text-center"
              />
              <span>to</span>
              <Input
                type="number"
                inputMode="numeric"
                min={MIN_WORDS}
                max={MAX_WORDS}
                step={50}
                value={prefs.max ?? ''}
                onChange={(e) => update({ max: num(e.target.value) })}
                placeholder="any"
                aria-label="Most words"
                className="h-8 w-20 text-center"
              />
              <span>words</span>
            </div>
            {problem ? (
              <p className="text-xs text-danger">{problem}</p>
            ) : ranged ? (
              <p className="text-xs text-faint">
                When the sources run out, the AI adds general background (what the organization does, its field) to reach this length. You'll find those sentences
                under the fact check, to verify.
              </p>
            ) : (
              <p className="text-xs text-faint">Auto: 700–800 words, or 900–1,000 when the sources are detailed (a report or several full articles).</p>
            )}
          </fieldset>

          <label className={clsx('flex cursor-pointer items-start gap-2 text-sm', regen.isPending && 'pointer-events-none opacity-60')}>
            <input
              type="checkbox"
              checked={prefs.useWeb}
              onChange={(e) => update({ useWeb: e.target.checked })}
              className="mt-1 accent-[var(--c-accent)]"
            />
            <span>
              <span className="text-ink">Read Google and other web results first</span>
              <span className="block text-xs text-faint">
                Searches the story, opens the result pages, and adds the ones that tell the same story to the sources, then writes from all of them.
                Pages about another story are left out. {article.fact_check?.google ? 'Uses your last Google search (no extra wait).' : 'Google takes about a minute and a little Apify credit.'}
              </span>
            </span>
          </label>

          <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note to the writer (optional)" maxLength={500} disabled={regen.isPending} />
          <Button
            className="w-full"
            loading={regen.isPending}
            disabled={editing || !!problem}
            tip={{ title: 'Rewrite draft with AI', description: 'Regenerate the full story in the selected style and length, and re-run all checks.', effect: 'ai' }}
            disabledReason={editing ? 'Save or cancel your text edits first.' : problem ?? undefined}
            icon={<RefreshCw className="size-4" />}
            onClick={() => regen.mutate()}
          >
            {regen.isPending
              ? `${prefs.useWeb ? 'Reading the web, then rewriting' : 'Rewriting'}… ${seconds.value}s`
              : 'Rewrite draft'}
          </Button>
          <p className="text-xs text-faint">
            {editing
              ? 'Save or cancel your text edits first.'
              : regen.isPending
              ? prefs.useWeb
                ? 'This can take 2–3 minutes. You can keep reading the draft meanwhile.'
                : 'Usually under a minute.'
              : 'Replaces the current text and re-runs every check. Your text edits are not kept; pictures placed in the story are.'}
          </p>
        </div>
      )}
    </Card>
  )
}

/** A seconds counter for a long request. */

const POLISH: { action: PolishAction; label: string; hint: string }[] = [
  { action: 'shorter', label: 'Shorter', hint: 'Cut to about two thirds, dropping the least important details' },
  { action: 'longer', label: 'Longer', hint: 'Add context already implied by the facts. No new facts.' },
  { action: 'simpler', label: 'Simpler', hint: 'Plain words and short sentences for a general reader' },
  { action: 'formal', label: 'More formal', hint: 'Measured, wire-service tone' },
  { action: 'tighten', label: 'Tighten', hint: 'Remove repetition and fix grammar and Reuters style, same length' },
]


/** Headline ideas and quick edits. Every suggestion is previewed; nothing changes until the editor accepts it. */
function AiTools({
  article,
  editing,
  onUseHeadline,
  onUseBody,
}: {
  article: ArticleDetail
  editing: boolean
  onUseHeadline: (h: HeadlineIdea) => void
  onUseBody: (body_md: string) => void
}) {
  const confirm = useConfirm()
  const [ideas, setIdeas] = useState<HeadlineIdea[] | null>(null)
  const headlines = useMutation({
    mutationFn: () => api.headlineIdeas(article.id),
    onSuccess: (r) => setIdeas(r.options),
    onError: (e: Error) => toast.error('No headline ideas this time', { description: e.message }),
  })
  const polish = useMutation({
    mutationFn: (action: PolishAction) => api.polish(article.id, action),
    onSuccess: async (r, action) => {
      const label = POLISH.find((p) => p.action === action)!.label
      const ok = await confirm({
        title: `Use the "${label}" version?`,
        body: (
          <div className="space-y-2">
            {r.summary_of_changes && <p>{r.summary_of_changes}</p>}
            <p className="font-condensed text-xs text-faint">{wordCount(article.body_md)} → {wordCount(r.body_md)} words</p>
            <div className="prose prose-sm max-h-72 max-w-none overflow-y-auto rounded-lg border border-line-soft bg-panel-2/40 p-3 text-ink dark:prose-invert">
              <Markdown components={{ img: ({ src, alt }) => <SafeImg src={src as string} alt={alt} /> }}>{r.body_md}</Markdown>
            </div>
            <p>Using it replaces the story text. The wording check re-runs; run the fact check again before approving.</p>
          </div>
        ),
        confirmLabel: 'Use this text',
        cancelLabel: 'Keep mine',
      })
      if (ok) onUseBody(r.body_md)
    },
    onError: (e: Error) => toast.error("The edit didn't work", { description: e.message }),
  })
  const signedOff = article.status === 'approved' || article.status === 'published'
  const locked = editing
    ? 'Save or cancel your text edits first.'
    : signedOff
      ? `This article is ${article.status}. Move it back to review to change it.`
      : null

  return (
    <Card className="p-5">
      <BlockHeading>AI editing tools</BlockHeading>
      <div className="mt-3 space-y-4">
        <div>
          <Button
            size="sm"
            className="w-full"
            loading={headlines.isPending}
            disabled={!!locked}
            tip={{
              title: ideas ? 'More headline ideas' : 'Suggest headlines',
              description: 'Generate five alternative headline and dek options from this story.',
              effect: 'ai',
            }}
            disabledReason={locked ?? undefined}
            onClick={() => headlines.mutate()}
          >
            {ideas ? 'More headline ideas' : 'Suggest headlines'}
          </Button>
          {ideas && (
            <ul className="mt-2 divide-y divide-line-soft rounded-lg border border-line-soft">
              {ideas.map((h) => (
                <li key={h.headline}>
                  <Tip disabled={!!locked} block tip={{ title: 'Use this headline', description: 'Apply this suggested headline and dek to the draft.', disabledReason: locked ?? undefined }}>
                    <button
                      onClick={() => {
                        onUseHeadline(h)
                        setIdeas(null)
                      }}
                      disabled={!!locked}
                      className="w-full px-3 py-2 text-left transition-colors hover:bg-panel-2 disabled:opacity-50"
                    >
                      {h.angle && <span className="font-condensed text-[0.6875rem] uppercase tracking-wide text-faint">{h.angle}</span>}
                      <span className="block text-sm font-medium leading-snug">{h.headline}</span>
                      {h.dek && <span className="mt-0.5 block text-xs text-muted">{h.dek}</span>}
                    </button>
                  </Tip>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <p className="mb-2 text-xs text-muted">Quick edits. You see the result before anything changes.</p>
          <div className="flex flex-wrap gap-1.5">
            {POLISH.map((p) => (
              <Button
                key={p.action}
                size="sm"
                variant="outline"
                loading={polish.isPending && polish.variables === p.action}
                disabled={!!locked || polish.isPending}
                tip={{ title: p.label, description: p.hint, effect: 'ai' }}
                disabledReason={locked ?? (polish.isPending ? 'Another quick edit is currently running.' : undefined)}
                onClick={() => polish.mutate(p.action)}
              >
                {p.label}
              </Button>
            ))}
          </div>
          {locked && <p className="mt-2 text-xs text-faint">{locked}</p>}
        </div>
      </div>
    </Card>
  )
}

function Checks({
  article,
  inks,
  onRecheck,
  rechecking,
}: {
  article: ArticleDetail
  inks: Map<number, string>
  onRecheck: () => void
  rechecking: boolean
}) {
  const sources = article.sources
  const fc = article.fact_check
  const verdict = fc?.verdict ?? 'unknown'
  const V = {
    pass: { icon: ShieldCheck, cls: 'text-success', label: 'Every claim traced to a source' },
    warn: { icon: ShieldAlert, cls: 'text-warning', label: 'Minor issues to check' },
    fail: { icon: ShieldAlert, cls: 'text-danger', label: 'Unsupported or contradicted claims' },
    unknown: { icon: ShieldQuestion, cls: 'text-faint', label: 'Fact check not available' },
  }[verdict]
  const od = article.originality_detail
  const threshold = od?.threshold ?? DEFAULT_OVERLAP_THRESHOLD
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between">
        <BlockHeading>Checks</BlockHeading>
        <Button
          size="sm"
          variant="ghost"
          loading={rechecking}
          icon={<RefreshCw className="size-3.5" />}
          onClick={onRecheck}
          tip={{ title: 'Re-run checks', description: 'Re-run wording originality and AI fact checks against the current saved text.', effect: 'ai' }}
        >
          {rechecking ? 'Checking…' : 'Re-run'}
        </Button>
      </div>
      {fc?.stale && (
        <div className="mt-3 rounded-lg border border-warning/30 bg-warning/10 p-3 text-xs leading-relaxed">
          <p className="font-medium text-ink">Text changed since the fact check</p>
          <p className="mt-0.5 text-muted">The result below describes the earlier text. Re-run the checks before approving.</p>
          <Button
            size="sm"
            variant="primary"
            className="mt-2"
            loading={rechecking}
            tip={{ title: 'Re-run checks now', description: 'Update the fact check and originality score for your edited draft.', effect: 'ai' }}
            onClick={onRecheck}
          >
            Re-run checks now
          </Button>
        </div>
      )}
      <div className="mt-3 space-y-4">
        <div>
          <div className="flex items-center justify-between">
            <span className="text-sm">Original wording</span>
            <OriginalityMeter score={article.originality_score} />
          </div>
          <p className="mt-1 text-xs text-faint">
            {od?.flagged ? 'Too close to a source. Rewrite before approving.' : 'No long passages copied from any source.'}
            {od?.rewritten && ' Auto-rewritten once by the originality check.'}
            {od?.edited && ' Re-scored after your edit.'}
            {od?.rewrite_failed && ' The automatic rewrite could not run (AI unavailable), so use Rewrite with AI.'}
          </p>
          {od?.per_source && (
            <ul className="mt-3 space-y-1.5">
              {sources.map((s) => {
                const v = od.per_source[String(s.id)]
                if (!v) return null
                return (
                  <li key={s.id} className="flex items-center gap-2 text-xs">
                    <span className="size-2 shrink-0 rounded-full" style={{ background: inks.get(s.id) }} />
                    <span className="min-w-0 flex-1 truncate text-muted">{s.source.name}</span>
                    <span className={clsx('font-condensed', v.overlap > threshold ? 'text-danger' : 'text-faint')}>{pct(v.overlap)} shared</span>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
        <div className="border-t border-line-soft pt-4">
          <div className={clsx('flex items-center gap-2 text-sm', V.cls)}>
            <V.icon className="size-4" /> {V.label}
          </div>
          {fc?.unsupported && fc.unsupported.length > 0 && (
            <ul className="mt-2 space-y-2">
              {fc.unsupported.map((u, i) => (
                <li key={i} className="rounded-lg bg-panel-2 p-2.5 text-xs">
                  <p className="text-ink">{u.claim}</p>
                  <p className="mt-1 text-faint">{u.reason}</p>
                </li>
              ))}
            </ul>
          )}
          {fc?.notes && <p className="mt-2 text-xs text-faint">{fc.notes}</p>}
          {fc?.background && fc.background.length > 0 && (
            <div className="mt-3">
              <p className="text-xs font-medium text-warning">General background to check ({fc.background.length})</p>
              <p className="mt-0.5 text-xs text-faint">
                Not from the sources: the AI added these from general knowledge to reach the story's length. Check each one, and edit or delete it if it's
                wrong or out of date.
              </p>
              <ul className="mt-2 space-y-2">
                {fc.background.map((b, i) => (
                  <li key={i} className="rounded-lg border-l-2 border-warning bg-panel-2 p-2.5 text-xs text-ink">
                    {b}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
        {fc?.source_check && <SourceCheck check={fc.source_check} />}
      </div>
    </Card>
  )
}

const POST_LINK_OUTCOME: Record<string, string> = {
  used: 'Combined into the draft',
  background: 'Used for background only',
  person: 'Read for who this person is',
  other_story: 'Left out: a different story',
  unreadable: "Couldn't be read: open it yourself",
  not_used: 'Not used: enough pages already',
}

/** Each link the post or article shares (its report, its program page; LinkedIn short links opened to the real page;
 *  the LinkedIn profiles of people it names) and what the draft did with it. */
function PostLinks({ links }: { links: NonNullable<NonNullable<FactCheck['source_check']>['post_links']> }) {
  return (
    <div className="mt-2">
      <p className="text-muted">Links the post or article shares</p>
      <ul className="mt-1.5 space-y-1.5">
        {links.map((l) => {
          const ok = l.outcome === 'used' || l.outcome === 'background' || l.outcome === 'person'
          return (
            <li key={l.url}>
              <a href={l.url} target="_blank" rel="noreferrer" className="font-medium text-accent hover:underline">
                {l.title || l.url}
              </a>
              {l.document && <span className="ml-1 text-muted">(PDF report)</span>}
              <span className={clsx('ml-1', ok ? 'text-muted' : 'text-danger')}>· {POST_LINK_OUTCOME[l.outcome] ?? l.outcome}</span>
              {!ok && l.why && <p className="text-faint">{l.why}</p>}
            </li>
          )
        })}
      </ul>
    </div>
  )
}

/** What the same-story double checks did with this draft's sources: a page found on the web for a post with no
 *  readable link, and pages or posts kept out because they told a different story. */
function SourceCheck({ check }: { check: NonNullable<FactCheck['source_check']> }) {
  return (
    <div className="border-t border-line-soft pt-4 text-xs">
      <p className="text-sm text-ink">Source check</p>
      {check.post_links && check.post_links.length > 0 && <PostLinks links={check.post_links} />}
      {check.search ? null : check.on_web && check.on_web.length > 0 ? (
        <div className="mt-2">
          <p className="text-muted">
            The web search found the post's story on {check.on_web.length === 1 ? 'this page' : `these ${check.on_web.length} pages`}.
            Readable ones are combined with the post into this draft (listed under Sources); the story itself doesn't
            name where its facts came from.
          </p>
          <ul className="mt-1.5 space-y-1">
            {check.on_web.map((w) => (
              <li key={w.url}>
                <a href={w.url} target="_blank" rel="noreferrer" className="font-medium text-accent hover:underline">
                  {w.title || w.url}
                </a>
                {!w.readable && (
                  <span className="ml-1 text-muted">(the site blocks the app, so it isn't in the draft: read it yourself)</span>
                )}
              </li>
            ))}
          </ul>
        </div>
      ) : check.found_on_web && (
        <p className="mt-2 text-muted">
          {check.found_on_web.readable === false
            ? "The post's story was found on the web, but that site blocks the app, so the draft uses the post only. Read the original:"
            : 'The post had no readable link, so its story was found on the web and used as a source:'}{' '}
          <a href={check.found_on_web.url} target="_blank" rel="noreferrer" className="font-medium text-accent hover:underline">
            {check.found_on_web.title || check.found_on_web.url}
          </a>
        </p>
      )}
      {check.added_later && check.added_later.length > 0 && (
        <div className="mt-2 rounded-lg border border-accent/30 bg-accent/10 p-2.5">
          <p className="text-ink">New source after this draft was written</p>
          <p className="mt-0.5 text-muted">
            The same story also came in from the {check.added_later.length === 1 ? 'source' : 'sources'} below. It's
            now listed with this draft's sources: use Rewrite draft (Rewrite with AI) to work it in.
          </p>
          <ul className="mt-1.5 space-y-1">
            {check.added_later.map((a) => (
              <li key={a.url}>
                <a href={a.url} target="_blank" rel="noreferrer" className="font-medium text-accent hover:underline">
                  {a.kind === 'website' ? 'Website' : a.kind === 'web' ? 'Web page you added' : a.kind === 'facebook' ? 'Facebook post' : 'LinkedIn post'}: {a.title || a.url}
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
      {check.left_out.length > 0 && (
        <>
          <p className="mt-2 text-muted">
            Left out of the draft: {check.left_out.length === 1 ? 'this source tells' : 'these sources tell'} a different story.
          </p>
          <ul className="mt-2 space-y-2">
            {check.left_out.map((l) => (
              <li key={l.url} className="rounded-lg bg-panel-2 p-2.5">
                <a href={l.url} target="_blank" rel="noreferrer" className="text-ink hover:underline">
                  {l.title || l.url}
                </a>
                <p className="mt-1 text-faint">{l.why}</p>
                {l.own_story && <p className="mt-1 text-muted">Kept as its own story: it gets its own draft the next time the news is refreshed.</p>}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  )
}

/** The big picture: the small preview (already loaded in the picker) shows at once, and the full-size
 *  image fades in over it when it has downloaded. Free-photo originals can be several MB. */
function HeroPicture({ full, thumb }: { full: string; thumb?: string }) {
  const [state, setState] = useState<'loading' | 'loaded' | 'failed'>('loading')
  const preview = thumb && thumb !== full ? thumb : null
  return (
    <div className="site-picture">
      {preview && state !== 'loaded' && <img src={mediaUrl(preview)} alt="" className="absolute inset-0 size-full object-cover" />}
      {state === 'failed' ? (
        !preview && (
          <span className="absolute inset-0 grid place-items-center text-faint">
            <ImageOff className="size-6" />
          </span>
        )
      ) : (
        <img
          src={mediaUrl(full)}
          alt=""
          ref={(el) => {
            // Already in the browser cache: no load event to wait for.
            if (el?.complete && el.naturalWidth > 0 && state === 'loading') setState('loaded')
          }}
          onLoad={() => setState('loaded')}
          onError={() => setState('failed')}
          className={clsx('absolute inset-0 size-full object-cover transition-opacity duration-300', state === 'loaded' ? 'opacity-100' : 'opacity-0')}
        />
      )}
      {state === 'loading' && (
        <span className="absolute bottom-3 right-3 inline-flex items-center gap-1.5 rounded-pill bg-canvas/90 px-2.5 py-1 font-condensed text-[0.6875rem] uppercase tracking-wide text-muted shadow-sm">
          <LoaderCircle className="size-3.5 animate-spin" /> {preview ? 'Loading full size' : 'Loading image'}
        </span>
      )}
    </div>
  )
}

/** The main picture as the site shows it, with its caption. */
function SitePicture({ article, onMakeMain }: { article: ArticleDetail; onMakeMain: (p: StoryPicture) => void }) {
  const c = chosenImage(article)
  const [over, setOver] = useState(false)
  // A picture dropped here (from the story or from the Pictures tab) becomes the main one.
  const drop = {
    onDragOver: (e: React.DragEvent) => {
      if (!['move', 'pick'].includes(dragKind(e) ?? '')) return
      e.preventDefault()
      e.dataTransfer.dropEffect = dragKind(e) === 'move' ? 'move' : 'copy'
      setOver(true)
    },
    onDragLeave: (e: React.DragEvent) => {
      if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false)
    },
    onDrop: (e: React.DragEvent) => {
      setOver(false)
      const kind = dragKind(e)
      if (kind !== 'move' && kind !== 'pick') return
      e.preventDefault()
      if (kind === 'move') {
        const b = splitStory(article.body_md)[Number(e.dataTransfer.getData(DRAG_PLACED))]
        if (b?.kind === 'picture') onMakeMain(b)
      } else {
        const picked = article.image_candidates?.find((x) => x.url === e.dataTransfer.getData(DRAG_PICTURE))
        if (picked) onMakeMain(asPicture(picked))
      }
    },
  }
  if (!article.image_url)
    return (
      <button
        {...drop} type="button" className="site-picture site-nopicture" onClick={() => openDeskTab('pictures')}>
        <ImageOff className="size-6" />
        No picture yet. Choose one.
      </button>
    )
  const credit = article.image_credit || (c ? creditOf(c) : '')
  return (
    <figure {...drop} className="relative">
      {over && <span className="pointer-events-none absolute inset-0 z-10 grid place-items-center border-4 border-accent bg-canvas/70 font-sans text-sm font-medium">Make it the main picture</span>}
      <HeroPicture key={article.image_url} full={article.image_url} thumb={c?.thumb} />
      {credit && <figcaption className="site-caption">{credit}</figcaption>}
    </figure>
  )
}

/** About the main picture, for the editor: where it is from, and a question while it is someone else's unconfirmed photo. */
function PictureRights({ article, onConfirmRights, confirming }: { article: ArticleDetail; onConfirmRights: () => void; confirming: boolean }) {
  const c = chosenImage(article)
  if (!c) return null
  if (needsRights(c))
    return (
      <section aria-label="Picture rights" className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-accent/30 bg-accent/10 px-4 py-3">
        <div className="flex min-w-0 flex-1 basis-72 gap-2">
          <ShieldAlert className="mt-0.5 size-4 shrink-0 text-warning" />
          <div className="min-w-0">
            <p className="text-sm font-medium">Do we have the right to publish this {c.ai_edited ? 'image' : 'photo'}?</p>
            <p className="mt-0.5 text-xs text-muted">
              {c.ai_edited ? `It's an AI remake of a photo by ${ownerOf(c)}, so it is still based on their work.` : `It belongs to ${ownerOf(c)}.`} Use it only
              with their permission or a licence. Otherwise pick a free one under Pictures.{' '}
                {c.link && <a href={c.link} target="_blank" rel="noreferrer" className="underline underline-offset-2 hover:text-ink">See where it is from</a>}
            </p>
          </div>
        </div>
        <div className="flex shrink-0 gap-2">
          <Button
            size="sm"
            variant="ghost"
            tip={{ title: 'Choose another image', description: 'Opens the Pictures tab: pick a free photo or remake this one.' }}
            onClick={() => openDeskTab('pictures')}
          >
            Choose another
          </Button>
          <Button
            size="sm"
            variant="primary"
            loading={confirming}
            tip={{ title: 'Confirm rights', description: 'Record that Potomac24 may publish this image. Your name is saved with it.' }}
            icon={<ShieldCheck className="size-4" />}
            onClick={onConfirmRights}
          >
            We have rights
          </Button>
        </div>
      </section>
    )
  if (!c.link && !c.ai_edited && (c.safe || !c.rights_confirmed)) return null
  return (
    <p className="flex flex-wrap items-center gap-x-3 gap-y-1 px-1 text-xs text-muted">
      <span>Main picture</span>
      {c.ai_edited && <span className="inline-flex items-center gap-1"><Sparkles className="size-3.5 text-accent" /> edited with AI</span>}
      {!c.safe && c.rights_confirmed && (
        <span className="inline-flex items-center gap-1 text-success">
          <ShieldCheck className="size-3.5" /> rights confirmed{c.rights_confirmed_by ? ` by ${c.rights_confirmed_by}` : ''}
        </span>
      )}
      {c.link && (
        <a href={c.link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 underline underline-offset-2 hover:text-ink">
          Where it is from <ExternalLink className="size-3" />
        </a>
      )}
    </p>
  )
}

function ImagePicker({ article, onPick, onUpdated }: { article: ArticleDetail; onPick: (c: ImageCandidate) => void; onUpdated: (d: ArticleDetail) => void }) {
  const all = article.image_candidates ?? []
  // Stock photos show nothing of the story: kept out of sight unless the editor asks (or one is in use).
  const stock = all.filter((c) => c.stock && c.url !== article.image_url)
  const [showStock, setShowStock] = useState(false)
  const placed = storyPictures(article.body_md)
  const candidates = showStock ? all : all.filter((c) => !stock.includes(c))
  const card = all.find((c) => c.provider === 'card')
  const [studioOpen, setStudioOpen] = useState(false)
  const redraw = useMutation({
    mutationFn: () => api.redrawCard(article.id),
    onSuccess: (d) => {
      onUpdated(d)
      toast.success('News card redrawn', { description: 'With the current headline. It is now the article image.' })
    },
    onError: (e: Error) => toast.error("The news card wasn't redrawn", { description: e.message }),
  })
  const coverage = useMutation({
    mutationFn: () => api.webCheck(article.id),
    onSuccess: (d) => {
      onUpdated(d)
      const r = d.fact_check?.web_check
      const n = r?.photos_added ?? 0
      if (n > 0) toast.success(`Found ${n} photo${n === 1 ? '' : 's'} in other coverage`, { description: 'They are in the list, marked Other coverage. Confirm rights before approving one.' })
      else toast.info('No new photos in other coverage', { description: r?.same ? 'The pages that tell this story had no new photo.' : 'No other news page clearly tells this story. Try Search again under Research with other words.' })
    },
    onError: (e: Error) => toast.error('The search for photos didn’t run', { description: e.message }),
  })
  const [link, setLink] = useState('')
  const [linkCredit, setLinkCredit] = useState('')
  const fromLink = useMutation({
    mutationFn: () => api.imageFromLink(article.id, link.trim(), linkCredit.trim() || undefined),
    onSuccess: (d) => {
      onUpdated(d)
      setLink('')
      setLinkCredit('')
      toast.success('Picture added', { description: 'It is now the article image. Confirm you may use it before approving.' })
    },
    onError: (e: Error) => toast.error('That picture wasn’t added', { description: e.message }),
  })
  const linkOk = /^https?:\/\/\S+\.\S+/.test(link.trim())
  const [query, setQuery] = useState('')
  const search = useMutation({
    mutationFn: (q: string) => api.searchImages(article.id, q),
    onSuccess: (d) => {
      const added = (d.image_candidates?.length ?? 0) - candidates.length
      onUpdated(d)
      toast.success(added > 0 ? `Found ${added} more image${added === 1 ? '' : 's'}` : 'No new images', {
        description: added > 0 ? 'They are at the start of the list.' : 'Everything found was already in the list. Try other words.',
      })
    },
    onError: (e: Error) => toast.error('Image search failed', { description: e.message }),
  })
  const q = query.trim()
  return (
    <Card className="scroll-mt-24 p-5">
      <div className="flex items-baseline justify-between gap-2">
        <BlockHeading>Images{all.length > 0 && ` · ${all.length}`}</BlockHeading>
              </div>
      {candidates.length > 0 && (
        <p className="mt-1 text-xs text-muted">
          <strong className="font-medium text-ink">Click</strong> one to make it the main picture, or <strong className="font-medium text-ink">drag</strong> it to any place in the story.
        </p>
      )}
      <p className="mt-1 text-xs text-faint">
        Real pictures come first: the story's own photos, the company's, and the Potomac24 news card. No AI picture is made unless you ask below.
      </p>
      <form
        className="mt-3 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (q.length >= 2) search.mutate(q)
        }}
      >
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="A place, object or public figure, e.g. Chris Van Hollen"
          aria-label="Search free images"
          maxLength={100}
          className="h-9"
        />
        <Button
          type="submit"
          size="sm"
          className="h-9"
          loading={search.isPending}
          disabled={q.length < 2}
          tip={{
            title: 'Search free photos',
            description:
              "A public figure's full name finds their free portrait first (official photos of members of Congress, and Wikidata photos). Other words search the stock libraries (Pexels, Unsplash, Openverse, Wikimedia Commons): those show nothing of the story itself.",
          }}
          disabledReason={q.length < 2 ? 'Type at least 2 characters.' : undefined}
          icon={<Search className="size-4" />}
        >
          <span className="sr-only">Search</span>
        </Button>
      </form>
      {candidates.length === 0 ? (
        <p className="mt-2 text-sm text-muted">No images yet. Search above with a place, object or setting from the story, or the full name of a public figure in it.</p>
      ) : (
        <>
          <div className="mt-3 grid grid-cols-2 gap-2">
            {candidates.map((c) => {
              const active = c.url === article.image_url
              const caution = needsRights(c)
              const inStory = placed.some((p) => samePicture(p.url, c.url))
              return (
                <Tip
                  key={c.url}
                  tip={{
                    title: creditOf(c) || 'Candidate photo',
                    description: [
                      c.person ? `${c.person}${c.person_about ? `, ${c.person_about}` : ''}` : null,
                      c.text_added ? `Text: “${c.text_added}”` : null,
                      c.ai_edited && c.instruction ? `AI remake: “${c.instruction}”` : null,
                      c.ai_generated && c.instruction ? `AI picture of: “${c.instruction}”` : null,
                      c.claude_check ? claudeCheckLine(c.claude_check) : null,
                      c.alt && !c.ai_generated ? `Shows: ${c.alt}` : null,
                      caution
                        ? `${ownerOf(c)}'s photo: rights not confirmed. You can use it, but confirm rights before approving.`
                        : !c.safe
                          ? 'Rights confirmed. Click to select.'
                          : `${c.license ? `${c.license}. ` : ''}Free to use with this credit.${noDerivatives(c.license) ? ' Use it unchanged: no text or remakes.' : ''} Click to select.`,
                    ]
                      .filter(Boolean)
                      .join(' · '),
                  }}
                >
                  {/* Not a <button>: Firefox can't drag those. */}
                  <div
                    role="button"
                    tabIndex={0}
                    aria-pressed={active}
                    draggable
                    onDragStart={(e) => {
                      e.dataTransfer.setData(DRAG_PICTURE, c.url)
                      e.dataTransfer.effectAllowed = 'copy'
                    }}
                    onClick={() => onPick(c)}
                    onKeyDown={(e) => {
                      if (e.key !== 'Enter' && e.key !== ' ') return
                      e.preventDefault()
                      onPick(c)
                    }}
                    aria-label={`Use image: ${creditOf(c)}`}
                    className={clsx('group relative cursor-pointer aspect-[4/3] overflow-hidden rounded-lg border-2 transition-all', active ? 'border-accent ring-2 ring-accent/30' : 'border-transparent hover:border-line')}
                  >
                    <SafeImg src={c.thumb ?? c.url} alt={c.alt ?? ''} loading="lazy" draggable={false} className="size-full object-cover transition-transform group-hover:scale-[1.03]" />
                    <span className="absolute left-1 top-1 flex items-center gap-1">
                      <span className="rounded bg-canvas/90 px-1.5 py-px font-condensed text-[0.625rem] uppercase tracking-wide text-ink">{kindOf(c)}</span>
                      {caution && (
                        <span className="grid size-4 place-items-center rounded-full bg-canvas/90 text-warning" aria-label="Rights not confirmed">
                          <ShieldAlert className="size-2.5" />
                        </span>
                      )}
                    </span>
                    <span className="absolute inset-x-0 bottom-0 truncate bg-canvas/85 px-1 py-0.5 text-center font-condensed text-[0.625rem] text-muted">
                      {shortCredit(c)}
                    </span>
                    {active && (
                      <span className="absolute right-1 top-1 inline-flex items-center gap-0.5 rounded-pill bg-accent px-1.5 py-px font-condensed text-[0.625rem] uppercase text-on-accent">
                        <Check className="size-2.5" /> In use
                      </span>
                    )}
                    {inStory && <InStoryBadge className="absolute bottom-6 right-1" />}
                  </div>
                </Tip>
              )
            })}
          </div>
          <p className="mt-2 text-[0.6875rem] text-faint">
            Each image shows whose it is. <ShieldAlert className="inline size-3 text-warning" /> = another outlet's photo: rights must be confirmed before approving.
          </p>
        </>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1">
        {stock.length > 0 && (
          <button type="button" className="text-xs text-muted hover:text-ink" onClick={() => setShowStock((v) => !v)} aria-expanded={showStock}>
            {showStock ? 'Hide' : 'Show'} {stock.length} stock photo{stock.length === 1 ? '' : 's'} (not of this story)
          </button>
        )}
        <Button
          size="sm"
          variant="ghost"
          className="h-7 px-2 text-xs"
          loading={redraw.isPending}
          icon={<RefreshCw className="size-3.5" />}
          tip={{
            title: card ? 'Redraw the news card' : 'Make the news card',
            description: "The headline on Potomac24's own design, with the organization's logo when known. No AI, instant. Use it after editing the headline.",
          }}
          onClick={() => redraw.mutate()}
        >
          {card ? 'Redraw news card' : 'Make news card'}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          className="h-7 px-2 text-xs"
          icon={<LayoutTemplate className="size-3.5" />}
          tip={{
            title: 'Design a news card',
            description: 'Choose from 10 templates and set the picture, fonts, border, colour and size (wide, square or tall). Made in your browser, no AI.',
          }}
          onClick={() => setStudioOpen(true)}
        >
          Design a news card
        </Button>
        <Button
          size="sm"
          variant="ghost"
          className="h-7 px-2 text-xs"
          loading={coverage.isPending}
          icon={<Search className="size-3.5" />}
          tip={{
            title: 'Find photos in other coverage',
            description: "Searches the web for other news pages telling this story (no AI) and adds their photos to the list. They are other outlets' photos: confirm rights before approving one. 10 to 40 seconds.",
          }}
          onClick={() => coverage.mutate()}
        >
          {coverage.isPending ? 'Searching other coverage…' : 'Find photos in other coverage'}
        </Button>
        <SourcePhotosButton article={article} onUpdated={onUpdated} className="h-7 px-2 text-xs" />
      </div>
      <Fold icon={<Link2 className="size-4 text-accent" />} title="Add a picture from a link">
      <form
        className="space-y-1.5"
        onSubmit={(e) => {
          e.preventDefault()
          if (linkOk) fromLink.mutate()
        }}
      >
        <p className="text-xs text-muted">Paste a picture’s address, or a news page’s address (its main photo is taken).</p>
        <Input value={link} onChange={(e) => setLink(e.target.value)} placeholder="https://…" aria-label="Picture or page address" maxLength={1500} className="h-9" />
        <div className="flex gap-2">
          <Input value={linkCredit} onChange={(e) => setLinkCredit(e.target.value)} placeholder="Credit (optional), e.g. Photo: TEDCO" aria-label="Photo credit" maxLength={300} className="h-9" />
          <Button
            type="submit"
            size="sm"
            className="h-9"
            loading={fromLink.isPending}
            disabled={!linkOk}
            disabledReason={link.trim() ? 'That doesn’t look like a web address (https://…).' : 'Paste an address first.'}
            tip={{ title: 'Add this picture', description: "It becomes the article image, credited to its website unless you give a credit. It is someone else's photo: confirm rights before approving." }}
          >
            Add
          </Button>
        </div>
      </form>
      </Fold>
      <AddImageText article={article} onUpdated={onUpdated} />
      <UploadImage article={article} onUpdated={onUpdated} />
      <GenerateImage article={article} onUpdated={onUpdated} />
      <RemakeImage article={article} onUpdated={onUpdated} />
      <NewsCardStudio article={article} open={studioOpen} onClose={() => setStudioOpen(false)} onUpdated={onUpdated} />
    </Card>
  )
}

/** Mirrors backend images.no_derivatives / share_alike: CC BY-ND pictures can't be changed; CC BY-SA changes keep the licence. */
const noDerivatives = (lic?: string) => /(^|[^a-z])nd([^a-z]|$)|no ?deriv/i.test(lic ?? '')
const shareAlike = (lic?: string) => /(^|[^a-z])sa([^a-z]|$)|share/i.test(lic ?? '')

/** One picture tool: its name, opened when needed. It stays mounted, so typed words and running work are kept. */
function Fold({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="border-t border-line-soft first-of-type:mt-3">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)} className="flex w-full items-center gap-2 py-3 text-left text-sm font-medium hover:text-accent">
        {icon} {title}
        <ChevronDown className={clsx('ml-auto size-4 text-faint transition-transform', open && 'rotate-180')} />
      </button>
      <div hidden={!open} className="pb-4">{children}</div>
    </div>
  )
}

/** Put the editor's exact words on the selected picture: drawn by the server, instant, no AI. */
function AddImageText({ article, onUpdated }: { article: ArticleDetail; onUpdated: (d: ArticleDetail) => void }) {
  const current = chosenImage(article)
  const [text, setText] = useState('')
  const [position, setPosition] = useState<'top' | 'bottom'>('bottom')
  const [showCredit, setShowCredit] = useState(true)
  const t = text.trim()
  const add = useMutation({
    mutationFn: () => api.addImageText(article.id, current!.url, t, position, showCredit),
    onSuccess: (d) => {
      onUpdated(d)
      setText('')
      toast.success('Text added', { description: 'The picture with your text is now the article image. The original stays in the list.' })
    },
    onError: (e: Error) => toast.error("The text wasn't added", { description: e.message }),
  })
  const disabledReason = !current
    ? 'Pick an image above first: the text goes on it.'
    : noDerivatives(current.license)
      ? `This picture's licence (${current.license}) doesn't allow changed versions. Use it as it is, or pick another picture.`
      : !t
        ? 'Type the words to put on the picture first.'
        : undefined
  return (
    <Fold icon={<Type className="size-4 text-accent" />} title="Add text to the picture">
      <p className="mt-1 text-xs text-muted">Your exact words in a dark band on the selected picture. Instant, no AI.</p>
      <Input
        value={text}
        onChange={(e) => setText(e.target.value)}
        maxLength={120}
        disabled={add.isPending}
        placeholder="e.g. Port of Baltimore traffic climbs"
        aria-label="Text to put on the picture"
        className="mt-2 h-9"
      />
      {!t && article.headline && (
        <button type="button" onClick={() => setText(article.headline.slice(0, 120))} className="mt-1 text-[0.6875rem] font-medium text-accent hover:underline">
          Use the headline
        </button>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs">
        <div role="radiogroup" aria-label="Where the text goes" className="inline-flex rounded-md bg-panel-2 p-0.5">
          {(['top', 'bottom'] as const).map((p) => (
            <button
              key={p}
              type="button"
              role="radio"
              aria-checked={position === p}
              onClick={() => setPosition(p)}
              className={clsx('rounded px-2.5 py-0.5 capitalize transition-colors', position === p ? 'bg-canvas text-ink shadow-sm' : 'text-muted hover:text-ink')}
            >
              {p}
            </button>
          ))}
        </div>
        <label className="inline-flex cursor-pointer items-center gap-1.5 text-muted">
          <input type="checkbox" checked={showCredit} onChange={(e) => setShowCredit(e.target.checked)} className="accent-[var(--c-accent)]" />
          Show the credit on the picture
        </label>
      </div>
      {current?.text_added && <p className="mt-2 text-[0.6875rem] text-faint">This replaces the text already on it (“{current.text_added}”).</p>}
      {current && shareAlike(current.license) && (
        <p className="mt-2 text-[0.6875rem] text-faint">{current.license}: the version with text stays under the same licence and keeps the credit.</p>
      )}
      <Button
        className="mt-3 w-full"
        size="sm"
        loading={add.isPending}
        disabled={Boolean(disabledReason)}
        disabledReason={disabledReason}
        tip={{ title: 'Add text', description: 'Makes a copy of the selected picture with your words on it. The credit gets “text added”, as free licences ask.' }}
        icon={<Type className="size-4" />}
        onClick={() => add.mutate()}
      >
        {add.isPending ? 'Adding text…' : 'Add text'}
      </Button>
    </Fold>
  )
}

/** Upload the newsroom's own photo: it goes first in the list and becomes the article image. */
function UploadImage({ article, onUpdated }: { article: ArticleDetail; onUpdated: (d: ArticleDetail) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [credit, setCredit] = useState('')
  const upload = useMutation({
    mutationFn: async (file: File) => {
      if (!/^image\/(jpeg|png|webp|gif)$/.test(file.type)) throw new Error('Choose a JPEG, PNG, WebP or GIF picture.')
      const blob = await prepareImage(file)
      const up = await api.uploadImage(file.name, await toBase64(blob))
      return api.useUploadedImage(article.id, up.id, credit.trim() || undefined)
    },
    onSuccess: (d) => {
      onUpdated(d)
      setCredit('')
      toast.success('Photo uploaded', { description: 'It is now the article image. Click another thumbnail to switch back.' })
    },
    onError: (e: Error) => toast.error("The photo wasn't uploaded", { description: e.message }),
  })
  return (
    <Fold icon={<Upload className="size-4 text-accent" />} title="Upload a photo">
      <p className="mt-1 text-xs text-muted">Your own picture, or one the organization sent you. Add who took it.</p>
      <div className="mt-2 flex gap-2">
        <Input
          value={credit}
          onChange={(e) => setCredit(e.target.value)}
          placeholder="Credit, e.g. Photo: TEDCO"
          aria-label="Photo credit"
          maxLength={300}
          className="h-9"
        />
        <input
          ref={input}
          type="file"
          accept="image/jpeg,image/png,image/webp,image/gif"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0]
            e.target.value = ''
            if (f) upload.mutate(f)
          }}
        />
        <Button
          size="sm"
          className="h-9"
          loading={upload.isPending}
          icon={<Upload className="size-4" />}
          onClick={() => input.current?.click()}
          tip={{ title: 'Choose a photo', description: 'JPEG, PNG, WebP or GIF. Large phone photos are shrunk first.' }}
        >
          {upload.isPending ? 'Uploading…' : 'Choose'}
        </Button>
      </div>
    </Fold>
  )
}

/** Borders, frames and layouts for a new AI picture: the ids match image_edit.DESIGNS on the server. */
const AI_DESIGNS = [
  { id: 'plain', name: 'Plain', hint: 'Just the scene, no border.' },
  { id: 'frame', name: 'White border frame', hint: 'The scene inside an even white border with a thin coloured line, like a printed card.' },
  { id: 'poster', name: 'Editorial poster', hint: 'Bold layout, big shapes and colour blocks, with a border around it.' },
  { id: 'rounded', name: 'Rounded panel', hint: 'The scene in a rounded panel with a soft shadow on a plain background.' },
  { id: 'badge', name: 'Round badge', hint: 'The scene inside a round emblem with a double ring.' },
  { id: 'collage', name: 'Paper collage', hint: 'Cut-paper layers with torn edges and a thin border.' },
  { id: 'duotone', name: 'Duotone blue', hint: 'Navy and blue with a red accent, framed by a thin white border.' },
]

/** One line on what Claude's check of an AI picture found (picker tip). */
function claudeCheckLine(k: NonNullable<ImageCandidate['claude_check']>): string {
  if (k.ok === null) return `Not checked by Claude: ${k.error ?? 'the check couldn’t run'}`
  const first = k.redrawn && k.first_problems?.length ? `Redrawn after Claude found: ${k.first_problems.join('; ')}. ` : ''
  return k.ok ? `${first}Checked by Claude: no problems found.` : `${first}Claude found: ${(k.problems ?? []).join('; ')}`
}

const CHECK_KEY = 'newsai.claudeCheck'

function loadCheck(): boolean {
  try {
    return localStorage.getItem(CHECK_KEY) !== '0'
  } catch {
    return true
  }
}

/** A brand-new AI picture from the editor's description (free Cloudflare Workers AI on the server). With Claude set
 *  up, Claude can write the description from the story and its photos, and checks each new picture. */
function GenerateImage({ article, onUpdated }: { article: ArticleDetail; onUpdated: (d: ArticleDetail) => void }) {
  const config = useQuery({ queryKey: ['config'], queryFn: api.config, staleTime: 5 * 60_000 })
  const qc = useQueryClient()
  const confirm = useConfirm()
  const claudeStatus = useClaudeStatus()
  const claudeOn = Boolean(claudeStatus.data?.configured)
  const writeBlocked = claudeReason(claudeStatus.data, 'picture_prompt')
  const checkBlocked = claudeReason(claudeStatus.data, 'picture_check')
  const lastAi = (article.image_candidates ?? []).find((c) => c.ai_generated)
  const [description, setDescription] = useState('')
  const [imageText, setImageText] = useState<string | null>(null)
  const [design, setDesign] = useState('plain')
  const [check, setCheck] = useState(loadCheck)
  const [why, setWhy] = useState<string | null>(null)
  const text = description.trim()
  const willCheck = check && claudeOn && !checkBlocked
  const spent = () => void qc.invalidateQueries({ queryKey: ['claude'] })
  const setChecking = (on: boolean) => {
    setCheck(on)
    try {
      localStorage.setItem(CHECK_KEY, on ? '1' : '0')
    } catch {
      /* the choice just isn't remembered */
    }
  }
  const write = useMutation({
    mutationFn: () => api.claudePicturePrompt(article.id),
    onSuccess: (r) => {
      setDescription(r.description)
      setWhy(r.why)
      toast.success('Claude wrote the description', {
        description: `${r.photos_seen ? `From the story and ${r.photos_seen} of its photos. ` : 'From the story. '}Change it if you like, then make the picture (cost ${money(r.cost)}).`,
      })
    },
    onError: (e: Error) => toast.error("Claude didn't write a description", { description: e.message }),
    onSettled: spent,
  })
  const askWrite = async () => {
    if (text) {
      const ok = await confirm({
        title: 'Replace your description?',
        body: <p>Claude writes a new description from the story and its photos. What you typed is replaced.</p>,
        confirmLabel: 'Replace',
      })
      if (!ok) return
    }
    write.mutate()
  }
  const generate = useMutation({
    mutationFn: () => api.generateImage(article.id, text, imageTextToSend(imageText), design === 'plain' ? undefined : design, willCheck),
    onSuccess: (d) => {
      onUpdated(d)
      const k = d.image_candidates?.[0]?.claude_check
      const base = 'It is now the article image. Click another thumbnail to switch back.'
      if (!k) toast.success('New AI picture ready', { description: base })
      else if (k.ok === null) toast.success('New AI picture ready (not checked)', { description: `Claude couldn't check it: ${k.error ?? 'unknown reason'}. ${base}` })
      else if (k.ok)
        toast.success(k.redrawn ? 'New AI picture ready: redrawn once' : 'New AI picture ready: checked', {
          description: `${k.redrawn ? `Claude found a problem in the first try (${(k.first_problems ?? []).join('; ')}) and had it drawn again. ` : 'Claude found no problems. '}${base}`,
        })
      else
        toast.warning('New AI picture ready, with problems', {
          description: `Claude found: ${(k.problems ?? []).join('; ')}.${k.redraw_error ? ` It couldn't be redrawn: ${k.redraw_error}` : k.redrawn ? ' Even after one redraw.' : ''} Change the description and try again, or use another picture.`,
        })
    },
    onError: (e: Error) => toast.error("The picture wasn't made", { description: e.message }),
    onSettled: spent,
  })
  const notSetUp = config.data && !config.data.keys.ai_image_edit
  const disabledReason = notSetUp
    ? 'AI pictures are not set up. Add a free Cloudflare Workers AI account (CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN, or CLOUDFLARE_ACCOUNTS) on the server.'
    : text.length < 3
      ? 'Describe the picture first, for example "a startup lab bench in Baltimore at dusk".'
      : imageTextMissing(imageText)
  return (
    <Fold icon={<Sparkles className="size-4 text-accent" />} title="New AI picture">
      <p className="mt-1 text-xs text-muted">
        Describe a scene: a place, setting or objects. It is drawn as an illustration in Potomac24's house style (never a fake photo).
        Takes up to a minute; about 3 pictures a day per free Cloudflare account.
      </p>
      <Textarea
        value={description}
        onChange={(e) => setDescription(e.target.value)}
        rows={2}
        maxLength={600}
        disabled={generate.isPending}
        placeholder={lastAi?.instruction ? `Last one: ${lastAi.instruction}` : 'e.g. A modern biotech lab in Baltimore, morning light'}
        aria-label="Describe the picture"
        className="mt-2 text-sm"
      />
      <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
        {lastAi?.instruction && !text && (
          <button type="button" onClick={() => setDescription(lastAi.instruction!)} className="text-[0.6875rem] font-medium text-accent hover:underline">
            Start from the last description
          </button>
        )}
        {claudeOn && (
          <Button
            size="sm"
            variant="ghost"
            className="h-7 px-2 text-xs"
            icon={<Sparkles className="size-3.5" />}
            loading={write.isPending}
            disabled={Boolean(writeBlocked) || write.isPending || generate.isPending}
            disabledReason={writeBlocked ?? (generate.isPending ? 'Making the picture…' : undefined)}
            tip={{ title: 'Write it with Claude', description: 'Claude reads the story and looks at its real photos, then writes a description in the house style: no real faces, logos or words. About 1–2 cents.' }}
            onClick={() => void askWrite()}
          >
            {write.isPending ? 'Claude is writing…' : 'Write it with Claude'}
          </Button>
        )}
      </div>
      {why && text && <p className="mt-1 text-[0.6875rem] text-faint">Claude: {why}</p>}
      <div className="mt-2">
        <Field label="Design" hint={AI_DESIGNS.find((d) => d.id === design)?.hint}>
          <Select value={design} onChange={(e) => setDesign(e.target.value)} disabled={generate.isPending} className="h-9 text-sm">
            {AI_DESIGNS.map((d) => (
              <option key={d.id} value={d.id}>{d.name}</option>
            ))}
          </Select>
        </Field>
      </div>
      <div className="mt-2">
        <ImageTextOption value={imageText} onChange={setImageText} disabled={generate.isPending} />
      </div>
      {claudeOn && (
        <label className={clsx('mt-2 flex items-start gap-2 text-xs', (checkBlocked || generate.isPending) && 'opacity-60')}>
          <input
            type="checkbox"
            checked={check && !checkBlocked}
            disabled={Boolean(checkBlocked) || generate.isPending}
            onChange={(e) => setChecking(e.target.checked)}
            className="mt-0.5 accent-[var(--c-accent)]"
          />
          <span>
            <span className="text-ink">Check the picture with Claude</span>
            <span className="block text-faint">
              {checkBlocked
                ? checkBlocked
                : 'Looks for real-looking faces, logos, stray or misspelled words and broken hands. With a problem, it is drawn once more (one more of today’s pictures). About 1–3 cents.'}
            </span>
          </span>
        </label>
      )}
      <Button
        className="mt-2 w-full"
        size="sm"
        variant="primary"
        loading={generate.isPending}
        disabled={Boolean(disabledReason)}
        disabledReason={disabledReason}
        tip={{ title: 'Make a new AI picture', description: 'FLUX.2 draws an illustration of your description in the house style. It is credited as an AI-generated illustration.', effect: 'ai' }}
        icon={<Sparkles className="size-4" />}
        onClick={() => generate.mutate()}
      >
        {generate.isPending ? (willCheck ? 'Making and checking the picture…' : 'Making the picture…') : 'Make picture'}
      </Button>
    </Fold>
  )
}

const REMAKE_IDEAS = ['Turn it into an editorial illustration', 'Remove all text and logos', 'Make it a dusk scene with warm light']

/** Remake the selected image with AI (free Cloudflare Workers AI on the server). */
function RemakeImage({ article, onUpdated }: { article: ArticleDetail; onUpdated: (d: ArticleDetail) => void }) {
  const config = useQuery({ queryKey: ['config'], queryFn: api.config, staleTime: 5 * 60_000 })
  const [instruction, setInstruction] = useState('')
  const [imageText, setImageText] = useState<string | null>(null)
  const current = chosenImage(article)
  const text = instruction.trim()
  const remake = useMutation({
    mutationFn: () => api.remakeImage(article.id, current!.url, text, imageTextToSend(imageText)),
    onSuccess: (d) => {
      onUpdated(d)
      setInstruction('')
      toast.success('New image ready', { description: 'It is now the article image. Click another thumbnail to switch back.' })
    },
    onError: (e: Error) => toast.error("The image wasn't remade", { description: e.message }),
  })
  const notSetUp = config.data && !config.data.keys.ai_image_edit
  const disabledReason = !current
    ? 'Pick an image above first: the remake starts from it.'
    : notSetUp
      ? 'AI remake is not set up. Add a free Cloudflare Workers AI account (CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN, or CLOUDFLARE_ACCOUNTS) on the server.'
      : text.length < 3
        ? 'Describe the change first, for example "make it a dusk scene".'
        : imageTextMissing(imageText)
  return (
    <Fold icon={<Sparkles className="size-4 text-accent" />} title="Remake with AI">
      <p className="mt-1 text-xs text-muted">Starts from the selected image. Say what to change. It can take up to a minute.</p>
      <Textarea
        value={instruction}
        onChange={(e) => setInstruction(e.target.value)}
        rows={2}
        maxLength={400}
        disabled={remake.isPending}
        placeholder="e.g. Make it a wide shot at dusk; remove the logo on the podium"
        aria-label="What should the AI change?"
        className="mt-2 text-sm"
      />
      <div className="mt-2 flex flex-wrap gap-1">
        {REMAKE_IDEAS.map((idea) => (
          <button
            key={idea}
            type="button"
            disabled={remake.isPending}
            onClick={() => setInstruction(idea)}
            className="rounded-md bg-panel-2 px-2 py-0.5 text-[0.6875rem] text-muted transition-colors hover:text-ink disabled:opacity-50"
          >
            {idea}
          </button>
        ))}
      </div>
      <div className="mt-2">
        <ImageTextOption value={imageText} onChange={setImageText} disabled={remake.isPending} />
      </div>
      <Button
        className="mt-3 w-full"
        size="sm"
        variant="primary"
        loading={remake.isPending}
        disabled={Boolean(disabledReason)}
        disabledReason={disabledReason}
        tip={{ title: 'Remake the selected image', description: 'A free AI model edits the picture as you describe. The original stays in the list.', effect: 'ai' }}
        icon={<Sparkles className="size-4" />}
        onClick={() => remake.mutate()}
      >
        {remake.isPending ? 'Remaking, up to a minute…' : 'Remake image'}
      </Button>
      {current && !current.safe && (
        <p className="mt-2 text-[0.6875rem] text-faint">
          A remake of {ownerOf(current)}'s photo is still based on their photo: it keeps their credit and the rights check.
        </p>
      )}
    </Fold>
  )
}

function Feedback({ article, onSave }: { article: ArticleDetail; onSave: (b: Partial<ArticleDetail>) => void }) {
  const [notes, setNotes] = useState(article.reviewer_notes ?? '')
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between">
        <BlockHeading>Your feedback</BlockHeading>
        <div className="flex gap-1">
          {[1, -1].map((r) => {
            const Icon = r === 1 ? ThumbsUp : ThumbsDown
            const label = r === 1 ? 'Good draft' : 'Poor draft'
            return (
              <Tip
                key={r}
                tip={{
                  title: label,
                  description: r === 1 ? 'Rate this draft favorably for prompt feedback.' : 'Flag this draft as needing prompt improvement.',
                }}
              >
                <button
                  aria-label={label}
                  onClick={() => onSave({ rating: article.rating === r ? 0 : r })}
                  className={clsx('grid size-8 place-items-center rounded-lg transition-colors', article.rating === r ? (r === 1 ? 'bg-success/15 text-success' : 'bg-danger/15 text-danger') : 'text-faint hover:bg-panel-2 hover:text-ink')}
                >
                  <Icon className="size-4" />
                </button>
              </Tip>
            )
          })}
        </div>
      </div>
      <Textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} placeholder="Notes for the team or for tuning prompts" className="mt-3 text-[0.8125rem]" />
      {notes !== (article.reviewer_notes ?? '') && (
        <Button
          size="sm"
          className="mt-2"
          tip={{ title: 'Save note', description: 'Store this reviewer note with the draft.' }}
          onClick={() => onSave({ reviewer_notes: notes })}
        >
          Save note
        </Button>
      )}
    </Card>
  )
}

function ReviewSkeleton() {
  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_340px] xl:grid-cols-[minmax(0,1fr)_400px]">
      <Skeleton className="h-[70vh]" />
      <div className="space-y-3"><Skeleton className="h-11" /><Skeleton className="h-36" /><Skeleton className="h-48" /></div>
    </div>
  )
}
