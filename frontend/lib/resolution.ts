// Exact areas of the fourteen requested intermediate outputs; round display only.
export const MP_STEPS = [[608,352],[736,416],[864,480],[960,544],[1056,608],[1152,640],[1216,672],[1280,736],[1344,768],[1376,768],[1504,832],[1664,928],[1824,1024],[1920,1088]].map(([w,h])=>w*h/1_000_000)

export function formatMP(value: number): string { return value.toFixed(2) }
export function parseMP(value: string): number | null {
  if (!value.trim()) return null
  const parsed = Number(value)
  return Number.isFinite(parsed) && parsed >= 0.01 && parsed <= 10 ? parsed : null
}
export function stepMP(value: number, direction: 1 | -1): number {
  const ordered=direction===1?MP_STEPS:[...MP_STEPS].reverse()
  return ordered.find(mp=>direction*(mp-value)>1e-9) ?? value
}
