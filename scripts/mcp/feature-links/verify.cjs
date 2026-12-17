const path=require('node:path');
const mode=process.argv[2];if(!['connection','media','editing','music','video','package'].includes(mode))throw Error('Select an authorized feature verification mode');
if(mode!=='package')require('./sync.cjs')();
require(path.resolve(__dirname,'../../../tests/mcp/feature-links',mode+'.cjs'))().catch(e=>{console.error(e.stack);process.exitCode=1});
