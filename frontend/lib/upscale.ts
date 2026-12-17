import { t } from './i18n'
import type { MediaInfo, UpscaleRequest } from './client'

export const operationNames = { image: '이미지 업스케일', interpolate: '영상 프레임 보간', video: '영상 업스케일' }
export const defaultUpscale = (projectId: string): UpscaleRequest => ({ project_id: projectId, operation: 'image', source_id: '', sizing: 'scale', scale: 2, width: 1920, height: 1080, keep_aspect: true, quality: 'high', target_fps: 30 })
export const stepFps = (value:number,direction:1|-1) => Math.min(240,Math.max(1,Math.round(((Number.isFinite(value)?value:30)+direction*30)*1000)/1000))
const rounded = (n: number) => Math.abs(n % 1 - .5) < 1e-8 ? Math.round(n / 2) * 2 : Math.round(n)

export function upscaleSize(request: UpscaleRequest, source: MediaInfo): [number, number] {
  if (request.operation === 'interpolate') return [source.width, source.height]
  const factor = request.sizing === 'scale' ? request.scale : Math.min(request.width / source.width, request.height / source.height)
  let [width, height] = request.sizing === 'size' && !request.keep_aspect ? [request.width, request.height] : [rounded(source.width * factor), rounded(source.height * factor)]
  if (request.operation === 'video') [width, height] = [rounded(width / 2) * 2, rounded(height / 2) * 2]
  return [width, height]
}

export function validUpscaleSettings(value: UpscaleRequest) {
  return value.scale >= 1.01 && value.scale <= 4 && [value.width, value.height].every(n => Number.isInteger(n) && n >= 16 && n <= 16384) && value.target_fps >= 1 && value.target_fps <= 240
}

export function upscaleError(value: UpscaleRequest, source?: MediaInfo) {
  if (!source) return t('원본 파일을 선택하세요.')
  if (source.media_type !== (value.operation === 'image' ? 'image' : 'video')) return t('선택한 작업에 맞는 원본 파일을 선택하세요.')
  if (!validUpscaleSettings(value)) return t('크기와 FPS 입력값을 확인하세요.')
  if (value.operation === 'interpolate') return value.target_fps > (source.fps || 0) ? '' : t('목표 FPS를 원본보다 높게 설정하세요.')
  const [width, height] = upscaleSize(value, source)
  if (width < source.width || height < source.height || width === source.width && height === source.height) return t('최종 크기를 원본보다 크게 설정하세요.')
  if (Math.max(width, height) > 16384 || Math.min(width, height) < 16) return t('최종 크기는 16~16384 픽셀 범위로 설정하세요.')
  if (Math.max(width / source.width, height / source.height) > 4) return t('한 번에 원본의 4배까지 확대할 수 있습니다.')
  return ''
}

export function upscaleEntry(value: UpscaleRequest, source?: MediaInfo) {
  return { kind: 'upscale' as const, title: `${operationNames[value.operation]} · ${source?.name || '원본'}`.slice(0, 120), request: structuredClone(value) }
}
