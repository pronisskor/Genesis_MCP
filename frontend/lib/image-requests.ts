import type {ImageRequest,Health} from './client'

export function validImageDraft(value:ImageRequest):boolean {
 return [value.width,value.height].every(n=>Number.isInteger(n)&&n>=256&&n<=2048&&n%16===0)
  && Number.isSafeInteger(value.seed)&&value.seed>=0
  && Number.isInteger(value.num_steps)&&value.num_steps>=1&&value.num_steps<=50
}

export function validImageRequest(value:ImageRequest):boolean {
 return validImageDraft(value)&&!!value.prompt.trim()
}

export function selectedImageReady(health:Health,_value?:ImageRequest|null):boolean {
 return health.image_ready
}
