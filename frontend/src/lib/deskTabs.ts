/** The story page's side panel tabs. Anything on the page can open one ("Go to Rewrite", "Choose another"). */
export type DeskTab = 'check' | 'pictures' | 'rewrite' | 'share'

const EVENT = 'newsai:desk-tab'

export const openDeskTab = (tab: DeskTab) => window.dispatchEvent(new CustomEvent<DeskTab>(EVENT, { detail: tab }))

export function onDeskTab(fn: (tab: DeskTab) => void) {
  const on = (e: Event) => fn((e as CustomEvent<DeskTab>).detail)
  window.addEventListener(EVENT, on)
  return () => window.removeEventListener(EVENT, on)
}
