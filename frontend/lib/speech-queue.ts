import type { VoiceSettings } from './speech'

export type SpeechRequest = VoiceSettings & { project_id: string; mode: 'speech'; text: string; voice_id?: string; style?: string; clone_mode?: 'reference' | 'continuation' }
export type SpeechClip = { id: string; name?: string; text: string; voice_id: string; created_at: string; duration: number; request?: SpeechRequest }
export type SpeechQueueItem = {
  id: string; created_at: string; state: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled'
  request: SpeechRequest; job_id: string | null; output_id: string | null; voice_id: string | null; error: string | null
}
export type SpeechQueueSnapshot = { items: SpeechQueueItem[]; state: 'idle' | 'running' | 'stopping'; current_id: string | null; error: string | null; hidden_output_ids?: string[] }
export type SpeechQueueFilter = 'all' | 'pending' | 'completed'
export const emptySpeechQueue: SpeechQueueSnapshot = { items: [], state: 'idle', current_id: null, error: null }
export function speechQueueCounts(queue: SpeechQueueSnapshot, clips: SpeechClip[]) {
  const hidden = new Set(queue.hidden_output_ids || [])
  const historic = clips.filter(clip => !hidden.has(clip.id) && !queue.items.some(item => item.output_id === clip.id))
  return { historic, all: queue.items.length + historic.length, pending: queue.items.filter(item => item.state !== 'completed').length,
    completed: queue.items.filter(item => item.state === 'completed').length + historic.length }
}
