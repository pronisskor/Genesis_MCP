import fs from 'node:fs';import {pathToFileURL} from 'node:url';
const log=process.env.GENESIS_MCP_TEST_OBSERVATION,original=globalThis.fetch;
globalThis.fetch=async(url,options)=>{const response=await original(url,options);if(log&&String(url).endsWith('/_mcp/call')){let value;try{value=await response.clone().json();}catch{}fs.appendFileSync(log,JSON.stringify({status:response.status,body:JSON.parse(options.body),response:value})+'\n');}return response;};
process.argv.splice(1,1);await import(pathToFileURL(process.argv[1]).href);
