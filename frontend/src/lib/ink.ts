/** Source inks: every outlet behind a story gets its own colored pencil, so provenance is visible
 * at a glance — on source cards, on claim dots, and in the copied-wording report.
 * Values come from CSS variables (--src-1..5), so they adapt to light and dark themes. */
const INK_COUNT = 5

export function inkFor(index: number): string {
  return `var(--src-${(index % INK_COUNT) + 1})`
}

/** Stable ink for an outlet name (used in lists where order isn't meaningful). */
export function inkForName(name: string): string {
  let h = 0
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0
  return inkFor(h)
}

/** Transparent version of any color, including CSS variables. */
export function alpha(color: string, a: number): string {
  return `color-mix(in srgb, ${color} ${Math.round(a * 100)}%, transparent)`
}
