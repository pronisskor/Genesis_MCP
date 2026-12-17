const fs=require('node:fs'),path=require('node:path'),{createRequire}=require('node:module');
const ROOT=path.resolve(__dirname,'../..');
function toolchain(){
 const candidates=[ROOT,process.env.GENESIS_MCP_DEV_TOOLCHAIN,path.resolve(ROOT,'../Genesis_newPY')].filter(Boolean);
 for(const root of candidates){
  try{const requireAt=createRequire(path.join(root,'package.json'));requireAt.resolve('esbuild');requireAt.resolve('typescript');return {root,require:requireAt,developmentFallback:root!==ROOT};}catch{}
 }
 throw Error('개발 의존성이 없습니다. 소스 빌드 시 pnpm install을 먼저 실행하세요.');
}
module.exports={ROOT,toolchain};

