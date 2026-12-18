import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {json,owned,read,run} from './io.mjs';

export const voiceReferenceWheels=read(fileURLToPath(new URL('./voice-reference-wheels.json',import.meta.url)));
const receipt='genesis-voice-reference.json';

export function voiceReferenceReady(dataRoot){
 const directory=owned(dataRoot,'tts/reference-dependencies');
 const record=read(owned(directory,receipt),null);
 return record?.schema===1&&voiceReferenceWheels.every(row=>record.wheels?.[row.id]===row.sha256);
}

export async function stageVoiceReference({stage,python,runtime,obtained,signal}){
 const directory=owned(stage,'reference-dependencies'),wheels=owned(stage,'reference-wheels');
 const env={TEMP:stage,TMP:stage};
 fs.mkdirSync(wheels);
 for(const row of voiceReferenceWheels)fs.copyFileSync(obtained.get(row.id),owned(wheels,row.filename));
 const requirements=owned(stage,'reference-requirements.txt');
 fs.writeFileSync(requirements,voiceReferenceWheels.map(row=>`${row.name}==${row.version} --hash=sha256:${row.sha256}`).join('\n'));
 await run(python,['-I','-B','-m','pip','install','--isolated','--no-index','--no-deps','--no-compile',
  '--disable-pip-version-check','--no-cache-dir','--target',directory,'--find-links',wheels,'--require-hashes','-r',requirements],{signal,env});

 const probe=[
  'import sys',
  'sys.path[:0] = sys.argv[1:3]',
  'import librosa, numpy as np, soundfile as sf',
  'sample = np.sin(np.arange(4800) * (2 * np.pi * 250 / 48000)).astype(np.float32)',
  'sf.write(sys.argv[3], sample, 48000)',
  'audio, rate = librosa.load(sys.argv[3], sr=16000, mono=True)',
  'assert rate == 16000 and audio.shape == (1600,) and np.isfinite(audio).all()',
  'assert librosa.effects.trim(audio)[0].size > 0',
 ].join('\n');
 await run(python,['-I','-B','-c',probe,owned(runtime,'engine-dependencies/tts'),directory,owned(stage,'reference-check.wav')],
  {signal,env:{...env,HF_HUB_OFFLINE:'1',NUMBA_CACHE_DIR:owned(stage,'reference-cache')}});
 json(owned(directory,receipt),{schema:1,wheels:Object.fromEntries(voiceReferenceWheels.map(row=>[row.id,row.sha256]))});
 return directory;
}

export async function publishVoiceReference(dataRoot,stage,source){
 const target=owned(dataRoot,'tts/reference-dependencies'),previous=owned(stage,'previous-reference-dependencies');
 fs.mkdirSync(owned(dataRoot,'tts'),{recursive:true});
 const replace=fs.existsSync(target);
 if(replace)await fs.promises.rename(target,previous);
 try{await fs.promises.rename(source,target);}
 catch(error){if(replace)await fs.promises.rename(previous,target);throw error;}
 return async()=>{
  await fs.promises.rename(target,source);
  if(replace)await fs.promises.rename(previous,target);
 };
}
