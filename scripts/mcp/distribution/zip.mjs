// Bounded streaming reader for the pinned non-spanned ZIP/DEFLATE components.
// Runtime wheels are installed by pip. ZIP64 archives are explicitly rejected.
import fs from 'node:fs';import path from 'node:path';import {Transform} from 'node:stream';import {pipeline} from 'node:stream/promises';import {createInflateRaw,crc32} from 'node:zlib';
function member(name){if(!name||name.length>220||/[\\:\x00-\x1f<>"|?*]/.test(name)||name.startsWith('/')||name.replace(/\/$/,'').split('/').some(p=>!p||p==='.'||p==='..'||/[ .]$/.test(p)||/^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(p)))throw Error('INVALID_ARCHIVE_PATH');return name;}
function noLinks(file){for(let at=path.resolve(file);;at=path.dirname(at)){if(fs.existsSync(at)&&fs.lstatSync(at).isSymbolicLink())throw Error('LINKED_ARCHIVE_DESTINATION');if(path.dirname(at)===at)return;}}
export async function extractZip(archive,destination,{maximumBytes=16*1024**3,maximumFiles=100000,signal,only='all'}={}){
 noLinks(archive);noLinks(destination);const input=await fs.promises.open(archive,'r');
 const read=async(position,size)=>{if(!Number.isSafeInteger(position)||position<0||size<0||position+size>length)throw Error('INVALID_ARCHIVE_BOUNDS');const buffer=Buffer.alloc(size);let done=0;while(done<size){const result=await input.read(buffer,done,size-done,position+done);if(!result.bytesRead)throw Error('TRUNCATED_ARCHIVE');done+=result.bytesRead;}return buffer;};let length;
 try{
  length=(await input.stat()).size;if(length<22||length>=0xffffffff)throw Error('UNSUPPORTED_ARCHIVE_SIZE');const tail=await read(Math.max(0,length-65557),Math.min(length,65557));let end=-1;
  for(let at=tail.length-22;at>=0;at--)if(tail.readUInt32LE(at)===0x06054b50&&at+22+tail.readUInt16LE(at+20)===tail.length){end=at;break;}
  if(end<0)throw Error('ARCHIVE_DIRECTORY_MISSING');const count=tail.readUInt16LE(end+10),size=tail.readUInt32LE(end+12),offset=tail.readUInt32LE(end+16),endOffset=length-tail.length+end;
  if(tail.readUInt16LE(end+4)||tail.readUInt16LE(end+6)||tail.readUInt16LE(end+8)!==count||count===65535||count>maximumFiles||size>32*1024**2||offset+size!==endOffset)throw Error('UNSUPPORTED_ARCHIVE_DIRECTORY');
  const directory=await read(offset,size),rows=[],names=new Set();let at=0,total=0;
  for(let index=0;index<count;index++){
   if(at+46>directory.length||directory.readUInt32LE(at)!==0x02014b50)throw Error('INVALID_ARCHIVE_DIRECTORY');const flags=directory.readUInt16LE(at+8),method=directory.readUInt16LE(at+10),compressed=directory.readUInt32LE(at+20),bytes=directory.readUInt32LE(at+24),nameSize=directory.readUInt16LE(at+28),extra=directory.readUInt16LE(at+30),comment=directory.readUInt16LE(at+32),attributes=directory.readUInt32LE(at+38),local=directory.readUInt32LE(at+42),next=at+46+nameSize+extra+comment;
   if(next>directory.length||flags&~0x080e||flags&1||![0,8].includes(method)||directory.readUInt16LE(at+34)||[compressed,bytes,local].includes(0xffffffff)||((attributes>>>16)&0xf000)===0xa000||(attributes&0x400))throw Error('UNSUPPORTED_ARCHIVE_MEMBER');
   const raw=directory.subarray(at+46,at+46+nameSize);if(!(flags&0x800)&&raw.some(b=>b>127))throw Error('AMBIGUOUS_ARCHIVE_ENCODING');const name=member(new TextDecoder('utf-8',{fatal:true}).decode(raw));if(names.has(name.toLowerCase()))throw Error('DUPLICATE_ARCHIVE_MEMBER');names.add(name.toLowerCase());total+=bytes;if(total>maximumBytes)throw Error('ARCHIVE_EXPANSION_EXCEEDED');
   const header=await read(local,30);if(header.readUInt32LE(0)!==0x04034b50||header.readUInt16LE(6)!==flags||header.readUInt16LE(8)!==method||!(await read(local+30,header.readUInt16LE(26))).equals(raw))throw Error('ARCHIVE_HEADER_DIFFERS');const start=local+30+header.readUInt16LE(26)+header.readUInt16LE(28);if(start+compressed>offset)throw Error('INVALID_ARCHIVE_DATA');
   rows.push({name,bytes,compressed,method,start,local,crc:directory.readUInt32LE(at+16)});at=next;
  }
  if(at!==directory.length)throw Error('ARCHIVE_DIRECTORY_SIZE_DIFFERS');const spans=[...rows].sort((a,b)=>a.local-b.local);for(let n=1;n<spans.length;n++)if(spans[n].local<spans[n-1].start+spans[n-1].compressed)throw Error('OVERLAPPING_ARCHIVE_DATA');
  const root=path.resolve(destination);fs.mkdirSync(root,{recursive:true});
  for(const row of rows){signal?.throwIfAborted();if(row.name.endsWith('/')){if(row.bytes)throw Error('INVALID_ARCHIVE_DIRECTORY_ENTRY');continue;}if(only==='node'&&!/^node-v24\.24\.0-win-x64\/(node\.exe|LICENSE)$/.test(row.name))continue;
   const file=path.resolve(root,...row.name.split('/'));if(!file.toLowerCase().startsWith(root.toLowerCase()+path.sep))throw Error('ARCHIVE_PATH_ESCAPED');noLinks(file);await fs.promises.mkdir(path.dirname(file),{recursive:true});noLinks(file);let count=0,crc=0;const check=new Transform({transform(chunk,encoding,callback){count+=chunk.length;if(count>row.bytes){callback(Error('ARCHIVE_MEMBER_SIZE_EXCEEDED'));return;}crc=crc32(chunk,crc);callback(null,chunk);}});
   const output=await fs.promises.open(file,'wx');let failure;
   try{if(row.compressed===0){if(row.bytes||row.crc)throw Error('INVALID_EMPTY_ARCHIVE_MEMBER');}else{const source=fs.createReadStream(archive,{fd:input.fd,autoClose:false,start:row.start,end:row.start+row.compressed-1});await pipeline(...[source,...(row.method===8?[createInflateRaw()]:[]),check,fs.createWriteStream(file,{fd:output.fd,autoClose:false})],{signal});if(count!==row.bytes||crc!==row.crc)throw Error('ARCHIVE_CRC_MISMATCH');}}
   catch(error){failure=error;}finally{await output.close();}
   if(failure){await fs.promises.unlink(file);throw failure;}
  }
 }finally{await input.close();}
}
