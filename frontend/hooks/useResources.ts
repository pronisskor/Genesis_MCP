import { useEffect, useState } from 'react'
import { api, type ResourceSnapshot } from '../lib/client'
import { pollResourceSnapshots } from '../lib/resource-poll'

export function useResources(enabled: boolean) {
  const [snapshot, setSnapshot] = useState<ResourceSnapshot | null>(null)
  useEffect(() => {
    if (!enabled) return
    return pollResourceSnapshots(signal => api<ResourceSnapshot>('/system/resources', undefined, undefined, signal), setSnapshot)
  }, [enabled])
  return snapshot
}
