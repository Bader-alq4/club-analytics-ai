/** A whole-number percent with its sign, e.g. "+18%" or "−20%" (true minus sign). */
export function formatPct(pct: number): string {
  const rounded = Math.round(pct)
  return `${rounded > 0 ? '+' : rounded < 0 ? '−' : ''}${Math.abs(rounded)}%`
}
