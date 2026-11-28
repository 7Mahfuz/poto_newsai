// Builds the "News sources we can't collect yet" Word report from the app's own source list, so the
// per-organization table always matches backend/app/data/potomac24_sources.json.
//
// Rebuild after editing the JSON (needs the `docx` npm package; it is not a project dependency):
//   npm install --no-save docx@9
//   node docs/potomac24/build_source_gaps_doc.js backend/app/data/potomac24_sources.json frontend/public/docs/Potomac24-Source-Gaps.docx
const fs = require('fs')
const {
  AlignmentType, BorderStyle, Document, ExternalHyperlink, Footer, Header, HeadingLevel, LevelFormat, Packer,
  PageNumber, Paragraph, ShadingType, Table, TableCell, TableRow, TextRun, WidthType,
} = require('docx')

const [, , jsonPath, outPath] = process.argv
const data = JSON.parse(fs.readFileSync(jsonPath, 'utf8'))
const orgs = data.organizations

const FONT = 'Arial'
const INK = '1F2328'
const MUTED = '57606A'
const ACCENT = 'C2410C'
const LINE = 'D0D7DE'
const HEAD_FILL = 'F3EFE8'
const PAGE_W = 12240
const MARGIN = 1080 // 0.75"
const CONTENT_W = PAGE_W - 2 * MARGIN // 10080

const count = (pred) => orgs.filter(pred).length
const linkCount = orgs.reduce((n, o) => n + Object.keys(o.links).length, 0)
const withFeeds = count((o) => o.feeds.length > 0)
const reliable = count((o) => o.feeds.some((f) => f.quality === 'ready'))
const feedCount = orgs.reduce((n, o) => n + o.feeds.length, 0)
const has = (k) => orgs.filter((o) => o.links[k]).map((o) => o.name)
const yt = has('youtube')
const fb = has('facebook')
const li = has('linkedin')
const mentionFeeds = orgs.reduce((n, o) => n + o.feeds.filter((f) => f.channel === 'mentions').length, 0)

// ---------- helpers ----------
const t = (text, opts = {}) => new TextRun({ text, font: FONT, ...opts })
const p = (children, opts = {}) =>
  new Paragraph({ children: typeof children === 'string' ? [t(children)] : children, spacing: { after: 120, line: 276 }, ...opts })
const h1 = (text) => new Paragraph({ heading: HeadingLevel.HEADING_1, children: [t(text)] })
const h2 = (text) => new Paragraph({ heading: HeadingLevel.HEADING_2, children: [t(text)] })
const bullet = (children, level = 0) =>
  new Paragraph({ numbering: { reference: 'bullets', level }, children: typeof children === 'string' ? [t(children)] : children, spacing: { after: 60, line: 276 } })
const numbered = (children) =>
  new Paragraph({ numbering: { reference: 'steps', level: 0 }, children: typeof children === 'string' ? [t(children)] : children, spacing: { after: 80, line: 276 } })
const link = (text, url) => new ExternalHyperlink({ link: url, children: [t(text, { color: '0B57D0', underline: {} })] })
const label = (text) => t(text, { bold: true })

const border = { style: BorderStyle.SINGLE, size: 4, color: LINE }
const borders = { top: border, bottom: border, left: border, right: border }

function table(widths, header, rows) {
  const cell = (content, w, isHead) =>
    new TableCell({
      width: { size: w, type: WidthType.DXA },
      borders,
      shading: isHead ? { fill: HEAD_FILL, type: ShadingType.CLEAR, color: 'auto' } : undefined,
      margins: { top: 80, bottom: 80, left: 110, right: 110 },
      children: (Array.isArray(content) ? content : [content]).map((c) =>
        c instanceof Paragraph
          ? c
          : new Paragraph({ spacing: { after: 0, line: 252 }, children: [t(String(c), { size: 18, bold: isHead, color: isHead ? INK : undefined })] }),
      ),
    })
  return new Table({
    width: { size: widths.reduce((a, b) => a + b, 0), type: WidthType.DXA },
    columnWidths: widths,
    rows: [
      new TableRow({ tableHeader: true, children: header.map((h, i) => cell(h, widths[i], true)) }),
      ...rows.map((r) => new TableRow({ cantSplit: true, children: r.map((c, i) => cell(c, widths[i], false)) })),
    ],
  })
}
// A small paragraph for multi-run table cells.
const cp = (children) => new Paragraph({ spacing: { after: 0, line: 252 }, children: children.map((c) => (typeof c === 'string' ? t(c, { size: 18 }) : c)) })
const cb = (text) => t(text, { size: 18, bold: true })
const spacer = () => new Paragraph({ spacing: { after: 120 }, children: [] })

