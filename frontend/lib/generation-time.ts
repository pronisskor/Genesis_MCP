export function validSeconds(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0
}

export function formatDuration(value: unknown): string | null {
  if (!validSeconds(value)) return null
  const seconds = Math.floor(value), hours = Math.floor(seconds / 3600)
  const minutes = Math.floor(seconds / 60) % 60, remainder = String(seconds % 60).padStart(2, '0')
  return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${remainder}` : `${minutes}:${remainder}`
}

type TimedJob = { id: string; state?: string; elapsed_seconds?: number | null }
const terminal = new Set(['completed', 'failed', 'cancelled'])

// Use server duration, then a local monotonic clock between replies. A new job
// resets the anchor; a terminal reply freezes its authoritative server duration.
export class ElapsedClock {
  private id = ''
  private base: number | null = null
  private at = 0
  private stopped = true
  private server: number | null = null
  private state = ''
  observe(job: TimedJob, now: number) {
    const server = validSeconds(job.elapsed_seconds) ? job.elapsed_seconds : null
    if (job.id === this.id && server === this.server && job.state === this.state) return
    const prior = this.seconds(now), sameJob = job.id === this.id
    this.stopped = terminal.has(job.state || '')
    this.base = server === null ? null : sameJob && !this.stopped && prior !== null ? Math.max(server, prior) : server
    this.id = job.id; this.server = server; this.state = job.state || ''; this.at = now
  }
  seconds(now: number): number | null {
    return this.base === null ? null : this.base + (this.stopped ? 0 : Math.max(0, now - this.at) / 1000)
  }
}

export function resultDuration(metadata: Record<string, unknown> | undefined): number | null {
  const timing = metadata?.generation_timing
  if (!timing || typeof timing !== 'object' || Array.isArray(timing)) return null
  const value = (timing as Record<string, unknown>).request_to_saved_seconds
  return validSeconds(value) ? value : null
}

export function resultName(path: string, metadata?: Record<string, unknown>): string {
  const basename = path.replace(/\\/g, '/').split('/').pop() || ''
  const name = metadata?.result_name
  return typeof name === 'string' && name === basename ? name : basename
}
