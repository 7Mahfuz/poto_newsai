import { useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { Clock3, ImageOff } from 'lucide-react'
import { Fragment, useState, type ReactNode } from 'react'
import { api } from '../lib/api'
import type { ArticleDetail, MagazinePost } from '../lib/types'
import { Tip } from './Tooltip'
import { SafeImg } from './ui'

/**
 * The story as readers will see it on potomac24.com: the site's own header, fonts, sizes and order (measured on the
 * live story pages 2026-12-28; the styles are `.site-page` in index.css). It is always light, whatever the app's theme,
 * and follows its own width, so the phone layout shows when it is narrow. Editor-only things stay outside of it.
 */
const SECTIONS = [
  'Community News', 'Entrepreneurship', 'Events & Opportunities', 'Campus360', 'Business', 'Success Stories',
  'Spotlight', 'Lifestyle', 'Jobs', 'Tech – AI', 'Editorial & Opinion',
]

const eastern = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', ...o })
const today = eastern({ weekday: 'long', month: 'short', day: 'numeric', year: 'numeric' })
const day = eastern({ month: 'long', day: 'numeric', year: 'numeric' })
const time = eastern({ hour: 'numeric', minute: '2-digit' })

export function SitePage({ article, full, picture, children }: {
  article: ArticleDetail
  /** The whole page, with the site's Latest News beside the story. */
  full: boolean
  picture: ReactNode
  children: ReactNode
}) {
  const [now] = useState(() => new Date())
  const posted = article.status === 'published' ? article.reviewed_at : null
  const at = new Date(posted ?? article.created_at)
  return (
    <article className="site-page" aria-label="The story as it will look on potomac24.com">
      <div className="site-wrap">
        <div className="site-masthead">
          <span className="site-today">{today.format(now)}</span>
          <img src="/potomac24-logo.png" alt="Potomac24" width={752} height={187} draggable={false} />
        </div>
        <div className="site-nav" aria-hidden>
          {SECTIONS.map((s) => <span key={s}>{s}</span>)}
        </div>
        <Breadcrumb names={article.p24_categories ?? []} />
        <h1>{article.headline}</h1>
        <div className="site-byline">
          <strong>Staff Correspondent</strong>
          <Tip tip={{ title: 'Date on the site', description: posted ? 'When the story was published.' : 'The site shows the time the story is posted. Until then, this is when the draft was written.' }}>
            <span className="site-date">
              <Clock3 aria-hidden /> {day.format(at)} {time.format(at).toLowerCase()}
            </span>
          </Tip>
        </div>
        <div className={clsx('site-columns', full && 'site-columns-full')}>
          <div className="min-w-0">
            {picture}
            {children}
          </div>
          {full && <LatestNews />}
        </div>
      </div>
    </article>
  )
}

/** "Community News | Maryland News": the main category after its parent, as on the site. */
function Breadcrumb({ names }: { names: string[] }) {
  const cats = useQuery({ queryKey: ['p24-categories'], queryFn: api.p24Categories, staleTime: 10 * 60_000 })
  const main = names[0]
  if (!main) return <p className="site-crumb site-missing">No category yet. Choose one under “Filed under”.</p>
  const parent = cats.data?.categories.find((c) => c.name === main)?.parent
  return (
    <p className="site-crumb">
      {[parent, main].filter(Boolean).map((c, i) => <Fragment key={c}>{i > 0 && ' | '}{c}</Fragment>)}
    </p>
  )
}

/** The newest stories on the live site, where the site shows them. */
function LatestNews() {
  const q = useQuery({ queryKey: ['site-latest'], queryFn: () => api.magazinePosts({ per_page: 3 }), staleTime: 10 * 60_000, retry: false })
  const [first, ...rest] = q.data?.items ?? []
  return (
    <aside className="site-latest" aria-label="Latest news on potomac24.com">
      <h2>Latest News</h2>
      {q.isPending && <p className="site-note">Loading the site's newest stories…</p>}
      {(q.isError || (q.data && !first)) && <p className="site-note">The site's newest stories couldn't be loaded. The draft isn't affected.</p>}
      {first && (
        <>
          <LatestStory post={first} lead />
          <div className="site-latest-pair">{rest.map((p) => <LatestStory key={p.id} post={p} />)}</div>
        </>
      )}
    </aside>
  )
}

function LatestStory({ post, lead }: { post: MagazinePost; lead?: boolean }) {
  return (
    <a href={post.link} target="_blank" rel="noreferrer" className={clsx('site-story', lead && 'site-story-lead')}>
      {post.image ? <SafeImg src={post.image} alt="" /> : <span className="site-noimage"><ImageOff className="size-5" /></span>}
      <h3>{post.title}</h3>
      {lead && post.excerpt && <p>{post.excerpt}</p>}
    </a>
  )
}
