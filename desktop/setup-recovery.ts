import fs from 'node:fs'
import path from 'node:path'
import {createHash} from 'node:crypto'
/** Recover only our staged runtime transaction; no project or model deletion. */
export function recoverSetup(dataRoot:string){
 const setup=path.join(dataRoot,'setup'),file=path.join(setup,'transaction.json')
 if(!fs.existsSync(file))return
 const row=JSON.parse(fs.readFileSync(file,'utf8'));if(row.state!=='prepared')return
 if(Number.isSafeInteger(row.owner_pid)&&row.owner_pid>0){try{process.kill(row.owner_pid,0);return 'active' as const}catch(error){if((error as NodeJS.ErrnoException).code==='EPERM')return 'active' as const}}
 const root=path.resolve(dataRoot),runtime=path.resolve(root,'runtime')
 const inside=(name:unknown)=>{if(typeof name!=='string'||!path.resolve(name).startsWith(path.resolve(setup,'staging')+path.sep))throw Error('설치 복구 경로를 확인하세요.');for(let at=path.resolve(name);;at=path.dirname(at)){if(fs.existsSync(at)&&fs.lstatSync(at).isSymbolicLink())throw Error('설치 복구 경로에 연결을 사용할 수 없습니다.');if(path.dirname(at)===at)break;}return path.resolve(name)}
 if(row.schema!==1||path.resolve(row.runtime)!==runtime)throw Error('설치 복구 정보를 확인하세요.')
 const backup=inside(row.backup),candidate=row.candidate?inside(row.candidate):undefined,config=path.join(setup,'runtime.json')
 const identity=path.join(runtime,'generation-runtime.json'),current=fs.existsSync(config)?JSON.parse(fs.readFileSync(config,'utf8')):null
 const committed=row.next_config&&current?.generation_runtime_sha256===row.next_config.generation_runtime_sha256&&fs.existsSync(identity)&&createHash('sha256').update(fs.readFileSync(identity)).digest('hex')===current.generation_runtime_sha256
 if(!committed&&fs.existsSync(backup)){
  if(fs.existsSync(runtime)){const failed=path.join(path.dirname(backup),'recovery-failed-runtime');if(fs.existsSync(failed))throw Error('이전 설치 복구 기록을 확인하세요.');fs.renameSync(runtime,failed)}
  fs.renameSync(backup,runtime)
  if(row.old_config)fs.writeFileSync(config,JSON.stringify(row.old_config));else if(fs.existsSync(config))fs.unlinkSync(config)
 }else if(!committed&&!row.old_config&&candidate&&!fs.existsSync(candidate)&&fs.existsSync(runtime)){
  // First install was moved but its metadata was interrupted; keep it quarantined.
  fs.renameSync(runtime,path.join(path.dirname(candidate),'recovery-failed-runtime'));if(fs.existsSync(config))fs.unlinkSync(config)
 }
 fs.writeFileSync(file,JSON.stringify({schema:1,state:committed?'committed':'rolled_back',recovered:true}))
}
