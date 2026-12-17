import { existsSync,readFileSync,writeFileSync,renameSync,unlinkSync,lstatSync } from 'node:fs'
import {createHash,randomUUID} from 'node:crypto'
import { spawn, type ChildProcess } from 'node:child_process'
import path from 'node:path'
let preparing: ChildProcess | undefined

// H3-only program resource. Older updaters already support replacing app.asar.
function restorePackedH3Support(resources:string){
  const relative='backend/genesis/runtime/resources/minigene-h3-support.zip'
  const destination=path.join(resources,relative)
  if(existsSync(destination))return
  const source=path.join(resources,'app.asar','support','minigene-h3-support.zip')
  if(!existsSync(source))return
  const metadata=JSON.parse(readFileSync(path.join(resources,'backend/genesis/runtime/resources/minigene-support.json'),'utf8'))
  if(metadata.schema_version!==2||metadata.archive!==relative||!/^[0-9a-f]{64}$/.test(metadata.sha256))throw Error('H3 실행 자료의 구성을 확인하세요.')
  for(let folder=path.dirname(destination);folder!==path.dirname(resources);folder=path.dirname(folder)){
    if(lstatSync(folder).isSymbolicLink())throw Error('연결된 H3 지원 경로는 사용할 수 없습니다.')
    if(folder===path.dirname(folder))throw Error('H3 지원 경로를 확인하세요.')
  }
  const data=readFileSync(source)
  if(data.length!==metadata.bytes||createHash('sha256').update(data).digest('hex')!==metadata.sha256)throw Error('H3 실행 자료의 검증값이 다릅니다.')
  const temporary=destination+'.'+randomUUID()+'.tmp'
  try{writeFileSync(temporary,data,{flag:'wx'});if(!existsSync(destination))renameSync(temporary,destination)}finally{if(existsSync(temporary))unlinkSync(temporary)}
}

export function prepareMiniGeneSupport(resources: string, python: string): Promise<void> {
  restorePackedH3Support(resources)
  const code = path.join(resources, 'backend/genesis/runtime/minigene_support.py')
  if (!existsSync(path.join(resources, 'backend/genesis/runtime/resources/minigene-support.json'))) return Promise.resolve()
  return new Promise((resolve, reject) => {
    const child = spawn(python, ['-B', '-X', 'utf8', code, '--resources', resources], { windowsHide: true, stdio: 'ignore' })
    preparing = child
    child.once('close', () => { if (preparing === child) preparing = undefined })
    child.once('error', () => reject(new Error('MiniGene MiniMax 실행 파일을 준비하지 못했습니다.')))
    child.once('exit', code => code === 0 ? resolve() : reject(new Error('MiniGene MiniMax 실행 자료를 확인한 뒤 앱을 다시 실행하세요.')))
  })
}

export async function stopMiniGeneSupport(): Promise<void> {
  const child = preparing
  if (!child) return
  const stopped = new Promise<void>(resolve => child.once('close', () => resolve()))
  child.kill()
  await stopped
}