// ---------- content ----------
const children = []

children.push(
  new Paragraph({ spacing: { after: 60 }, children: [t('POTOMAC24 · NEWSAI', { size: 18, color: ACCENT, bold: true, characterSpacing: 40 })] }),
  new Paragraph({ heading: HeadingLevel.TITLE, children: [t("News sources we can't collect yet")] }),
  p([t('What each gap needs (an API key, a paid service or the organization’s permission) and roughly what it costs.', { color: MUTED, size: 24 })], { spacing: { after: 80 } }),
  p([t(`Based on live tests of the Potomac24 test source list on ${data.checked_on}.`, { color: MUTED, size: 20 })], {
    spacing: { after: 240 },
    border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: LINE, space: 8 } },
  }),
)

children.push(
  h1('Where we stand'),
  p([
    t(`The test list has ${orgs.length} organizations and ${linkCount} links. NewsAI can now collect reliably from `),
    label(`${reliable} of the ${orgs.length} organizations`),
    t(`, and partly from ${withFeeds - reliable} more, through ${feedCount} feeds: their own news feeds, news about them from other outlets, and event listings. Each feed was tested live with NewsAI’s fetcher and returned items.`),
  ]),
  p('What is left falls into seven gaps. Three are free and can start now. Two need a paid service before launch. Facebook needs Meta’s approval, and LinkedIn has no approved route at all.'),
)

children.push(
  h2('The gaps at a glance'),
  table(
    [1900, 1700, 2700, 1880, 1900],
    ['Gap', 'Affects', 'What it needs', 'Cost', 'Recommendation'],
    [
      ['YouTube channels', `${yt.length} organizations`, 'A YouTube Data API key from Google Cloud', 'Free (10,000 units a day; checking a channel costs about 1)', 'Do now'],
      ['Websites that block us', 'TEDCO, UMBC, Pava Center, Visit Baltimore, AllEvents, MTC calendar', 'The organization’s permission, or their email newsletter', 'Free', 'Do now'],
      ['News mentions source', `${mentionFeeds} feeds that use Bing News RSS`, 'A licensed news API for commercial use', 'Roughly $200 to $450 a month (reported)', 'Decide before launch'],
      ['Regional events', 'Eventbrite (MD, VA, PA, DC)', 'A licensed events data source', 'Paid; PredictHQ is quote-based', 'Decide before launch'],
      ['Facebook pages', `${fb.length} organizations`, 'Meta app approved for Page Public Content Access', 'Free, but approval is slow and not guaranteed', 'Apply, then follow by hand meanwhile'],
      ['LinkedIn pages', `${li.length} organizations`, 'No route: LinkedIn only lets page admins read posts', 'Not available', 'Follow by hand'],
      ['Connectpreneur', '1 organization', 'Their website is hacked (spam posts)', 'Free', 'Tell them; use their newsletter'],
    ],
  ),
  spacer(),
)

// ---- details ----
children.push(h1('Each gap in detail'))

children.push(
  h2('1. YouTube channels'),
  p([label('Why we can’t today. '), t('YouTube’s robots.txt tells automated readers to stay away from its channel feeds, and our fetcher follows those rules.')]),
  p([label('What it needs. '), t('A free YouTube Data API v3 key from a Google Cloud project. The default allowance is 10,000 units a day. Listing a channel’s latest uploads costs 1 unit per call, so checking all six channels every hour uses about 150 units a day. Avoid the search endpoint, which costs 100 units per call.')]),
  p([label('Effort. '), t('About one day of development: a new "youtube" source type that reads each channel’s uploads list. The video title and description become the story material.')]),
  p([label('Channels affected: '), t(yt.join(', ') + '.')]),
)

