import type {AppPreferences} from './client'
import {setLanguage} from './i18n'
export const defaultPreferences:AppPreferences={language:'ko',theme:'light',zoom:100,notifications:{completed:true,failed:true,sound:false}}
export function applyPreferences(prefs:AppPreferences){
  setLanguage(prefs.language)
  const theme=prefs.theme==='system'?(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light'):prefs.theme
  document.documentElement.dataset.theme=theme
  document.documentElement.style.colorScheme=theme
  document.documentElement.lang=prefs.language
}
export function watchSystemTheme(prefs:AppPreferences){
  applyPreferences(prefs)
  const query=matchMedia('(prefers-color-scheme: dark)')
  const update=()=>{if(prefs.theme==='system')applyPreferences(prefs)}
  query.addEventListener('change',update)
  return()=>query.removeEventListener('change',update)
}
export async function loadPreferences():Promise<AppPreferences>{
  let prefs=defaultPreferences
  try{prefs=window.genesis?await window.genesis.preferences():JSON.parse(localStorage.getItem('genesis-app-preferences')||'null')||defaultPreferences}catch{/* Keep UI usable if settings are damaged. */}
  applyPreferences(prefs)
  return prefs
}
export async function savePreferences(patch:Partial<AppPreferences>,current:AppPreferences){
  const prefs=window.genesis?await window.genesis.setPreferences(patch):{...current,...patch}
  if(!window.genesis)localStorage.setItem('genesis-app-preferences',JSON.stringify(prefs))
  applyPreferences(prefs)
  return prefs
}
