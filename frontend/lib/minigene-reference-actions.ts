import type * as React from 'react'

export type ReferenceAction = 'reveal'|'copy-image'|'copy-name'|'copy-path'
type Reply = {ok: boolean; code?: string; bytes?: ArrayBuffer}|void
type Bridge = {referenceFileAction?: (projectId: string, index: number, action: ReferenceAction|'image-bytes', png?: ArrayBuffer) => Promise<Reply>}

export function referenceActionMessage(code: string, english = false) {
  const messages: Record<string, [string, string]> = {
    missing: ['사진 파일을 찾을 수 없습니다. 프로젝트를 다시 열고 확인해 주세요.', 'Photo not found. Reopen the project and try again.'],
    invalid: ['프로젝트 사진을 확인할 수 없습니다. 프로젝트를 다시 열어 주세요.', 'Unable to verify this photo. Reopen the project.'],
    'too-large': ['사진이 너무 커서 복사할 수 없습니다. 파일 위치를 열어 확인해 주세요.', 'This photo is too large to copy. Open its file location.'],
    busy: ['사진 메뉴를 처리 중입니다. 잠시 후 다시 시도해 주세요.', 'A photo action is in progress. Please try again shortly.'],
    failed: ['사진 메뉴를 처리하지 못했습니다. 다시 시도해 주세요.', 'Unable to complete the photo action. Please try again.'],
  }
  return (messages[code] || messages.failed)[english ? 1 : 0]
}

// React is supplied by the preserved SDK so it keeps its original React instance.
export function createReferenceActionHook(R: Pick<typeof React, 'useRef'|'useState'|'useEffect'>) {
  return function useReferenceAction(projectId: string, onError: (message: string) => void) {
    const lock = R.useRef(false), alive = R.useRef(true), current = R.useRef(projectId)
    const last = R.useRef<{projectId: string; index: number; action: ReferenceAction}|null>(null)
    const [pending, setPending] = R.useState(false)
    const [failed, setFailed] = R.useState(false)
    current.current = projectId
    R.useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
    async function run(index: number, action: ReferenceAction) {
      if (lock.current) return
      lock.current = true
      const owner = projectId
      last.current = {projectId: owner, index, action}
      setPending(true)
      setFailed(false)
      onError('')
      try {
        const bridge = window.genesis as Bridge|undefined
        if (!bridge?.referenceFileAction) throw new Error('failed')
        let png: ArrayBuffer|undefined
        if (action === 'copy-image') {
          const source = await bridge.referenceFileAction(owner, index, 'image-bytes')
          if (!source?.ok || !(source.bytes instanceof ArrayBuffer)) throw new Error(source?.code || 'failed')
          const bitmap = await createImageBitmap(new Blob([source.bytes]))
          try {
            if (!bitmap.width || !bitmap.height || bitmap.width * bitmap.height > 1e8) throw new Error('too-large')
            const canvas = document.createElement('canvas')
            canvas.width = bitmap.width; canvas.height = bitmap.height
            const context = canvas.getContext('2d')
            if (!context) throw new Error('failed')
            context.drawImage(bitmap, 0, 0)
            const blob = await new Promise<Blob>((resolve, reject) => canvas.toBlob(value => value ? resolve(value) : reject(new Error('failed')), 'image/png'))
            png = await blob.arrayBuffer()
          } finally { bitmap.close() }
        }
        const reply = await bridge.referenceFileAction(owner, index, action, png)
        if (reply && !reply.ok) throw new Error(reply.code || 'failed')
      } catch (error) {
        if (alive.current && current.current === owner) {
          setFailed(true)
          onError(referenceActionMessage(error instanceof Error ? error.message : 'failed', document.documentElement.lang === 'en'))
        }
      } finally {
        lock.current = false
        if (alive.current) setPending(false)
      }
    }
    return {pending, run, canRetry: failed && last.current?.projectId === projectId,
      retry: () => { const attempt = last.current; if (attempt?.projectId === projectId) return run(attempt.index, attempt.action) }}
  }
}
