import type {ServiceLease} from '../mcp/service/client.mjs'
import {app} from 'electron'
import path from 'node:path'
import {pathToFileURL} from 'node:url'
import type {Connection} from './backend-process.js'
import type {McpPaths} from './mcp-context.js'

/** The window owns a session; the service owns Python and its single GPU coordinator. */
export class McpBackendProcess{
 private lease:ServiceLease|undefined
 async start(paths:McpPaths):Promise<Connection>{
  if(!this.lease){
   const root=app.isPackaged?process.resourcesPath:app.getAppPath()
   const service=await import(pathToFileURL(path.join(root,'mcp/service/client.mjs')).href) as {acquireService:(configuration:object,options:{role:'gui'})=>Promise<ServiceLease>}
   this.lease=await service.acquireService(paths,{role:'gui'})
  }
  return {baseUrl:this.lease.baseUrl,token:this.lease.token}
 }
 async status(){return this.lease?.status()}
 async stop(){const lease=this.lease;this.lease=undefined;if(lease)await lease.release()}
}

