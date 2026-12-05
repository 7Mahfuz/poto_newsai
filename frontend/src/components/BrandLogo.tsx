/**
 * Potomac24 wordmark. Two transparent PNGs (navy for light theme, ivory for dark) swap with the
 * app's theme, so the logo never sits on a mismatched plate. Size it with a height class.
 */
export function BrandLogo({ className = 'h-8', decorative = false }: { className?: string; decorative?: boolean }) {
  return (
    <span className={`block w-fit ${className}`}>
      <img
        src="/potomac24-logo.png"
        alt={decorative ? '' : 'Potomac24'}
        width={752}
        height={187}
        draggable={false}
        className="h-full w-auto select-none dark:hidden"
      />
      <img
        src="/potomac24-logo-dark.png"
        alt=""
        aria-hidden
        width={752}
        height={187}
        draggable={false}
        className="hidden h-full w-auto select-none dark:block"
      />
    </span>
  )
}
