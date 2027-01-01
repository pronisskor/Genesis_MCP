import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {layout,secureDirectory,writePrivate,unlinked} from '../service/layout.mjs';
import {acquireService} from '../service/client.mjs';
export const NODE_SHA256='48d1892809ac34d21aed7b21b3fbf6d6a4273b34a6637215e02f2d8fcefcb38e';
const validId=value=>typeof value==='string'&&/^[a-f0-9]{32}$/.test(value);
export function connectionFile(configuration,id){if(!validId(id))throw Error('연결 ID를 확인하세요.');const paths=layout(configuration.installationRoot,configuration.dataRoot);return path.join(paths.privateRoot,'connections',id+'.json');}
export function nodeStatus(configuration){const node=configuration.serviceNode;return !!node&&node.sha256===NODE_SHA256&&fs.existsSync(unlinked(node.executable));}
function verifiedNode(configuration){
 if(!nodeStatus(configuration))throw Error('앱에서 MCP 실행 도구를 먼저 준비하세요.');
 const file=fs.realpathSync.native(unlinked(configuration.serviceNode.executable)),paths=layout(configuration.installationRoot,configuration.dataRoot);
 if(![paths.installationRoot,paths.dataRoot].some(root=>file.toLowerCase().startsWith(root.toLowerCase()+path.sep)))throw Error('프로그램 전용 Node를 선택하세요.');
 if(crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex')!==NODE_SHA256)throw Error('MCP 실행 도구의 무결성을 확인하세요.');
 return file;
}
export function loadConnection(file){
 try{
 file=fs.realpathSync.native(unlinked(path.resolve(file)));
 const row=JSON.parse(fs.readFileSync(file,'utf8'));
 if(row.schema!==1||row.product!=='com.genesis.mcp'||!validId(row.grant_id)||! /^[a-f0-9]{64}$/.test(row.grant_token))throw Error('연결 파일을 확인하세요.');
 const configuration=JSON.parse(fs.readFileSync(unlinked(row.configuration_file),'utf8')),paths=layout(configuration.installationRoot,configuration.dataRoot);
 if(row.installation_id!==paths.id||row.configuration_file!==paths.configuration||file!==connectionFile(configuration,row.grant_id))throw Error('설치별 연결 파일이 일치하지 않습니다.');
 return {row,configuration,file};
 }catch{throw Error('설치별 MCP 연결 파일을 확인하거나 권한을 다시 만드세요.');}
}
export async function storeConnection(configuration,id,token){
 if(!validId(id)||typeof token!=='string'||! /^[a-f0-9]{64}$/.test(token))throw Error('연결 권한값을 확인하세요.');
 const lease=await acquireService(configuration,{role:'mcp',grantId:id,grantToken:token});await lease.release();
 return persistConnection(configuration,id,token);
}
function persistConnection(configuration,id,token){
 const paths=layout(configuration.installationRoot,configuration.dataRoot),file=connectionFile(configuration,id);secureDirectory(path.dirname(file));
 writePrivate(file,{schema:1,product:'com.genesis.mcp',installation_id:paths.id,configuration_file:paths.configuration,grant_id:id,grant_token:token});
 return {stored:true,node_ready:nodeStatus(configuration)};
}
// Only the GUI owner may prepare a connection. Keep the token out of the renderer.
export function prepareConnection(configuration,grants){
 const active=grants.list().filter(row=>!row.revoked);
 for(const {id} of active.sort((a,b)=>Number(b.name==='Codex')-Number(a.name==='Codex'))){
  try{
   const {row}=loadConnection(connectionFile(configuration,id));
   grants.authenticate(id,row.grant_token);
   return {id};
  }catch{ /* A missing or stale connection file cannot authenticate this client. */ }
 }
 const grant=grants.create({name:'Codex',projects:[],rights:[],features:[]});
 try{persistConnection(configuration,grant.id,grant.grant_token);return {id:grant.id};}
 catch(error){grants.revoke(grant.id);throw error;}
}
export function describeConnection(configuration,id){
 const file=connectionFile(configuration,id),loaded=loadConnection(file),paths=layout(configuration.installationRoot,configuration.dataRoot);
 const command=verifiedNode(configuration),codeRoot=configuration.packaged?configuration.resourcesRoot||path.join(paths.installationRoot,'resources'):paths.installationRoot;
 const launcher=path.join(codeRoot,'mcp','registration','launch.mjs');if(!fs.existsSync(launcher))throw Error('배포된 MCP 실행 파일을 확인하세요.');
 const server_id='genesis_mcp_'+paths.id.slice(0,12)+'_'+loaded.row.grant_id.slice(0,16),args=[launcher,'--connection',file];
 const q=value=>JSON.stringify(value),toml=`[mcp_servers.${server_id}]\ncommand = ${q(command)}\nargs = [${args.map(q).join(', ')}]\nstartup_timeout_sec = 60\ntool_timeout_sec = 120\nenabled = true\n`;
 const ps=value=>"'"+value.replaceAll("'","''")+"'";
 return {server_id,command,args,toml,cli:`codex mcp add ${server_id} -- ${[command,...args].map(ps).join(' ')}`,json:JSON.stringify({command,args},null,2)};
}
export async function probeConnection(configuration,id){
 const {row}=loadConnection(connectionFile(configuration,id));
 const lease=await acquireService(configuration,{role:'mcp',grantId:id,grantToken:row.grant_token});
 try{const response=await fetch(lease.baseUrl+'/_mcp/call',{method:'POST',headers:{'Content-Type':'application/json','X-Genesis-Token':lease.token},body:JSON.stringify({tool:'genesis_status',arguments:{}}),signal:AbortSignal.timeout(15000)});const value=await response.json();if(!response.ok||!value.ok)throw Error('연결 권한이 회수됐거나 서비스가 준비되지 않았습니다.');return {permission_valid:true,service_ready:true,backend_ready:value.data.backend_ready===true};}
 finally{await lease.release();}
}
export function forgetConnection(configuration,id){const file=connectionFile(configuration,id);unlinked(file);fs.unlinkSync(file);return {forgotten:true};}
