import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import type { Role } from './types'

/** Who is signed in. Read from the server, so a changed role shows up without signing in again. */
export const useMe = () => useQuery({ queryKey: ['me'], queryFn: api.me, staleTime: 60_000, refetchOnWindowFocus: true })

/** Whether the server can send emails (Resend is set up). */
export const useCanEmail = () => useQuery({ queryKey: ['auth-options'], queryFn: api.authOptions, staleTime: 300_000 }).data?.email ?? false

export const canManageUsers = (role: Role | undefined) => role === 'master' || role === 'admin'

/** The roles someone may see and give. An admin is never told about master admins. */
export const rolesFor = (role: Role | undefined): Role[] => (role === 'master' ? ['user', 'admin', 'master'] : ['user', 'admin'])

export const ROLE_LABEL: Record<Role, string> = { master: 'Master admin', admin: 'Admin', user: 'User' }

export const ROLE_HELP: Record<Role, string> = {
  user: 'Everything in the newsroom. Cannot manage users.',
  admin: 'Everything in the newsroom, and can add and manage admins and users.',
  master: 'Sees and manages everyone. Admins and users never see this account.',
}

export const MIN_PASSWORD = 10

/** A strong password that is easy to read out: no look-alike characters, in groups of four. */
export function makePassword(): string {
  const letters = 'abcdefghjkmnpqrstuvwxyz23456789' // 31
  const out: string[] = []
  while (out.length < 16) {
    const [n] = crypto.getRandomValues(new Uint8Array(1))
    if (n < 248) out.push(letters[n % 31]) // 248 = 8 × 31: every character equally likely
  }
  return out.join('').replace(/(.{4})(?=.)/g, '$1-')
}
