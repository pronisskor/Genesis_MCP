import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {secureDirectory,unlinked} from '../service/layout.mjs';
const digest=value=>crypto.createHash('sha256').update(value).digest('hex');
function markers(id){if(!/^genesis_mcp_[a-f0-9]{12}_[a-f0-9]{16}$/.test(id))throw Error('연결 이름을 확인하세요.');return {begin:'# BEGIN GENESIS_MCP '+id,end:'# END GENESIS_MCP '+id};}
export function updateCodexConfig(file,description,action){
 if(!['add','remove'].includes(action))throw Error('등록 작업을 확인하세요.');
 file=path.resolve(file);unlinked(file);const existed=fs.existsSync(file),previous=existed?fs.readFileSync(file):Buffer.alloc(0),text=previous.toString('utf8');
 if(text.includes('\ufffd'))throw Error('UTF-8 설정 파일을 확인하세요.');
 const {begin,end}=markers(description.server_id),newline=text.includes('\r\n')?'\r\n':'\n';
 const body=description.toml.replace(/\r?\n/g,newline).trimEnd(),block=begin+newline+body+newline+end;
 const start=text.indexOf(begin),finish=text.indexOf(end);let next;
 if(start>=0){
  if(finish<start||text.indexOf(begin,start+begin.length)>=0||text.slice(start,finish+end.length)!==block)throw Error('우리 연결 항목이 직접 수정됐습니다. 기존 설정을 유지했으니 해당 항목을 확인하세요.');
  if(action==='add')return {changed:false,registered:true};
  next=text.slice(0,start)+text.slice(finish+end.length);
 }else{
  if(action==='remove')return {changed:false,registered:false};
  // A matching entry pasted by the user already connects to this installation.
  if((newline+text+newline).includes(newline+body+newline))return {changed:false,registered:true};
  if(finish>=0||text.includes('[mcp_servers.'+description.server_id+']'))throw Error('같은 연결 이름의 기존 설정을 보존했습니다. 이름을 확인하세요.');
  next=text+(text.endsWith('\n')?'':newline)+newline+block+newline;
 }
 fs.mkdirSync(path.dirname(file),{recursive:true});
 const backups=path.join(path.dirname(file),'.genesis-mcp-backups');secureDirectory(backups);
 const backup=path.join(backups,'config-'+Date.now()+'-'+crypto.randomBytes(4).toString('hex')+'.toml');
 fs.writeFileSync(backup,previous,{flag:'wx',mode:0o600});
 const temporary=file+'.genesis-'+crypto.randomBytes(8).toString('hex')+'.tmp';
 try{fs.writeFileSync(temporary,next,{flag:'wx',mode:0o600});if(fs.existsSync(file)!==existed||existed&&digest(fs.readFileSync(file))!==digest(previous))throw Error('설정 파일이 변경됐습니다. 다시 시도하세요.');fs.renameSync(temporary,file);}
 finally{if(fs.existsSync(temporary))fs.unlinkSync(temporary);}
 return {changed:true,registered:action==='add',backup_created:true};
}
