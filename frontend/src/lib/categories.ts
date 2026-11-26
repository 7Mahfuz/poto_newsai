import {
  Atom,
  Briefcase,
  Clapperboard,
  Cpu,
  Globe2,
  HeartPulse,
  Landmark,
  Leaf,
  Newspaper,
  Flag,
  Trophy,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

/** The fixed topic list (same order and names as backend/app/services/categories.py). */
export const CATEGORIES: { name: string; icon: LucideIcon }[] = [
  { name: 'US', icon: Flag },
  { name: 'Politics', icon: Landmark },
  { name: 'World', icon: Globe2 },
  { name: 'Business', icon: Briefcase },
  { name: 'Technology', icon: Cpu },
  { name: 'Science', icon: Atom },
  { name: 'Health', icon: HeartPulse },
  { name: 'Climate', icon: Leaf },
  { name: 'Sports', icon: Trophy },
  { name: 'Entertainment', icon: Clapperboard },
  { name: 'General', icon: Newspaper },
]

export const CATEGORY_NAMES = CATEGORIES.map((c) => c.name)

export function categoryMeta(name: string) {
  return CATEGORIES.find((c) => c.name === name) ?? { name, icon: Newspaper }
}
