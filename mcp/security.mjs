import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import * as z from 'zod/v4';
import {FEATURES,RIGHTS,id,setupFeature,requirement} from './contracts.mjs';
import {secureDirectory,writePrivate,secret,sameSecret,unlinked} from './service/layout.mjs';
export const fail=code=>Object.assign(Error(code),{code});
const messages={PERMISSION_DENIED:'설정 → 일반에서 MCP 연결 허용을 확인하세요.',REQUEST_CONFLICT:'같은 요청 키에 다른 입력을 사용할 수 없습니다.',NEEDS_SETUP:'선택한 기능의 실행환경을 먼저 준비하세요.',SERVICE_DRAINING:'앱 업데이트가 끝난 뒤 다시 연결하세요.',INVALID_INPUT:'도구 입력 형식과 범위를 확인하세요.',UNKNOWN_TOOL:'등록된 도구를 선택하세요.',REQUEST_INTERRUPTED:'접수 기록의 처리 결과를 확인하세요. 같은 작업을 새 키로 반복하지 마세요.'};
Object.assign(messages,{BUSY:'다른 생성 작업의 저장·정리가 끝난 뒤 같은 요청 키로 다시 시도하세요.',NOT_FOUND:'허용된 프로젝트에서 해당 자료나 작업을 찾을 수 없습니다.',LIMIT_EXCEEDED:'자료 용량 또는 조회 범위를 줄여 주세요.',REVISION_CONFLICT:'다른 곳에서 편집안이 바뀌었습니다. 최신 버전을 읽고 다시 저장하세요.'});
Object.assign(messages,{BACKEND_STARTING:'앱의 실행 서비스를 시작하고 있습니다. 잠시 후 genesis_status로 준비 상태를 다시 확인하세요.',BACKEND_START_FAILED:'앱의 실행 서비스를 시작하지 못했습니다. 앱을 다시 열고 상태를 확인하세요.'});
export function publicError(error){const code=Object.hasOwn(messages,error?.code)?error.code:error instanceof z.ZodError?'INVALID_INPUT':'APP_REQUEST_FAILED';return {ok:false,error:{code,message:messages[code]||'앱 작업을 처리하지 못했습니다. 앱의 상태를 확인하세요.',retryable:['NEEDS_SETUP','SERVICE_DRAINING','BUSY','BACKEND_STARTING','BACKEND_START_FAILED'].includes(code)}};}
export function publicData(value,field=''){
 const hidden=/^(?:token|session_token|api_key|password|credential|credentials|authorization|executable|python|runtime_root|identity_path|connection|headers|import_roots)$/i;
 if(field==='inline_image'&&value&&typeof value==='object'){
  const data=value.base64,mime=value.mime_type;
  if(typeof data!=='string'||data.length>550000||data.length%4||!/^[A-Za-z0-9+/]*={0,2}$/.test(data))throw fail('INVALID_INPUT');
  const bytes=Buffer.from(data,'base64'),valid=mime==='image/jpeg'&&bytes.subarray(0,2).equals(Buffer.from([255,216]))||mime==='image/png'&&bytes.subarray(0,8).equals(Buffer.from([137,80,78,71,13,10,26,10]))||mime==='image/webp'&&bytes.toString('ascii',0,4)==='RIFF'&&bytes.toString('ascii',8,12)==='WEBP';
  if(!valid)throw fail('INVALID_INPUT');
  return {mime_type:mime,base64:data,sha256:crypto.createHash('sha256').update(bytes).digest('hex')};
 }
 if(Array.isArray(value))return value.map(item=>publicData(item,field));
 if(value&&typeof value==='object')return Object.fromEntries(Object.entries(value).filter(([name])=>!hidden.test(name)).map(([name,item])=>[name,publicData(item,name)]));
 if(typeof value==='string'&&(/^(?:[a-z]:[\\/]|\\\\|\/)/i.test(value)||/https?:\/\/[^\s]+[?&]token=/i.test(value)))return '[앱 내부 위치]';
 return value;
}
const grantInput=z.strictObject({name:z.string().min(1).max(120),projects:z.array(id).max(1000),project_scope:z.enum(['selected','all']).default('selected'),rights:z.array(z.enum(RIGHTS)).max(RIGHTS.length),features:z.array(z.enum(FEATURES)).max(FEATURES.length),setup_features:z.array(setupFeature).max(20).default([]),allow_create:z.boolean().default(false),import_roots:z.array(z.strictObject({id,path:z.string().min(1).max(1000)})).max(20).default([])});
const tokenHash=value=>crypto.createHash('sha256').update(value).digest('hex');
export class GrantStore{
 constructor(paths){
  this.paths=paths;this.file=path.join(paths.privateRoot,'grants.json');secureDirectory(paths.privateRoot);
  this.rows=fs.existsSync(this.file)?JSON.parse(fs.readFileSync(unlinked(this.file),'utf8')):{};
  this.accessFile=path.join(paths.privateRoot,'mcp-access.json');
  // Old per-client permissions are not consent to expand access after an upgrade.
  this.enabled=false;
  if(fs.existsSync(this.accessFile)){
   try{
    const saved=JSON.parse(fs.readFileSync(unlinked(this.accessFile),'utf8'));
    this.enabled=saved?.installation_id===paths.id&&saved.enabled===true;
   }catch{ /* Keep the app available with MCP off if this preference cannot be read. */ }
  }
  this.materials=path.join(paths.dataRoot,'MCP','materials');
 }
 setEnabled(enabled){
  if(typeof enabled!=='boolean')throw fail('INVALID_INPUT');
  if(enabled)fs.mkdirSync(unlinked(this.materials),{recursive:true});
  writePrivate(this.accessFile,{installation_id:this.paths.id,enabled});
  this.enabled=enabled;
  return {enabled};
 }
 effective(row){
  if(!this.enabled||row.revoked)return row;
  const roots=[...row.import_roots];
  if(!roots.some(root=>root.path===this.materials)){
   let id='materials';
   while(roots.some(root=>root.id===id))id+='_';
   roots.push({id,path:this.materials});
  }
  return {...row,project_scope:'all',projects:[],allow_create:true,features:FEATURES,
   rights:RIGHTS,setup_features:setupFeature.options,import_roots:roots};
 }
 save(){writePrivate(this.file,this.rows);}
 create(input){
  const value=grantInput.parse(input);
  if(value.project_scope==='all')value.projects=[];
  if(new Set(value.import_roots.map(root=>root.id)).size!==value.import_roots.length)throw fail('INVALID_INPUT');
  for(const root of value.import_roots){root.path=fs.realpathSync.native(unlinked(path.resolve(root.path)));if(!fs.statSync(root.path).isDirectory())throw fail('INVALID_INPUT');}
  const identity=crypto.randomUUID().replaceAll('-',''),token=secret();
  this.rows[identity]={...value,id:identity,installation_id:this.paths.id,token_hash:tokenHash(token),revoked:false,created_at:new Date().toISOString()};this.save();
  return {...this.summary(this.rows[identity]),grant_token:token};
 }
 summary(row){const {token_hash,import_roots,...value}=row;return {...value,project_scope:row.project_scope??'selected',import_roots:import_roots.map(root=>({id:root.id,name:path.basename(root.path)}))};}
 list(){return Object.values(this.rows).map(row=>this.summary(this.effective(row)));}
 allowAllProjects(identity){
  const row=this.get(identity),updated={...row,project_scope:'all',projects:[]};
  this.rows[identity]=updated;
  try{this.save();}catch(error){this.rows[identity]=row;throw error;}
  return this.summary(updated);
 }
 allowImportFolder(identity,directory){
  const row=this.get(identity);
  if(typeof directory!=='string'||!directory||directory.length>1000||!path.isAbsolute(directory))throw fail('INVALID_INPUT');
  let folder;
  try{folder=fs.realpathSync.native(unlinked(directory));if(!fs.statSync(folder).isDirectory())throw fail('INVALID_INPUT');}
  catch{throw fail('INVALID_INPUT');}
  const equal=value=>process.platform==='win32'?value.toLowerCase():value;
  if(row.import_roots.some(root=>equal(root.path)===equal(folder)))return this.summary(row);
  if(row.import_roots.length>=20)throw fail('LIMIT_EXCEEDED');
  const ids=new Set(row.import_roots.map(root=>root.id));let number=1;while(ids.has('folder-'+number))number++;
  const updated={...row,import_roots:[...row.import_roots,{id:'folder-'+number,path:folder}]};
  this.rows[identity]=updated;
  try{this.save();}catch(error){this.rows[identity]=row;throw error;}
  return this.summary(updated);
 }
 revoke(identity){const row=this.rows[identity];if(!row)throw fail('PERMISSION_DENIED');row.revoked=true;row.revoked_at=new Date().toISOString();this.save();return {revoked:true};}
 authenticate(identity,token){const row=this.rows[identity];if(!row||row.revoked||row.installation_id!==this.paths.id||typeof token!=='string'||!sameSecret(tokenHash(token),row.token_hash))throw fail('PERMISSION_DENIED');return row.id;}
 get(identity){const row=this.rows[identity];if(!row||row.revoked)throw fail('PERMISSION_DENIED');return row;}
 authorize(identity,tool,args){
  if(!this.enabled||!identity)throw fail('PERMISSION_DENIED');
  const grant=this.effective(this.get(identity)),needs=requirement(tool,args);
  if(!grant.rights.includes(needs.right)||needs.feature&&!grant.features.includes(needs.feature))throw fail('PERMISSION_DENIED');
  if(needs.projects.some(project=>project==='app-agent-workspace'||grant.project_scope!=='all'&&!grant.projects.includes(project)))throw fail('PERMISSION_DENIED');
  if(tool==='genesis_projects'&&args.action==='create'&&!grant.allow_create)throw fail('PERMISSION_DENIED');
  if(tool==='genesis_setup'&&needs.mutating&&!grant.setup_features.includes(args.feature))throw fail('PERMISSION_DENIED');
  if(tool==='genesis_queue'&&args.action==='start'&&!grant.features.some(feature=>['video','image','upscale','cut'].includes(feature)))throw fail('PERMISSION_DENIED');
  return grant;
 }
 addCreatedProject(identity,project){id.parse(project);const grant=this.get(identity);if(!grant.allow_create)throw fail('PERMISSION_DENIED');if(grant.project_scope!=='all'&&!grant.projects.includes(project)){grant.projects.push(project);this.save();}}
}
export function effectKey(installation,grant,tool,args){
 return crypto.createHash('sha256').update(JSON.stringify([installation,grant,args.project_id||'installation',args.request_key])).digest('hex');
}
