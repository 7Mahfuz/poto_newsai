/** The nearest draft after (step 1) or before (step -1) this one that hasn't been decided yet.
 *  A draft that isn't on the list goes on to the first one that is. */
export function neighbour(ids: number[], done: number[], id: number, step: 1 | -1): number | null {
  const at = ids.indexOf(id)
  if (at < 0 && step < 0) return null
  for (let i = at + step; i >= 0 && i < ids.length; i += step) if (!done.includes(ids[i])) return ids[i]
  return null
}
