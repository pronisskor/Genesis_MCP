import {loadConnection} from './connection.mjs';
async function main(){
 const args=process.argv.slice(2);if(args.length!==2||args[0]!=='--connection')throw Error('INVALID_CONNECTION');
 const {row,configuration}=loadConnection(args[1]);
 for(const name of ['OPENAI_API_KEY','ANTHROPIC_API_KEY','CLAUDE_CODE_OAUTH_TOKEN','HF_TOKEN','HUGGING_FACE_HUB_TOKEN'])delete process.env[name];
 // Only this newly issued app grant is read. No account/config credentials are copied.
 process.argv=[process.execPath,process.argv[1],'--grant-id',row.grant_id];
 process.env.GENESIS_MCP_GRANT_TOKEN=row.grant_token;
 try{const {runStdio}=await import('../stdio.mjs');await runStdio(configuration);}
 finally{delete process.env.GENESIS_MCP_GRANT_TOKEN;}
}
main().catch(()=>{process.stderr.write('Genesis MCP 연결을 확인하거나 앱에서 권한을 다시 설정하세요.\n');process.exitCode=1;});
