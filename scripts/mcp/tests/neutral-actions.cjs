const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),crypto=require('node:crypto'),assert=require('node:assert/strict');
const {ROOT}=require('../toolchain.cjs');
async function main(){
 const desktop=await require('../build-desktop.cjs').buildDesktop();
 const frontend=await require('../build-frontend.cjs').buildFrontend();
 const runtime=path.resolve(ROOT,'../Genesis_newPY/build/installed-v020-final/app/resources/runtime'),identity=path.join(runtime,'generation-runtime.json');
 const context={mode:'common',python_executable:path.join(runtime,'python.exe'),runtime_root:runtime,identity_path:identity,identity_sha256:crypto.createHash('sha256').update(fs.readFileSync(identity)).digest('hex')};
 const temporary=path.join(ROOT,'build/mcp-tests/neutral-actions/temp');fs.mkdirSync(temporary,{recursive:true});
 const script="import sys,unittest;sys.path.insert(0,"+JSON.stringify(path.join(ROOT,'backend'))+");sys.path.insert(0,"+JSON.stringify(path.join(ROOT,'backend/tests'))+");suite=unittest.defaultTestLoader.loadTestsFromNames(['test_operations_core','test_workflows','test_workflow_recovery','test_mcp_agent_removal']);result=unittest.TextTestRunner(verbosity=2).run(suite);sys.exit(0 if result.wasSuccessful() else 1)";
 const run=cp.spawnSync(context.python_executable,['-B','-X','utf8','-c',script],{cwd:ROOT,stdio:'inherit',windowsHide:true,env:{...process.env,TEMP:temporary,TMP:temporary,PYTHONDONTWRITEBYTECODE:'1',GENESIS_GENERATION_RUNTIME_CONTEXT:JSON.stringify(context),GENESIS_RELEASE_TRACK:'minimax-h3-16gb'}});
 if(run.error)throw run.error;assert.equal(run.status,0,'Neutral operation and workflow regression failed');
 const assets=fs.readdirSync(path.join(ROOT,'dist/assets')).filter(name=>name.endsWith('.js')).map(name=>fs.readFileSync(path.join(ROOT,'dist/assets',name),'utf8')).join('\n');
 for(const banned of ['/prompt/connection/login','/app/chat','genesis:agent-setup'])assert(!assets.includes(banned),'Embedded agent route remained in new source build: '+banned);
 console.log(JSON.stringify({passed:true,actual_app_without_embedded_agent:true,operation_workflow_regression_passed:true,frontend,...(desktop?{desktop_typecheck_passed:true}:{}),actual_gpu_inference:false,system_agents_removed:false}));
}
main().catch(error=>{console.error(error.stack||error.message);process.exitCode=1});
