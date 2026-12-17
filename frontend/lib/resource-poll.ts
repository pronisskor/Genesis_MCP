// A pending transport must stop displaying the last successful sample as current.
export function pollResourceSnapshots<T>(read: (signal: AbortSignal) => Promise<T>, receive: (value: T | null) => void,
  { intervalMs = 1000, timeoutMs = 5000 } = {}) {
  let live = true, timer: ReturnType<typeof setTimeout> | undefined, deadline: ReturnType<typeof setTimeout> | undefined
  let controller: AbortController | undefined
  async function poll() {
    const request = new AbortController()
    controller = request
    deadline = setTimeout(() => {
      request.abort()
      if (live) receive(null)
    }, timeoutMs)
    try {
      const value = await read(request.signal)
      if (live && !request.signal.aborted) receive(value)
    } catch {
      if (live) receive(null)
    } finally {
      clearTimeout(deadline)
      if (live) timer = setTimeout(() => void poll(), intervalMs)
    }
  }
  void poll()
  return () => { live = false; clearTimeout(timer); clearTimeout(deadline); controller?.abort() }
}
