import fs from 'node:fs'
import path from 'node:path'
import {randomUUID} from 'node:crypto'
import {isTheme} from './appearance.js'

export interface AppPreferences {
  language:'ko'|'en'
  theme:'light'|'dark'|'system'
  zoom:number
  notifications:{completed:boolean;failed:boolean;sound:boolean}
}
const defaults:AppPreferences={language:'ko',theme:'dark',zoom:100,notifications:{completed:true,failed:true,sound:false}}
function valid(value:unknown):value is AppPreferences {
  if(!value||typeof value!=='object'||Array.isArray(value))return false
  const v=value as AppPreferences,n=v.notifications
  return Object.keys(v).every(k=>['language','theme','zoom','notifications'].includes(k))&&
    ['ko','en'].includes(v.language)&&['light','dark','system'].includes(v.theme)&&
    Number.isInteger(v.zoom)&&v.zoom>=80&&v.zoom<=125&&!!n&&typeof n==='object'&&
    Object.keys(n).length===3&&['completed','failed','sound'].every(k=>typeof n[k as keyof typeof n]==='boolean')
}
export function readPreferences(root:string):AppPreferences {
  try{
    const saved:unknown=JSON.parse(fs.readFileSync(path.join(root,'app-preferences.json'),'utf8'))
    if(valid(saved))return saved
  }catch(error){if(!(error instanceof SyntaxError)&& (error as NodeJS.ErrnoException).code!=='ENOENT')throw error}
  let theme=defaults.theme
  try{const legacy=JSON.parse(fs.readFileSync(path.join(root,'appearance.json'),'utf8'));if(isTheme(legacy?.theme))theme=legacy.theme}catch{/* Keep legacy file untouched. */}
  return {...defaults,theme,notifications:{...defaults.notifications}}
}
export function writePreferences(root:string,patch:unknown):AppPreferences {
  if(!patch||typeof patch!=='object'||Array.isArray(patch))throw Error('설정 값을 확인하세요.')
  const p=patch as Partial<AppPreferences>
  if(Object.keys(p).some(k=>!['language','theme','zoom','notifications'].includes(k)))throw Error('지원하지 않는 설정입니다.')
  if('notifications' in p&&(!p.notifications||typeof p.notifications!=='object'||Array.isArray(p.notifications)))throw Error('알림 설정을 확인하세요.')
  const current=readPreferences(root)
  const next={...current,...p,notifications:p.notifications?{...current.notifications,...p.notifications}:current.notifications}
  if(!valid(next))throw Error('설정 값을 확인하세요.')
  fs.mkdirSync(root,{recursive:true})
  const temporary=path.join(root,'.preferences-'+randomUUID()+'.tmp')
  try{fs.writeFileSync(temporary,JSON.stringify(next)+'\n',{encoding:'utf8',flag:'wx'});fs.renameSync(temporary,path.join(root,'app-preferences.json'))}
  finally{fs.rmSync(temporary,{force:true})}
  return next
}
