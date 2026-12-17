import fs from 'node:fs';import path from 'node:path';import assert from 'node:assert/strict';import {fileURLToPath} from 'node:url';
import {download,digest,json,read,owned,run} from '../distribution/io.mjs';
const ROOT=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../../..'),work=read(path.join(ROOT,'docs/mcp/feature-links/working.json')),folder=path.join(work.data,'models-cut'),cache=path.join(work.out,'downloads');
const inventoryFile=path.join(ROOT,'docs/mcp/feature-links/cut-models.json'),known=read(inventoryFile,[]),rows=[];
async function model(repo,revision,names,name,license){
 const meta=await (await fetch(`https://huggingface.co/api/models/${repo}/revision/${revision}?blobs=true`)).json();assert(/^[a-f0-9]{40}$/.test(meta.sha));
 for(const file of names){const entry=meta.siblings.find(r=>r.rfilename===file);assert(entry,'Missing upstream '+file);const target=owned(folder,name+'/'+file);let row=known.find(r=>r.repo===repo&&r.revision===meta.sha&&r.file===file);
  const url=`https://huggingface.co/${repo}/resolve/${meta.sha}/${file}`;
  if(!row){const head=await fetch(url,{method:'HEAD'});assert(head.ok);const sha=entry.lfs?.sha256||head.headers.get('x-linked-etag')?.replaceAll('"','');if(sha&&/^[a-f0-9]{64}$/.test(sha))row={repo,revision:meta.sha,file,url,bytes:entry.size,sha256:sha,license};else{const response=await fetch(url);assert(response.ok);const data=Buffer.from(await response.arrayBuffer());const crypto=await import('node:crypto');row={repo,revision:meta.sha,file,url,bytes:data.length,sha256:crypto.createHash('sha256').update(data).digest('hex'),license};fs.mkdirSync(path.dirname(target),{recursive:true});fs.writeFileSync(target,data);}}
  if(!fs.existsSync(target)){console.log('DOWNLOADING_CUT_MODEL',name,file,row.bytes);const filePath=await download(row,cache);fs.mkdirSync(path.dirname(target),{recursive:true});fs.copyFileSync(filePath,target);}
  assert.equal(fs.statSync(target).size,row.bytes);assert.equal(await digest(target),row.sha256);rows.push({...row,path:target,mtime:fs.statSync(target).mtimeMs});json(inventoryFile,rows);console.log('CUT_MODEL_VERIFIED',name,file);
 }
}
await model('Systran/faster-whisper-large-v3','main',['README.md','config.json','preprocessor_config.json','tokenizer.json','vocabulary.json','model.bin'],'faster-whisper-large-v3','MIT');
await model('speechbrain/spkrec-ecapa-voxceleb','0f99f2d0ebe89ac095bcc5903c4dd8f72b367286',['README.md','config.json','hyperparams.yaml','embedding_model.ckpt','mean_var_norm_emb.ckpt','classifier.ckpt','label_encoder.txt'],'spkrec-ecapa-voxceleb','Apache-2.0');
const url='https://download.pytorch.org/torchaudio/models/wav2vec2_fairseq_base_ls960_asr_ls960.pth',sha256='488fd4f16de84438ffc945334278c1b9fb9b7159a806c1080b16111a958c945d';
const header=await fetch(url,{method:'HEAD'});assert(header.ok);const descriptor={url,sha256,bytes:Number(header.headers.get('content-length')),license:'MIT'},upstream=await download(descriptor,cache),target=owned(folder,'wav2vec2-base-en/model.pt');
await run(path.join(work.runtime,'python.exe'),['-I','-B','-c',"import sys,torch;from torchaudio.models import wav2vec2_base;from pathlib import Path;f=Path(sys.argv[2]);f.parent.mkdir(parents=True,exist_ok=True);s=torch.load(sys.argv[1],map_location='cpu',weights_only=True);s={k:(v[[i for i in range(v.shape[0]) if i not in (1,2,3)]] if k in ('aux.weight','aux.bias') else v) for k,v in s.items()};wav2vec2_base(aux_num_out=29).load_state_dict(s);torch.save(s,f)",upstream,target]);
rows.push({...descriptor,path:target,converted_sha256:await digest(target),conversion:'Torchaudio official Wav2Vec2 base960h state_dict; remove aux indices 1,2,3 as original CUT recipe',mtime:fs.statSync(target).mtimeMs});json(inventoryFile,rows);
const license=path.join(ROOT,'notices/cut-edit/upstream/Wav2Vec2-MIT-LICENSE.txt');fs.copyFileSync(license,path.join(path.dirname(target),'LICENSE'));
console.log('CUT_ASSETS_COMPLETE');
