import type {ServiceLease} from '../mcp/service/client.mjs'
import {app} from 'electron'
import path from 'node:path'
import {pathToFileURL} from 'node:url'
import type {Connection} from './backend-process.js'
import type {McpPaths} from './mcp-context.js'

/** Closing the window shuts down its installation's service and GPU coordinator. */
export class McpBackendProcess{
 private lease:ServiceLease|undefined
 private starting:Promise<ServiceLease>|undefined
 async start(paths:McpPaths):Promise<Connection>{
  if(!this.lease){
   this.starting??=this.connect(paths)
   this.lease=await this.starting
  }
  return {baseUrl:this.lease.baseUrl,token:this.lease.token}
 }
 private async connect(paths:McpPaths){
  const root=app.isPackaged?process.resourcesPath:app.getAppPath()
  const service=await import(pathToFileURL(path.join(root,'mcp/service/client.mjs')).href) as {acquireService:(configuration:object,options:{role:'gui'})=>Promise<ServiceLease>}
  return service.acquireService(paths,{role:'gui'})
 }
 async status(){return this.lease?.status()}
 async stop(){
  const lease=this.lease??await this.starting?.catch(()=>undefined)
  this.lease=undefined
  this.starting=undefined
  if(lease)await lease.shutdown()
 }
}

