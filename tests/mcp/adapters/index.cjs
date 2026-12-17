const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),cp=require('node:child_process'),assert=require('node:assert/strict');
const {ROOT}=require('../../../scripts/mcp/toolchain.cjs');
const out=path.join(ROOT,'build/mcp-tests/adapters-'+Date.now());fs.mkdirSync(out,{recursive:true});
const runtime=path.resolve(ROOT,'../Genesis_newPY/build/installed-v020-final/app/resources/runtime'),identity=path.join(runtime,'generation-runtime.json');
const context={mode:'common',python_executable:path.join(runtime,'python.exe'),runtime_root:runtime,identity_path:identity,identity_sha256:crypto.createHash('sha256').update(fs.readFileSync(identity)).digest('hex')};
const script="import sys,unittest;sys.path.insert(0,sys.argv[1]);sys.path.insert(0,sys.argv[2]);r=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(['test_mcp_adapters','test_mcp_authorization']));sys.exit(not r.wasSuccessful())";
const run=cp.spawnSync(context.python_executable,['-B','-X','utf8','-c',script,path.join(ROOT,'backend'),path.join(ROOT,'backend/tests')],{cwd:ROOT,stdio:'inherit',windowsHide:true,env:{...process.env,TEMP:out,TMP:out,PYTHONDONTWRITEBYTECODE:'1',GENESIS_GENERATION_RUNTIME_CONTEXT:JSON.stringify(context),GENESIS_RELEASE_TRACK:'minimax-h3-16gb'}});
assert.equal(run.status,0,'Existing application MCP adapters failed');
require('./stdio.cjs')({generationRuntime:context},out).then(sdk=>console.log(JSON.stringify({passed:true,actual_create_app:true,actual_manager:'CacheAwareJobs',...sdk,actual_gpu_inference:false,source_models_modified:false,evidence:path.relative(ROOT,out).replaceAll('\\','/')}))).catch(error=>{console.error(error.stack);process.exitCode=1;});
