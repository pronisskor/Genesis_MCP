import fs from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {McpServer} from '@modelcontextprotocol/server';
import {serveStdio} from '@modelcontextprotocol/server/stdio';
import {tools,resultSchema,requirement} from './contracts.mjs';
import {publicError} from './security.mjs';
import {McpSession} from './service/mcp-session.mjs';
import {appVersion} from './service/version.mjs';
import {layout,unlinked} from './service/layout.mjs';

export const INSTRUCTIONS='앱 사용자가 허용한 프로젝트와 기능만 다룹니다. 도구 입력으로 권한을 늘릴 수 없습니다. 먼저 genesis_status에서 backend_ready와 features의 ready를 확인하세요. 자료 가져오기의 root_id는 permissions.asset_roots에서 확인하고 허용 폴더 안의 상대 경로만 사용하세요. 기본 자료 폴더는 앱 데이터의 MCP/materials이며 기존에 허용한 자료 폴더도 유지됩니다. allow_create와 setup_features도 해당 연결의 권한 범위입니다. BACKEND_STARTING이면 잠시 기다린 뒤 상태를 다시 확인하며 실행환경을 중복 설치하지 마세요. NEEDS_SETUP이면 해당 기능의 setup.available와 genesis_setup.manifest를 확인하고, 사용자가 허용한 기능만 선택 설치하세요. 생성은 genesis_submit 또는 genesis_queue.start로 접수하고 genesis_job으로 저장 완료를 확인하세요. 연결 종료·MCP 요청 취소는 이미 접수한 앱 작업을 취소하지 않습니다. 명시적 genesis_job.cancel 또는 genesis_queue.stop만 중지합니다. REQUEST_INTERRUPTED이면 같은 요청 키와 접수 기록을 확인하며 새 키로 중복 제출하지 마세요. 등록된 자료 ID만 사용하며 임의 셸·코드 실행·전체 프로젝트 삭제 도구는 없습니다.';

function configuration(){
 const args=process.argv.slice(2),at=args.indexOf('--config');
 if(at<0||!args[at+1])throw Error('NEEDS_MCP_CONFIGURATION');
 const file=unlinked(path.resolve(args[at+1])),value=JSON.parse(fs.readFileSync(file,'utf8'));
 if(file!==layout(value.installationRoot,value.dataRoot).configuration)throw Error('INVALID_MCP_CONFIGURATION');
 return value;
}
export async function runStdio(selected=configuration()){
 const at=process.argv.indexOf('--grant-id'),grantId=at>=0?process.argv[at+1]:undefined;
 const session=new McpSession(selected,{grantId,grantToken:process.env.GENESIS_MCP_GRANT_TOKEN});
 await session.open();
 const handle=serveStdio(()=>{
  const server=new McpServer({name:'genesis-mcp',version:appVersion(selected)},{instructions:INSTRUCTIONS,logger:{debug(){},warn(){process.stderr.write('Genesis MCP SDK 경고: 연결 상태를 확인하세요.\n');}}});
  for(const [name,tool]of Object.entries(tools))server.registerTool(name,{description:tool.description,inputSchema:tool.schema,outputSchema:resultSchema,annotations:{openWorldHint:false}},async(args,context)=>{
   let stage='request';try{
    context.mcpReq.signal.throwIfAborted();
    // Aborting the HTTP wait never cancels an admitted backend job. The broker owns admission.
    stage='http';const {response,body}=await session.call(name,args,{signal:context.mcpReq.signal,mutating:requirement(name,args).mutating});
    stage='response';
    if(!response.ok&&typeof body?.ok!=='boolean')throw Object.assign(Error('Service request rejected'),{code:[401,403].includes(response.status)?'PERMISSION_DENIED':response.status===503?'SERVICE_DRAINING':'APP_REQUEST_FAILED'});
    const result=resultSchema.parse(body),media=[];
    const inline=result.data?.inline_image;
    if(inline&&['genesis_assets','genesis_results','genesis_edit'].includes(name)){
     if(!['image/jpeg','image/png','image/webp'].includes(inline.mime_type)||typeof inline.base64!=='string'||inline.base64.length>550000||!(/^[A-Za-z0-9+/]*={0,2}$/).test(inline.base64))throw Error('INVALID_PREVIEW');
     media.push({type:'image',mimeType:inline.mime_type,data:inline.base64});delete result.data.inline_image;
     result.data.preview_delivered=true;
    }
    return {content:[{type:'text',text:JSON.stringify(result)},...media],structuredContent:result,...(!result.ok?{isError:true}:{})};
   }catch(error){if(context.mcpReq.signal.aborted)throw error;process.stderr.write(`Genesis MCP failed at ${stage}: ${error?.name==='ZodError'?'schema':'request'}\n`);const result=publicError(error);return {content:[{type:'text',text:JSON.stringify(result)}],structuredContent:result,isError:true};}
  });
  server.server.onclose=()=>{void session.close().catch(()=>{});};
  return server;
 },{onerror:()=>{process.stderr.write('Genesis MCP 프로토콜 입력을 확인하세요.\n');}});
 const close=()=>{void handle.close().finally(()=>session.close().catch(()=>{}));};
 process.once('SIGINT',close);process.once('SIGTERM',close);
 return {handle,get lease(){return session.lease;}};
}
if(process.argv.includes('--mcp-stdio')||process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url))runStdio().catch(()=>{process.stderr.write('Genesis MCP 연결 설정과 실행환경을 확인하세요.\n');process.exitCode=1;});
