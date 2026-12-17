export function formatPercent(value: unknown): string {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100 ? `${Math.round(value)}%` : '—'
}

export function formatMemory(value: unknown): string {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) return '—'
  return `${(value / 1024 ** 3).toFixed(2)} GiB`
}

export function memoryPercent(used: unknown, total: unknown): number | null {
  if (typeof used !== 'number' || !Number.isFinite(used) || used < 0 ||
      typeof total !== 'number' || !Number.isFinite(total) || total <= 0) return null
  return Math.min(100, 100 * used / total)
}

export function formatTemperature(value: unknown): string {
  return typeof value === 'number' && Number.isFinite(value) && value >= -40 && value <= 200
    ? `${Math.round(value)}°C` : '—'
}
