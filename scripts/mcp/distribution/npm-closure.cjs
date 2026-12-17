const fs=require('node:fs'),path=require('node:path'),{createRequire}=require('node:module');
function packageRoot(from,name){const request=createRequire(path.join(from,'package.json'));let file;try{file=request.resolve(name+'/package.json')}catch{file=request.resolve(name)};for(let at=path.dirname(file);;at=path.dirname(at)){const p=path.join(at,'package.json');if(fs.existsSync(p)&&JSON.parse(fs.readFileSync(p)).name===name)return fs.realpathSync(at);if(path.dirname(at)===at)throw Error('Package not found: '+name)}}
function closure(from,names,to){fs.mkdirSync(to,{recursive:true});const installed=new Map(),rows=[];
 function copy(source,name,parent){const info=JSON.parse(fs.readFileSync(path.join(source,'package.json'))),known=installed.get(name);if(known===info.version)return;
  const target=path.join(known?parent:to,'node_modules',name);if(fs.existsSync(path.join(target,'package.json')))return;
  fs.mkdirSync(path.dirname(target),{recursive:true});fs.cpSync(source,target,{recursive:true,dereference:true,filter:src=>!src.slice(source.length).split(path.sep).includes('node_modules')&&!src.slice(source.length).split(path.sep).includes('.git')});
  if(!known)installed.set(name,info.version);rows.push({name,version:info.version,license:info.license||'See package notices'});
  for(const dep of Object.keys({...info.dependencies,...info.optionalDependencies})){let root;try{root=packageRoot(source,dep)}catch(e){if(info.optionalDependencies?.[dep])continue;throw e}copy(root,dep,target)}
 }
 for(const name of names)copy(packageRoot(from,name),name,to);return rows;
}
module.exports={closure,packageRoot};
