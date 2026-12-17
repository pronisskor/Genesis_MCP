const fs=require('node:fs'),path=require('node:path'),root=path.resolve(__dirname,'../..'),file=path.join(root,'frontend/App.tsx');let text=fs.readFileSync(file,'utf8');
function replace(from,to){if(!text.includes(from))throw Error('App insertion anchor missing: '+from.slice(0,70));text=text.replace(from,to);}
replace('<SidebarProjects projects={projects} activeId={project?.id} disabled={locked}', '<SidebarProjects projects={projects} activeId={project?.id} disabled={navigationLocked}');
replace('project&&<div className="generation-tabs">','project&&<div className="generation-tabs" onClickCapture={event=>{if(!(event.target as HTMLElement).closest(\'[data-mcp-edit-tab]\'))setMcpEditingOpen(false)}}>');
const start=text.indexOf('project&&<div className="generation-tabs"'),end=text.indexOf('</div>}<span className="header-status">',start);if(start<0||end<0)throw Error('Navigation anchors missing');
text=text.slice(0,start)+text.slice(start,end).replaceAll('disabled={locked}','disabled={navigationLocked}').replaceAll('!speechOpen&&tab===','!mcpEditingOpen&&!speechOpen&&tab===')+text.slice(end);
replace('</div>}<span className="header-status">','<button data-mcp-edit-tab className={mcpEditingOpen?\'selected\':\'\'} disabled={navigationLocked} onClick={()=>{setSpeechOpen(false);setMcpEditingOpen(true)}}><Scissors size={16}/>편집</button></div>}<span className="header-status">');
replace(':<WorkspacePanes onController={registerLayout}',':mcpEditingOpen?<McpEditingPanel key={project.id} projectId={project.id}/>:<WorkspacePanes onController={registerLayout}');
fs.writeFileSync(file,text);