children.push(
  h2('2. Websites that block automated requests'),
  p([label('Why we can’t today. '), t('These sites answer our requests with HTTP 403 ("forbidden"). This is usually a firewall setting that turns away anything that isn’t a regular browser. Our fetcher identifies itself honestly and respects these blocks.')]),
  p([label('Free options, in order of preference:')], { spacing: { after: 60 } }),
  bullet([label('Ask for access. '), t('Most of these organizations want press coverage. Ask their communications office for an RSS feed or to allow our crawler, and give them the user-agent name we send. One email per organization.')]),
  bullet([label('Subscribe to their newsletters. '), t('Organizations like these usually run an email newsletter or a press-release list. Where they do, a dedicated inbox (for example news-intake@ on our own domain) could feed the pipeline automatically. That is about 2 to 3 days of development, using the Gmail API or an inbound-email service, and costs little or nothing. We have not yet checked which of them offer one.')]),
  bullet([label('Use coverage from other outlets. '), t('Already in place for TEDCO, UMBC and the Pava Center (see gap 3).')]),
  p([label('Paid scraping services. '), t('Services such as ScrapingBee (reported from about $49 a month) and Zyte (usage-based) route requests through browser-like proxies and can often get past these blocks. We don’t recommend them without the site’s permission: they override the site’s own decision to block bots and can breach its terms of use.')], { spacing: { before: 60, after: 120 } }),
)

children.push(
  h2('3. The source for "news mentions"'),
  p([label('What we use now. '), t(`${mentionFeeds} feeds pull news about each organization from Bing News search results in RSS form. This works well and is free, which is why the blocked organizations still have coverage.`)]),
  p([label('The risk. '), t('Microsoft retired its paid Bing Search APIs on 11 August 2025. The free RSS view has no current published terms; an older notice limited it to personal, non-commercial use. It could stop or change without warning, and it is unclear whether a commercial news site may rely on it.')]),
  p([label('What it needs for launch. '), t('A licensed news API that permits commercial use. Reported prices (please confirm on each vendor’s page):')], { spacing: { after: 60 } }),
  bullet([label('NewsData.io: '), t('free tier for testing; paid plans reported from about $200 a month.')]),
  bullet([label('NewsAPI.org: '), t('the free tier is for development only; the Business plan is reported at about $449 a month.')]),
  bullet([label('GNews: '), t('the free tier is non-commercial; paid plans are reported as cheaper than NewsAPI.org.')]),
  p([label('Effort. '), t('About 1 to 2 days to add a source type for the chosen API. The organization queries already exist.')], { spacing: { before: 60, after: 120 } }),
)

children.push(
  h2('4. Regional events (Eventbrite and AllEvents)'),
  p([label('What we use now. '), t('NewsAI reads the event data that Eventbrite builds into its public city pages for search engines (Baltimore, Washington, Arlington and Philadelphia), keeping only events in MD, VA, PA and DC. It works, but it reads public pages, not an official API.')]),
  p([label('Why there is no official route. '), t('Eventbrite shut down its public event-search API in 2019–2020. Its API now only returns events for organizers or venues you already know. AllEvents refuses all our requests.')]),
  p([label('Options:')], { spacing: { after: 60 } }),
  bullet([label('PredictHQ: '), t('a licensed events API with search by location and date. Pricing is by quote and depends on the number of cities; there is a free trial.')]),
  bullet([label('SerpApi (Eventbrite search endpoint): '), t('paid, and it also reads public pages, so it carries the same terms question.')]),
  bullet([label('Keep the current reader for testing, '), t('and confirm with Eventbrite whether reading public listings is acceptable for a news site.')]),
)

children.push(
  h2('5. Facebook pages'),
  p([label('Why we can’t today. '), t('Facebook requires a login to see page posts, and its terms forbid scraping. Meta shut down CrowdTangle in August 2024; its replacement, the Meta Content Library, is only open to academic and nonprofit researchers.')]),
  p([label('What it needs. '), t('A Meta developer app approved for the "Page Public Content Access" feature, which allows reading public posts on pages we don’t manage. This means business verification and an app review in which we explain the use case. It is free, but it can take weeks and approval is not guaranteed.')]),
  p([label('Pages affected: '), t(fb.join(', ') + '.')]),
)

