import {ipcMain,type BrowserWindow} from 'electron'
import fs from 'node:fs'
import path from 'node:path'
import os from 'node:os'
import {pathToFileURL} from 'node:url'
import type {McpPaths} from './mcp-context.js'
import type {Connection} from './backend-process.js'
type Registration={nodeStatus:(paths:object)=>boolean;storeConnection:(paths:object,id:string,token:string)=>Promise<unknown>;describeConnection:(paths:object,id:string)=>{server_id:string;toml:string};probeConnection:(paths:object,id:string)=>Promise<unknown>;forgetConnection:(paths:object,id:string)=>unknown}
export function registerMcpSetup(window:BrowserWindow,getPaths:()=>McpPaths,connection:Connection,options:{codexConfig?:string}={}){
  let changing=false
  ipcMain.handle('genesis:mcp-setup',async(event,raw:unknown)=>{
    if(event.sender!==window.webContents||event.senderFrame!==window.webContents.mainFrame)throw Error('앱의 MCP 연결 화면에서 진행해 주세요.')
    const body=raw as Record<string,unknown>
    if(!body||typeof body!=='object'||Object.keys(body).some(key=>!['action','id','token'].includes(key))||typeof body.action!=='string'||!['enable','disable','status','store','describe','probe','forget','register','unregister'].includes(body.action))throw Error('연결 작업을 확인하세요.')
    const selected=getPaths(),codeRoot=selected.packaged?selected.resourcesRoot||path.join(selected.installationRoot,'resources'):selected.installationRoot
    const module=await import(pathToFileURL(path.join(codeRoot,'mcp/registration/connection.mjs')).href) as Registration
    const file=options.codexConfig||path.join(process.env.CODEX_HOME||path.join(os.homedir(),'.codex'),'config.toml')
    if(body.action==='enable'||body.action==='disable'){
      if(changing||Object.keys(body).length!==1)throw Error('연결 작업을 확인하세요.')
      changing=true
      try{
        const {changeAccess}=await import(pathToFileURL(path.join(codeRoot,'mcp/registration/access.mjs')).href)
        return await changeAccess(connection,getPaths,file,body.action==='enable')
      }finally{changing=false}
    }
    if(body.action==='status')return {node_ready:module.nodeStatus(selected),codex_config:file,registration_available:true}
    if(typeof body.id!=='string'||! /^[a-f0-9]{32}$/.test(body.id))throw Error('연결 ID를 확인하세요.')
    if(body.action==='store'){if(typeof body.token!=='string')throw Error('연결 권한값을 확인하세요.');return module.storeConnection(selected,body.id,body.token)}
    if(body.action==='describe')return module.describeConnection(selected,body.id)
    if(body.action==='probe')return module.probeConnection(selected,body.id)
    if(body.action==='forget')return module.forgetConnection(selected,body.id)
    const description=module.describeConnection(selected,body.id)
    const editor=await import(pathToFileURL(path.join(codeRoot,'mcp/registration/codex-config.mjs')).href) as {updateCodexConfig:(file:string,description:object,action:string)=>unknown}
    return editor.updateCodexConfig(file,description,body.action==='register'?'add':'remove')
  })
}
