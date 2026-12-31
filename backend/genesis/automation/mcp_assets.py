"""Owned asset references and bounded explicit previews; listing never probes videos."""
import base64
import hashlib
from io import BytesIO
import json
from pathlib import Path, PureWindowsPath
import re
import stat
from uuid import uuid4
from PIL import Image, ImageOps
from genesis.storage.projects import atomic_json, safe_id
from genesis.automation.mcp_dispatch import McpError


def unlinked(path):
    for value in (path, *path.parents):
        info = value.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:
            raise McpError('PERMISSION_DENIED')
    return path


def owned_source(grant, root_id, relative):
    root = next((row['path'] for row in grant.import_roots if row['id']==root_id),None)
    parts = relative.replace('\\','/').split('/')
    if root is None or not parts or any(part in {'','.', '..'} for part in parts) or ':' in relative or '\x00' in relative:
        raise McpError('PERMISSION_DENIED')
    root=unlinked(Path(root)).resolve(strict=True)
    source=unlinked(root.joinpath(*parts)).resolve(strict=True)
    if not source.is_relative_to(root) or not source.is_file():raise McpError('PERMISSION_DENIED')
    return source


class McpAssets:
    def __init__(self, app):
        self.app,self.projects=app,app.state.projects

    def folder(self, project_id):
        self.projects.get(project_id)
        return self.projects.directory(project_id)/'mcp-assets'

    def registry(self, project_id):
        file=self.folder(project_id)/'index.json'
        return json.loads(file.read_text(encoding='utf-8')) if file.is_file() else {}

    def import_file(self, args, grant):
        kind,project_id=args['kind'],args['project_id']
        tag=args.get('h3_reference_tag')
        if tag is not None and (kind!='image' or tag not in {'CHAR','BG','PROP'}):raise McpError('INVALID_INPUT')
        source=owned_source(grant,args['root_id'],args['relative_path'])
        suffix=source.suffix.lower()
        maximum={'image':80*1024**2,'audio':16*1024**2,'video':2*1024**3,'subtitle':2*1024**2}[kind]
        if source.stat().st_size>maximum:raise McpError('LIMIT_EXCEEDED')
        formats={'image':{'.png','.jpg','.jpeg','.webp'},'audio':{'.wav','.mp3','.m4a','.flac'},'video':{'.mp4','.mov','.mkv','.webm','.avi','.m4v'},'subtitle':{'.srt','.vtt','.json'}}
        if suffix not in formats[kind]:raise McpError('INVALID_INPUT')
        with self.projects.lock:
            if kind=='image':
                with Image.open(source) as image:
                    if image.width*image.height>40_000_000:raise McpError('LIMIT_EXCEEDED')
                    image.verify()
                if tag is None:copied=self.projects.import_input(project_id,source)
                else:
                    from genesis.video.minimax_h3.reference_sizing import tagged_name
                    copied=self.projects.import_inputs(project_id,[source],display_name=lambda name:tagged_name(name,tag))[0]
                project=self.projects.get(project_id)
                return {'asset_id':'input:'+str(project.inputs.index(copied)),'name':project.input_metadata[copied]['name'],'kind':'image'}
            if kind=='video':
                from genesis.upscale.media import MediaStore
                record=MediaStore(self.projects).import_file(project_id,source)
                return {'asset_id':record.id,**record.model_dump()}
            if kind=='audio' and args.get('purpose','h3_reference')=='h3_reference':
                from genesis.video.h3_reference_audio import import_audio
                record=import_audio(self.projects,project_id,source.name,source.read_bytes())
                return {'asset_id':'audio:'+record['id'],'h3_audio_reference_id':record['id'],**record}
            if kind=='audio' and args.get('purpose')=='voice_reference':
                record=self.app.state.tts.import_reference(project_id,source.read_bytes(),suffix)
                identity=record.get('id') or record.get('voice_id')
                records=self.registry(project_id)
                records['voice:'+identity]={'kind':'voice','name':source.name,'voice_id':identity}
                atomic_json(self.folder(project_id)/'index.json',records)
                return {'asset_id':'voice:'+identity,'voice_id':identity}
            folder=self.folder(project_id);folder.mkdir(parents=True,exist_ok=True)
            identity=uuid4().hex;filename=identity+suffix;destination=folder/filename
            if kind=='subtitle':
                text=source.read_text(encoding='utf-8-sig')
                if suffix=='.json':
                    value=json.loads(text)
                    if not isinstance(value,dict) or not isinstance(value.get('segments'),list):raise McpError('INVALID_INPUT')
                destination.write_text(text,encoding='utf-8')
            else:
                # Editing audio is retained as owned media, independently of voice cloning.
                with source.open('rb') as reader,destination.open('xb') as writer:
                    while chunk:=reader.read(1024*1024):writer.write(chunk)
            records=self.registry(project_id)
            prefix='subtitle' if kind=='subtitle' else 'audio'
            records[prefix+':'+identity]={'file':filename,'kind':kind,'name':source.name,'size_bytes':destination.stat().st_size}
            atomic_json(folder/'index.json',records)
            return {'asset_id':prefix+':'+identity,'kind':kind,'name':source.name}

    def list(self, project_id, offset, limit):
        project=self.projects.get(project_id)
        values=[{'asset_id':'input:'+str(n),'kind':'image','name':project.input_metadata.get(file,{}).get('name',Path(file).name)} for n,file in enumerate(project.inputs)]
        from genesis.upscale.media import MediaStore
        values += [{'asset_id':'media:'+identity,**row['info']} for identity,row in MediaStore(self.projects).records(project_id).items()]
        audio=self.projects.directory(project_id)/'h3-audio-references'
        if audio.is_dir():
            for file in audio.glob('*.json'):
                row=json.loads(unlinked(file).read_text(encoding='utf-8'))
                values.append({'asset_id':'audio:'+row['id'],'kind':'audio',**row})
        values += [{'asset_id':identity,**{key:value for key,value in row.items() if key!='file'}} for identity,row in self.registry(project_id).items()]
        return {'items':values[offset:offset+limit],'total':len(values),'next_offset':offset+limit if offset+limit<len(values) else None}

    def resolve(self, project_id, asset_id):
        project=self.projects.get(project_id)
        kind,identity=asset_id.split(':',1)
        base=self.projects.directory(project_id).resolve()
        if kind=='input':
            if not re.fullmatch(r'0|[1-9][0-9]*',identity) or int(identity)>=len(project.inputs):raise McpError('NOT_FOUND')
            target=Path(project.inputs[int(identity)])
            root=base/'inputs'
        elif kind=='result':
            row=next((row for row in project.results if row.id==identity),None)
            if row is None:raise McpError('NOT_FOUND')
            target,root=Path(row.path),base/'results'
        elif kind=='media':
            from genesis.upscale.media import MediaStore
            record=MediaStore(self.projects).records(project_id).get(safe_id(identity))
            if record is None:raise McpError('NOT_FOUND')
            root=base/'upscale-inputs';target=root/record['file']
        else:
            safe_id(identity)
            registry=self.registry(project_id)
            if kind=='voice':
                row=self.app.state.tts.voice(identity)
                clip=next((row for row in self.app.state.tts.clips(project_id) if row['id']==identity),None)
                if row is None and clip is None:raise McpError('NOT_FOUND')
                if not clip and asset_id not in registry and (not row or row.get('project_id')!=project_id):raise McpError('PERMISSION_DENIED')
                root=self.app.state.tts.root/'audio';target=root/(identity+'.wav')
            elif asset_id in registry:
                root=self.folder(project_id);target=root/registry[asset_id]['file']
            elif kind=='audio':root=base/'h3-audio-references';target=root/(identity+'.wav')
            elif kind=='music':
                target=self.app.state.music.store.audio(project_id,identity,'wav');root=target.parent
            else:raise McpError('NOT_FOUND')
        target=unlinked(target).resolve(strict=True)
        if not target.is_relative_to(root.resolve()) or not target.is_file():raise McpError('PERMISSION_DENIED')
        return target

    def describe(self, project_id, asset_id):
        target=self.resolve(project_id,asset_id)
        value={'asset_id':asset_id,'size_bytes':target.stat().st_size,'uri':f'genesis://projects/{project_id}/assets/{asset_id}'}
        if target.suffix.lower() in {'.png','.jpg','.jpeg','.webp'}:
            value.update(self.preview(target))
        else:
            # Only an explicit asset request probes its selected media.
            from genesis.upscale.media import inspect_media,VIDEO_EXTENSIONS
            if target.suffix.lower() in VIDEO_EXTENSIONS:value['media']=inspect_media(target).model_dump()
        return value

    @staticmethod
    def preview(target, edge=512):
        with Image.open(target) as source:
            image=ImageOps.exif_transpose(source).convert('RGB');image.thumbnail((edge,edge))
            output=BytesIO();image.save(output,format='JPEG',quality=75)
        data=output.getvalue()
        if len(data)>400000:raise McpError('LIMIT_EXCEEDED')
        return {'width':image.width,'height':image.height,'inline_image':{'mime_type':'image/jpeg','base64':base64.b64encode(data).decode('ascii'),'sha256':hashlib.sha256(data).hexdigest()}}
