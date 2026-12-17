import type {VideoRequest} from './client'

export function clearSubmittedVideo(current:VideoRequest|null,submitted:VideoRequest):VideoRequest|null{
  if(!current||current.project_id!==submitted.project_id||current.model_id!==submitted.model_id
    ||current.prompt!==submitted.prompt||current.negative_prompt!==submitted.negative_prompt)return current
  return {...current,prompt:'',negative_prompt:''}
}
