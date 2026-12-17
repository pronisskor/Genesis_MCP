import { t, UiError } from './i18n'
export function isFileDrag(data: Pick<DataTransfer, 'types'>): boolean {
  return Array.from(data.types).includes('Files')
}

export function droppedPhoto(data: Pick<DataTransfer, 'files'>): File {
  if (data.files.length !== 1) throw new UiError('사진을 한 장씩 시작·끝 사진 칸에 넣어주세요.')
  const file = data.files[0]
  if (!/\.(png|jpe?g|webp)$/i.test(file.name)) throw new UiError('PNG, JPG, JPEG, WebP 사진을 넣어주세요.')
  return file
}