children.push(
  h2('6. LinkedIn pages'),
  p([label('Why we can’t. '), t('LinkedIn’s API only lets an app read posts from company pages where the signed-in person is an administrator. There is no approved way to read other organizations’ pages, and scraping breaks LinkedIn’s terms. LinkedIn enforces this: it sued the data company Proxycurl in January 2025, and Proxycurl shut down that July.')]),
  p([label('What we can do. '), t('Follow these pages by hand, or ask the organizations to send us their announcements directly. Most LinkedIn posts repeat what is already on their websites or in their newsletters.')]),
  p([label('Pages affected: '), t(`${li.length} of ${orgs.length} organizations.`)]),
)

children.push(
  h2('7. Connectpreneur'),
  p('The connectpreneur.org news feed is full of casino and betting spam, which suggests the site has been hacked. We deliberately left it out of the source list. It is worth letting them know. Until it is cleaned up, their YouTube channel (through gap 1) or a newsletter, if they have one, are the safer sources.'),
)

// ---- per organization ----
const NEXT = {
  tedco: 'Ask for RSS or access; newsletter if offered; YouTube API.',
  'md-tech-council': 'Members calendar is blocked; ask for access. YouTube API.',
  'md-commerce': 'Ask for a press-release RSS feed; YouTube API.',
  medco: 'No news on its site; rely on mentions from a licensed news API.',
  mcedc: 'YouTube API. Nothing else needed.',
  'my-next-raise': 'Nothing else needed.',
  connectpreneur: 'Tell them the site is hacked; YouTube API.',
  'innovation-maryland': 'Very little content; their newsletter if they have one.',
  'bwtech-umbc': 'Programs page is blocked; ask for access or use a newsletter if offered.',
  'tammi-thomas': 'Follow by hand; check that each mention is the right person.',
  'pava-center': 'Ask JHU for access; newsletter if offered.',
  umbc: 'Ask the UMBC news office for access; YouTube API.',
  'visit-baltimore': 'Ask for access; their event sitemaps would then work.',
  'baltimore-fishbowl': 'Confirm reuse rights for text and photos in writing.',
  eventbrite: 'Choose a licensed events source, or confirm Eventbrite’s terms.',
  allevents: 'Blocked; Eventbrite covers the same region.',
}
const CH = { website: 'website', news: 'own news', events: 'events', mentions: 'mentions', linkedin: 'LinkedIn', facebook: 'Facebook', youtube: 'YouTube' }
const rows = orgs.map((o) => {
  const now = o.feeds.length
    ? o.feeds.map((f) => (f.channel === 'mentions' ? 'News mentions' : f.channel === 'events' ? f.label.replace(/^Business events: /, 'Events: ') : 'Own news feed') + (f.quality === 'partial' ? ' (partial)' : '')).join('; ')
    : 'Nothing yet'
  // Social verdicts are added by the API, not stored in the JSON: a listed social link is always missing.
  const missing = Object.entries(o.capabilities).filter(([, c]) => c.level === 'no').map(([k]) => CH[k])
  for (const k of ['linkedin', 'facebook', 'youtube']) if (o.links[k]) missing.push(CH[k])
  return [o.name, now, missing.length ? missing.join(', ') : '—', NEXT[o.id] || '']
})
children.push(
  h1('Organization by organization'),
  p([t('"Still missing" lists the channels we tried and can’t collect from today, including every listed social profile.', { color: MUTED })]),
  table([2300, 2500, 2200, 3080], ['Organization', 'Collecting now', 'Still missing', 'Next step'], rows),
  spacer(),
)

// ---- plan ----
children.push(
  h1('Suggested order'),
  numbered([label('This week (free). '), t('Create the YouTube API key. Email the communications offices of TEDCO, UMBC, the Pava Center, Visit Baltimore and the Maryland Department of Commerce asking for RSS access. Check which of them offer newsletters and subscribe a shared inbox. Tell Connectpreneur their site is hacked.')]),
  numbered([label('Before launch (paid). '), t('Pick a licensed news API to replace the Bing News RSS feeds, and pick an events source or get Eventbrite’s confirmation. Confirm Baltimore Fishbowl’s reuse terms.')]),
  numbered([label('In parallel (slow). '), t('Apply for Meta’s Page Public Content Access.')]),
  numbered([label('Ongoing. '), t('Follow LinkedIn by hand.')]),
)

