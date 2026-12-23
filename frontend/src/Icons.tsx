import type { ReactNode } from 'react'

// Small inline icons drawn on one 16px grid with a single stroke weight, so every
// icon on the page matches. Decorative: callers always pair them with text.

interface IconProps {
  className?: string
}

function Svg({ className, children }: IconProps & { children: ReactNode }) {
  return (
    <svg
      className={`icon${className ? ` ${className}` : ''}`}
      viewBox="0 0 16 16"
      width="1em"
      height="1em"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {children}
    </svg>
  )
}

export function ArrowUp(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" />
    </Svg>
  )
}

export function ArrowDown(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="M8 3v10M3.5 8.5 8 13l4.5-4.5" />
    </Svg>
  )
}

export function AlertIcon(props: IconProps) {
  return (
    <Svg {...props}>
      <circle cx="8" cy="8" r="6.25" />
      <path d="M8 4.75v3.75M8 11.25h.01" />
    </Svg>
  )
}

export function CheckIcon(props: IconProps) {
  return (
    <Svg {...props}>
      <path d="m3.5 8.5 3 3 6-7" />
    </Svg>
  )
}

/** The app mark: three rising bars. */
export function LogoMark(props: IconProps) {
  return (
    <svg
      className={`logo-mark${props.className ? ` ${props.className}` : ''}`}
      viewBox="0 0 24 24"
      width="24"
      height="24"
      aria-hidden="true"
      focusable="false"
    >
      <rect width="24" height="24" rx="6" fill="currentColor" />
      <path d="M7 17v-4M12 17V9M17 17V6" stroke="var(--on-accent)" strokeWidth="2.5" strokeLinecap="round" />
    </svg>
  )
}
