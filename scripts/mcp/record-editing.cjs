const fs=require('node:fs'),path=require('node:path'),{ROOT}=require('./toolchain.cjs');
const statusFile=path.join(ROOT,'docs/mcp/STATUS.json'),status=JSON.parse(fs.readFileSync(statusFile));
Object.assign(status,{current_task:'TASK-06',completed_tasks:['TASK-01','TASK-02','TASK-03','TASK-04','TASK-05'],mcp_adapter_gate_passed:true,hyperframes_implemented:true,hyperframes_version:'0.10.46',hyperframes_gate_passed:false,automatic_korean_asr_ready:false});
fs.writeFileSync(statusFile,JSON.stringify(status,null,2)+'\n');
fs.copyFileSync(path.join(ROOT,'../.code-edit/tasks/TASK-05/task-verdict.json'),path.join(ROOT,'docs/mcp/formal-adapters-verdict.json'));
const featureFile=path.join(ROOT,'docs/mcp/feature-readiness.json'),feature=JSON.parse(fs.readFileSync(featureFile));feature.features.editing={implementation_task:'TASK-06',adapter:'independent HyperFrames 0.10.46 on existing CacheAwareJobs',ready:'requires verified private toolchain installation',asr_ready:false};fs.writeFileSync(featureFile,JSON.stringify(feature,null,2)+'\n');