// ---- sources ----
const SOURCES = [
  ['YouTube Data API quota costs', 'https://developers.google.com/youtube/v3/determine_quota_cost'],
  ['Meta: Page Public Content Access', 'https://developers.facebook.com/docs/features-reference/page-public-content-access'],
  ['LinkedIn Community Management API overview', 'https://learn.microsoft.com/en-us/linkedin/marketing/community-management/community-management-overview'],
  ['LinkedIn: lawsuit against Proxycurl resolved', 'https://news.linkedin.com/2025/LinkedInWinsLegalBattleToProtectMemberData'],
  ['Microsoft: Bing Search API retirement', 'https://learn.microsoft.com/en-us/lifecycle/announcements/bing-search-api-retirement'],
  ['NewsAPI.org pricing', 'https://newsapi.org/pricing'],
  ['NewsData.io pricing (G2)', 'https://www.g2.com/products/algodom-media-llp-newsdata-io-news-api/pricing'],
  ['Eventbrite: Event Search API shut down', 'https://groups.google.com/g/eventbrite-api/c/FT2MsDswdrA'],
  ['PredictHQ pricing', 'https://www.predicthq.com/pricing'],
  ['SerpApi Eventbrite search', 'https://serpapi.com/eventbrite-search-api'],
  ['TechCrunch: CrowdTangle shutdown and replacement', 'https://techcrunch.com/2024/08/15/meta-shut-down-crowdtangle-a-tool-for-tracking-disinformation-heres-how-its-replacement-compares'],
  ['Zyte pricing', 'https://zyte.com/pricing'],
]
children.push(
  h1('Sources'),
  p([t(`Checked on ${data.checked_on}. Prices marked "reported" come from third-party listings; confirm them on the vendor’s own page before buying.`, { color: MUTED })]),
  ...SOURCES.map(([name, url]) => bullet([link(name, url)])),
)

// ---------- document ----------
const doc = new Document({
  creator: 'NewsAI',
  title: "Potomac24: news sources we can't collect yet",
  styles: {
    default: { document: { run: { font: FONT, size: 21, color: INK } } },
    paragraphStyles: [
      { id: 'Title', name: 'Title', basedOn: 'Normal', next: 'Normal', run: { font: FONT, size: 44, bold: true, color: INK }, paragraph: { spacing: { before: 0, after: 80 }, keepNext: true } },
      { id: 'Heading1', name: 'Heading 1', basedOn: 'Normal', next: 'Normal', quickFormat: true, run: { font: FONT, size: 30, bold: true, color: INK }, paragraph: { spacing: { before: 320, after: 120 }, keepNext: true, outlineLevel: 0 } },
      { id: 'Heading2', name: 'Heading 2', basedOn: 'Normal', next: 'Normal', quickFormat: true, run: { font: FONT, size: 24, bold: true, color: ACCENT }, paragraph: { spacing: { before: 240, after: 80 }, keepNext: true, outlineLevel: 1 } },
    ],
  },
  numbering: {
    config: [
      { reference: 'bullets', levels: [{ level: 0, format: LevelFormat.BULLET, text: '•', alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 540, hanging: 270 } } } }] },
      { reference: 'steps', levels: [{ level: 0, format: LevelFormat.DECIMAL, text: '%1.', alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 540, hanging: 360 } } } }] },
    ],
  },
  sections: [
    {
      properties: { page: { size: { width: PAGE_W, height: 15840 }, margin: { top: MARGIN, bottom: MARGIN, left: MARGIN, right: MARGIN } } },
      headers: { default: new Header({ children: [new Paragraph({ alignment: AlignmentType.RIGHT, children: [t('Potomac24 · source gaps', { size: 16, color: MUTED })] })] }) },
      footers: {
        default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.RIGHT, children: [t('Page ', { size: 16, color: MUTED }), new TextRun({ children: [PageNumber.CURRENT], font: FONT, size: 16, color: MUTED })] })] }),
      },
      children,
    },
  ],
})

Packer.toBuffer(doc).then((buf) => {
  fs.writeFileSync(outPath, buf)
  console.log('wrote', outPath, buf.length, 'bytes')
})
