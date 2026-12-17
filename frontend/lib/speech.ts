export const genders = { female: ['여성', 'Female'], male: ['남성', 'Male'] } as const
export const ages = { '20s':['20대','20s'], '30s':['30대','30s'], '40s':['40대','40s'], '50s':['50대','50s'], '60s':['60대','60s'], '70s':['70대','70s'] } as const
export const voiceTypes = { natural:['기본','Natural'], soft:['부드러운','Soft'], clear:['또렷한','Clear'], husky:['허스키','Husky'] } as const
export const deliveryStyles = { default:['기본','Default'], bright:['밝게','Bright'], calm:['차분하게','Calm'], whisper:['속삭임','Whisper'], narration:['나레이션','Narration'] } as const
export type VoiceSettings = { gender:keyof typeof genders; age:keyof typeof ages; voice_type:keyof typeof voiceTypes; style_preset:keyof typeof deliveryStyles }
export type Voice = Partial<Omit<VoiceSettings,'age'>> & { id:string; label:string; custom_name?:string; age?:string; mood?:string; created_at:string; audio_id:string; favorite:boolean; transcript?:string }
export const defaultVoiceSettings:VoiceSettings = {gender:'female',age:'40s',voice_type:'natural',style_preset:'default'}
export function voiceSettings(voice:Voice):VoiceSettings {
  const oldAges:Record<string,VoiceSettings['age']> = {young:'20s',middle:'40s',older:'70s'}
  const age = oldAges[voice.age || ''] || voice.age
  return {gender:voice.gender || 'female',age:age && age in ages ? age as VoiceSettings['age'] : '40s',
    voice_type:voice.voice_type || 'natural',style_preset:voice.style_preset || (voice.mood==='bright'?'bright':voice.mood==='calm'?'calm':'default')}
}
