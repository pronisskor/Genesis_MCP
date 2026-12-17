import { app, Menu, type BrowserWindow, type ContextMenuParams, type MenuItemConstructorOptions } from 'electron'
import { readPreferences } from './preferences.js'

export function editItems(params:Pick<ContextMenuParams,'isEditable'|'selectionText'|'editFlags'>,language:'ko'|'en'='ko'):MenuItemConstructorOptions[]{
  const f=params.editFlags
  const label=(ko:string,en:string)=>language==='en'?en:ko
  if(params.isEditable)return [
    {label:label('실행 취소','Undo'),role:'undo',enabled:f.canUndo},{label:label('다시 실행','Redo'),role:'redo',enabled:f.canRedo},{type:'separator'},
    {label:label('잘라내기','Cut'),role:'cut',enabled:f.canCut},{label:label('복사','Copy'),role:'copy',enabled:f.canCopy},{label:label('붙여넣기','Paste'),role:'paste',enabled:f.canPaste},
    {type:'separator'},{label:label('모두 선택','Select all'),role:'selectAll',enabled:f.canSelectAll}]
  return params.selectionText?[{label:label('복사','Copy'),role:'copy',enabled:f.canCopy}]:[]
}
export function registerEditMenu(window:BrowserWindow){
  window.webContents.on('context-menu',(_event,params)=>{const items=editItems(params,readPreferences(app.getPath('userData')).language);if(items.length)Menu.buildFromTemplate(items).popup({window,x:params.x,y:params.y})})
}
