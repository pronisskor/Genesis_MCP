// Resolve the installed, approved versions to immutable vendor wheel URLs; no upgrades.
const fs=require('node:fs'),path=require('node:path'),{ROOT}=require('./toolchain.cjs');
const input=JSON.parse(fs.readFileSync(path.join(ROOT,'docs/mcp/runtime-package-inventory.json')));
const custom=new Set(['diffusers','ltx-core','ltx-pipelines','sageattention']);
function score(file){if(!file.endsWith('.whl')||!/(?:any|win_amd64)\.whl$/.test(file)||/cp313t/.test(file))return 0;if(/-cp313-cp313-win_amd64.whl$/.test(file))return 1000;if(/-cp3(?:[2-9]|1[0-3])-abi3-win_amd64.whl$/.test(file))return 900+Number(file.match(/-cp3(\d+)-abi3/)[1]);if(/-(?:py3|py2.py3|py3.py4)-none-(?:any|win_amd64)\.whl$/.test(file))return 700;return 0;}
async function resolve(row){
 const name=row.name.toLowerCase().replaceAll('_','-');
 if(name==='av'&&row.version==='18.1.0')row={...row,version:'18.1.1',baseline_version:'18.1.0',reason:'Official 18.1.0 Windows wheel yanked for audio custom-layout double-free; isolated MCP installer patch only.'};
 if(custom.has(name))return {...row,source:'existing-verified-code-component'};
 if(['torch','torchaudio','torchvision'].includes(name)){
  const r=await fetch('https://download.pytorch.org/whl/cu130/'+name+'/');if(!r.ok)throw Error('Torch index '+r.status);const html=await r.text();
  const links=[...html.matchAll(/href="([^"]+)"/g)].map(x=>x[1].replaceAll('&amp;','&'));const selected=links.find(u=>{const file=decodeURIComponent(u.split('/').at(-1).split('#')[0]);return file===`${name}-${row.version}-cp313-cp313-win_amd64.whl`;});
  if(!selected)return {...row,source:'missing-official-wheel'};const url=new URL(selected,'https://download.pytorch.org').href,sha256=new URL(url).hash.replace('#sha256=','');const head=await fetch(url.split('#')[0],{method:'HEAD'});
  return {...row,source:'official-wheel',url:url.split('#')[0],sha256,bytes:Number(head.headers.get('content-length')),license:'BSD-3-Clause',license_url:'https://github.com/pytorch/pytorch/blob/v2.10.0/LICENSE'};
 }
 const r=await fetch(`https://pypi.org/pypi/${name}/${encodeURIComponent(row.version)}/json`);if(!r.ok)return {...row,source:'missing-official-wheel',status:r.status};const v=await r.json();
 const selected=v.urls.filter(f=>!f.yanked&&score(f.filename)).sort((a,b)=>score(b.filename)-score(a.filename))[0];
 if(!selected)return {...row,source:'missing-official-wheel'};
 return {...row,source:'official-wheel',url:selected.url,sha256:selected.digests.sha256,bytes:selected.size,license:(v.info.license_expression||v.info.license||'Upstream terms').slice(0,180),license_url:`https://pypi.org/project/${name}/${row.version}/`};
}
async function main(){let at=0,rows=[];await Promise.all(Array.from({length:8},async()=>{while(at<input.length){const item=input[at++];rows.push(await resolve(item));}}));rows.sort((a,b)=>a.name.localeCompare(b.name));fs.writeFileSync(path.join(ROOT,'docs/mcp/wheel-sources.json'),JSON.stringify(rows,null,2));console.log(JSON.stringify({total:rows.length,official:rows.filter(r=>r.source==='official-wheel').length,nonofficial:rows.filter(r=>r.source!=='official-wheel'),vendor_download_gib:rows.reduce((a,r)=>a+(r.bytes||0),0)/2**30}));}
main().catch(e=>{console.error(e.message);process.exitCode=1});
