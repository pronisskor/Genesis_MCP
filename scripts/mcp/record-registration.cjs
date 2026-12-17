const fs=require('node:fs'),path=require('node:path'),{ROOT}=require('./toolchain.cjs');
const file=path.join(ROOT,'docs/mcp/STATUS.json'),status=JSON.parse(fs.readFileSync(file));
Object.assign(status,{current_task:'TASK-07',completed_tasks:['TASK-01','TASK-02','TASK-03','TASK-04','TASK-05','TASK-06'],hyperframes_gate_passed:true,mcp_registration_implemented:true,mcp_registration_gate_passed:false,user_global_mcp_settings_changed:false});
fs.writeFileSync(file,JSON.stringify(status,null,2)+'\n');fs.copyFileSync(path.join(ROOT,'../.code-edit/tasks/TASK-06/task-verdict.json'),path.join(ROOT,'docs/mcp/formal-editing-verdict.json'));
