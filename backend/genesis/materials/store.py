"""Read selected production files into project-owned copies; never extract paths."""
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile, BadZipFile
import hashlib
import json
import shutil
import stat
from PIL import Image
from genesis.storage.projects import atomic_json, safe_id, now
from genesis.materials.parser import sections, image_number, number as scene_number
from genesis.materials import partitions

IMAGES={'.png','.jpg','.jpeg','.webp'}
TEXT={'.txt','.md'}
MAX_FILES=500
MAX_TOTAL=512*1024*1024
MAX_FILE=80*1024*1024
MAX_TEXT=8*1024*1024


class MaterialStore:
    def __init__(self,projects,*,video_providers=None):
        self.projects=projects
        self.video_providers=video_providers

    def root(self,project_id):
        self.projects.get(project_id)
        return self.projects.directory(project_id)/'materials'

    def load(self,project_id,material_id):
        path=self.root(project_id)/safe_id(material_id)/'manifest.json'
        value=json.loads(path.read_text(encoding='utf-8'))
        if value['id']!=material_id:raise ValueError('제작 자료 번호를 확인하세요.')
        return value

    def public(self,value):
        return {key:value[key] for key in ('id','name','created_at','files','skipped')}

    def list(self,project_id):
        return [self.public(self.load(project_id,path.parent.name)) for path in sorted(self.root(project_id).glob('*/manifest.json'))]

    def import_files(self,project_id,paths):
        if not isinstance(paths,list) or not 1<=len(paths)<=8 or any(not isinstance(p,str) for p in paths):raise ValueError('제작 자료는 한 번에 1~8개 선택하세요.')
        # Validate every selected file before committing any project mutation.
        self.root(project_id).mkdir(parents=True,exist_ok=True)
        with TemporaryDirectory(prefix='.import-',dir=self.root(project_id)) as temporary:
            packs=[]
            for source in paths:
                source=Path(source)
                if source.is_symlink() or source.is_junction():raise ValueError('링크 대신 실제 제작 자료 폴더나 파일을 선택하세요.')
                source=source.resolve(strict=True)
                if not source.is_dir() and (not source.is_file() or source.suffix.lower() not in IMAGES|TEXT|{'.zip'}):raise ValueError('사진·TXT·MD·ZIP 제작 자료를 선택하세요.')
                if source.stat().st_size>MAX_TOTAL:raise ValueError('자료 용량이 512MB를 넘습니다. 나눠 첨부하세요.')
                pack={'id':uuid4().hex,'name':source.name,'created_at':now(),'files':[],'skipped':[]}
                folder=Path(temporary)/pack['id'];folder.mkdir()
                if source.is_dir():
                    files=sorted((p for p in source.iterdir() if p.is_file() and p.suffix.lower() in IMAGES|TEXT
                        and not p.is_symlink() and not p.is_junction()),key=lambda p:p.name.casefold())
                    if len(files)>MAX_FILES or sum(p.stat().st_size for p in files)>MAX_TOTAL:
                        raise ValueError('한 자료 폴더는 500개 파일·512MB 이내로 나눠 주세요.')
                    for path in (p for p in files if p.suffix.lower() in TEXT):
                        with path.open('rb') as stream:self._stage(pack,folder,path.name,stream,path.suffix.lower())
                        item=pack['files'][-1]
                        parsed,issues=sections((folder/item['id']).read_bytes().decode(item['encoding']))
                        if issues:raise ValueError(path.name+': '+'\n'.join(issues))
                        photo_names={p.name.casefold() for p in files if p.suffix.lower() in IMAGES}
                        for row in parsed:
                            if any(name.casefold() not in photo_names for name in row['images'].values()):
                                raise ValueError(f"{source.name} / {row['title']}: 원문에 지정한 사진이 같은 폴더에 없습니다.")
                        if not parsed:pack['files'].pop()
                    if not pack['files']:continue
                    for path in (p for p in files if p.suffix.lower() in IMAGES):
                        from genesis.chat.cancellation import checkpoint
                        checkpoint()
                        with path.open('rb') as stream:self._stage(pack,folder,path.name,stream,path.suffix.lower())
                elif source.suffix.lower()=='.zip':
                    try:
                        with ZipFile(source) as archive:
                            infos=archive.infolist();total=0;seen=set()
                            if len(infos)>MAX_FILES:raise ValueError('ZIP 파일 수가 500개를 넘습니다. 나눠 첨부하세요.')
                            for info in infos:
                                name=info.filename;relative=PurePosixPath(name.replace('\\','/'))
                                if relative.is_absolute() or PureWindowsPath(name).drive or '..' in relative.parts or '\x00' in name or ':' in name:raise ValueError('ZIP 안에 안전하지 않은 경로가 있습니다.')
                                mode=info.external_attr>>16
                                if stat.S_ISLNK(mode) or (stat.S_IFMT(mode) and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode))):raise ValueError('ZIP의 링크·특수 파일은 가져올 수 없습니다.')
                                if info.is_dir():continue
                                key=str(relative).casefold()
                                if key in seen:raise ValueError('ZIP에 같은 이름의 파일이 중복됩니다.')
                                seen.add(key);total+=info.file_size
                                if info.flag_bits&1:raise ValueError('암호화된 ZIP은 풀어서 제작 자료만 첨부하세요.')
                                if total>MAX_TOTAL or info.file_size>MAX_FILE:raise ValueError('ZIP의 해제 용량이 큽니다. 나눠 첨부하세요.')
                                suffix=relative.suffix.lower()
                                if suffix not in IMAGES|TEXT:pack['skipped'].append(name);continue
                                with archive.open(info) as stream:self._stage(pack,folder,name,stream,suffix)
                    except (BadZipFile,NotImplementedError,RuntimeError):raise ValueError('ZIP을 읽을 수 없습니다. 압축 형식을 확인하세요.') from None
                else:
                    with source.open('rb') as stream:self._stage(pack,folder,source.name,stream,source.suffix.lower())
                if not pack['files']:raise ValueError('첨부 자료에 읽을 수 있는 사진·TXT·MD가 없습니다.')
                atomic_json(folder/'manifest.json',pack);packs.append((pack,folder))
            with self.projects.lock:
                project=self.projects.get(project_id);created=[];destinations=[]
                try:
                    for pack,folder in packs:
                        for item in pack['files']:
                            if item['kind']!='image':continue
                            source=folder/item['id'];destination=self.projects.directory(project_id)/'inputs'/(uuid4().hex+Path(item['name']).suffix.lower())
                            destination.parent.mkdir(exist_ok=True);shutil.copyfile(source,destination);created.append(destination)
                            item['reference']=f'input:{len(project.inputs)}';project.inputs.append(str(destination))
                            project.input_metadata[str(destination)]={'name':PurePosixPath(item['name']).name,'created_at':pack['created_at']}
                        atomic_json(folder/'manifest.json',pack)
                        destination=self.root(project_id)/pack['id'];folder.replace(destination);destinations.append(destination)
                    self.projects.save(project)
                except BaseException:
                    for path in created:path.unlink(missing_ok=True)
                    for path in destinations:shutil.rmtree(path)
                    raise
            return [self.public(pack) for pack,_ in packs]

    def _stage(self,pack,folder,name,stream,suffix):
        limit=MAX_TEXT if suffix in TEXT else MAX_FILE
        data=stream.read(limit+1)
        if len(data)>limit:raise ValueError('사진은 80MB, 문서는 8MB 이내로 첨부하세요.')
        item={'id':uuid4().hex,'name':name,'kind':'document' if suffix in TEXT else 'image','size_bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
        path=folder/item['id'];path.write_bytes(data)
        if suffix in TEXT:
            try:data.decode('utf-8-sig')
            except UnicodeDecodeError:
                try:data.decode('cp949');item['encoding']='cp949'
                except UnicodeDecodeError:raise ValueError('문서를 UTF-8 TXT·MD로 저장한 뒤 첨부하세요.') from None
            item.setdefault('encoding','utf-8-sig')
            partitions.ensure(path,item)
        else:
            try:
                with Image.open(path) as image:
                    if image.width*image.height>40_000_000:raise ValueError('사진이 너무 큽니다. 4천만 픽셀 이내로 첨부하세요.')
                    if image.format not in {'PNG','JPEG','WEBP'}:raise ValueError('사진 형식을 확인하세요.')
                    image.verify()
            except (OSError,Image.DecompressionBombError):raise ValueError('첨부 사진을 읽을 수 없습니다.') from None
        pack['files'].append(item)

    def document(self,project_id,pack,item):
        path=(self.root(project_id)/pack['id']/safe_id(item['id'])).resolve(strict=True)
        if path.parent!=(self.root(project_id)/pack['id']).resolve():raise ValueError('제작 자료 위치를 확인하세요.')
        data=path.read_bytes()
        if len(data)>MAX_TEXT or hashlib.sha256(data).hexdigest()!=item['sha256']:raise ValueError('제작 자료 원본 복사본이 변경됐습니다. 다시 첨부하세요.')
        return data.decode(item['encoding'])

    def context(self,project_id,ids,messages=()):
        values=[];documents_left=24;images_left=16
        for pack_index,mid in enumerate(ids):
            pack=self.load(project_id,mid);files=[]
            public={'id':pack['id'],'name':pack['name'][:200],'created_at':pack['created_at'],'files':files,'skipped':[],
                'skipped_total':len(pack['skipped']),'files_total':len(pack['files']),
                'documents_total':sum(i['kind']=='document' for i in pack['files']),
                'images_total':sum(i['kind']=='image' for i in pack['files']),'index_tool':{'material_id':mid,'mode':'index'}}
            for item in pack['files']:
                if item['kind']=='document' and not documents_left:continue
                if item['kind']=='image' and not images_left:continue
                entry={**item,'name':item['name'][:256]}
                if item['kind']=='document':
                    index,text=self.document_index(project_id,pack,item)
                    entry.update(self.index_metadata(index));documents_left-=1
                    entry.update(self.read_coverage(pack,item,text,messages))
                else:entry['number']=image_number(item['name']);images_left-=1
                candidate=[*values,{**public,'files':[*files,entry]}]
                if len(partitions.encoded(candidate))>partitions.MAX_JSON_CHARS-1000*(len(ids)-pack_index-1):break
                files.append(entry)
            values.append(public)
        return values

    def document_index(self,project_id,pack,item):
        # Check original ownership, byte limit and hash before consulting derived data.
        self.document(project_id,pack,item)
        with self.projects.lock:
            return partitions.ensure(self.root(project_id)/pack['id']/safe_id(item['id']),item)

    @staticmethod
    def index_metadata(index):
        return {'sections':[partitions.preview(s) for s in index['sections'][:8]],
            'sections_total':index['sections_total'],'sections_next_offset':8 if index['sections_total']>8 else None,
            'part_count':index['part_count'],'target_json_chars':index['target_json_chars'],
            'issues':index['issues'][:8],'issues_total':len(index['issues'])}

    def section(self,project_id,material_id,document_id,number=None,kind=None,section_id=None):
        pack=self.load(project_id,material_id)
        docs=[i for i in pack['files'] if i['kind']=='document' and i['id']==document_id]
        if len(docs)!=1:raise ValueError('현재 제작 자료의 문서를 선택하세요.')
        if number is None and section_id is None:raise ValueError('원문 프롬프트 번호 또는 장면 ID를 지정하세요.')
        try:selected_number=scene_number(number) if number is not None else None
        except ValueError:raise ValueError('원문 프롬프트 번호를 확인하세요. 예: 2 또는 S02') from None
        if section_id is not None and not isinstance(section_id,str):raise ValueError('원문 장면 ID를 확인하세요.')
        index,text=self.document_index(project_id,pack,docs[0])
        rows=[s for s in index['sections'] if (selected_number is None or s['number']==selected_number) and (section_id is None or s['section_id']==section_id)]
        if not rows:raise ValueError('지정한 번호 또는 장면의 원문 프롬프트가 없습니다.')
        if len(rows)!=1:raise ValueError('이 문서의 번호가 중복됩니다. 고유 장면 ID로 선택하세요.')
        row=dict(rows[0])
        if row['issues']:raise ValueError('\n'.join(row['issues']))
        if kind is not None and kind not in {'image','video'}:raise ValueError('이미지·영상 종류를 확인하세요.')
        row['kind']=row['kind'] or kind
        if row['kind'] is not None and row['kind'] not in {'image','video'}:raise ValueError(f"{row['number']}번의 이미지·영상 종류를 지정하세요.")
        row['positive']=''.join(text[a:b] for a,b in row['spans']['positive'])
        row['negative']=''.join(text[a:b] for a,b in row['spans']['negative'])
        return {**row,'material_id':material_id,'document_id':document_id,'source_sha256':docs[0]['sha256']}

    @staticmethod
    def read_coverage(pack,item,text,messages):
        # Compare originals too: older operation records predate the hash/length
        # fields. Nothing in the stored conversation is rewritten or trusted as
        # a new instruction. EOF-only reads cannot establish full coverage.
        pages={}
        for message in messages:
            if message.role!='action' or message.action!='read_material' or message.ok is not True:continue
            try:
                args=json.loads(message.arguments or '{}');result=json.loads(message.content)
                if args.get('material_id')!=pack['id'] or result.get('ok') is not True:continue
                for doc in result.get('result',{}).get('documents',[]):
                    offset=doc.get('offset');part=doc.get('text')
                    if doc.get('id')!=item['id'] or type(offset) is not int or not 0<=offset<=len(text):continue
                    end=doc.get('end_offset',min(offset+24000,len(text)))
                    if type(end) is not int or not offset<=end<=len(text):continue
                    if not isinstance(part,str) or part!=text[offset:end]:continue
                    if 'end_offset' not in doc and part!=text[offset:offset+24000]:continue
                    if doc.get('sha256',item['sha256'])!=item['sha256']:continue
                    if not part and (text or offset):continue
                    pages[offset]={'offset':offset,'end':offset+len(part),'message_id':message.id}
            except (ValueError,TypeError,AttributeError):continue
        ranges=[]
        for page in sorted(pages.values(),key=lambda p:p['offset']):
            if ranges and page['offset']<=ranges[-1][1]:ranges[-1][1]=max(ranges[-1][1],page['end'])
            else:ranges.append([page['offset'],page['end']])
        return {'total_chars':len(text),'read_complete':bool(pages) and ranges==[[0,len(text)]],
                'read_ranges':ranges[:8],'read_page_count':len(pages),'read_page_records':list(pages.values())[-8:],
                'read_history_available':True}

    def read(self,project_id,payload):
        if not isinstance(payload,dict) or set(payload)-{'material_id','document_id','offset','mode','limit','part_index','number','section_id'} or not isinstance(payload.get('material_id'),str):raise ValueError('제작 자료 ID로 조회하세요. 일반 파일 경로는 읽을 수 없습니다.')
        mode=payload.get('mode','legacy')
        permitted={'legacy':{'material_id','document_id','offset','mode'},'index':{'material_id','document_id','offset','limit','mode'},
            'part':{'material_id','document_id','part_index','mode'},'section':{'material_id','document_id','number','section_id','mode'}}
        if mode not in permitted or set(payload)-permitted[mode]:raise ValueError('문서 조회 방식과 입력 필드를 확인하세요.')
        pack=self.load(project_id,payload['material_id']);offset=payload.get('offset',0)
        if type(offset) is not int or offset<0:raise ValueError('문서 읽기 위치를 확인하세요.')
        docs=[i for i in pack['files'] if i['kind']=='document' and (not payload.get('document_id') or i['id']==payload['document_id'])]
        if not docs:raise ValueError('이 자료에서 문서를 찾을 수 없습니다.')
        if mode=='index':
            limit=payload.get('limit',20)
            if type(limit) is not int or not 1<=limit<=100:raise ValueError('색인은 한 번에 1~100개 조회하세요.')
            if not payload.get('document_id'):
                if offset>len(docs):raise ValueError('문서 색인 위치를 확인하세요.')
                return {'documents':[{k:(i[k][:256] if k=='name' else i[k]) for k in ('id','name','size_bytes','sha256')} for i in docs[offset:offset+limit]],
                    'documents_total':len(docs),'offset':offset,'next_offset':offset+limit if offset+limit<len(docs) else None,'select_document':True}
            index,text=self.document_index(project_id,pack,docs[0]);rows=index['sections']
            if offset>len(rows):raise ValueError('장면 색인 위치를 확인하세요.')
            return {'documents':[{'id':docs[0]['id'],'name':docs[0]['name'][:1024],'sha256':docs[0]['sha256'],
                'sections':[partitions.preview(s) for s in rows[offset:offset+limit]],'sections_total':len(rows),
                'part_count':index['part_count'],'offset':offset,'next_offset':offset+limit if offset+limit<len(rows) else None}], 'authority':partitions.AUTHORITY}
        if len(docs)>1 and not payload.get('document_id'):return {'documents':[{'id':i['id'],'name':i['name'][:256]} for i in docs[:20]],'documents_total':len(docs),'next_offset':20 if len(docs)>20 else None,'select_document':True}
        index,text=self.document_index(project_id,pack,docs[0])
        if mode=='part':
            part_index=payload.get('part_index',0)
            if type(part_index) is not int or not 0<=part_index<index['part_count']:raise ValueError('원문 분할 번호를 확인하세요.')
            part=index['parts'][part_index]
            return partitions.response(docs[0],index,part,text[part['offset']:part['end_offset']])
        if mode=='section':
            row=self.section(project_id,pack['id'],docs[0]['id'],payload.get('number'),section_id=payload.get('section_id'))
            start,end=row['offset'],row['end_offset'];part_indices=[p['part_index'] for p in index['parts'] if p['offset']<end and p['end_offset']>start]
            page={'id':docs[0]['id'],'name':docs[0]['name'][:1024],'sha256':docs[0]['sha256'],'total_chars':len(text),
                'text':text[start:end],'offset':start,'end_offset':end,'next_offset':None,'mode':'section',
                'section':partitions.preview(row),'partial':False,'part_indices':part_indices[:8],'part_count':index['part_count']}
            answer={'documents':[page],'authority':partitions.AUTHORITY}
            if len(partitions.encoded(answer))>partitions.MAX_JSON_CHARS:
                # A giant scene remains one source selection. Transport fragments are explicit.
                first_part=index['parts'][part_indices[0]]
                end=min(end,first_part['end_offset']);low=start;high=end
                page.update(partial=True,next_part_index=part_indices[0])
                while low<high:
                    middle=(low+high+1)//2
                    page.update(text=text[start:middle],end_offset=middle,next_offset=middle)
                    if len(partitions.encoded(answer))<=partitions.MAX_JSON_CHARS:low=middle
                    else:high=middle-1
                page.update(text=text[start:low],end_offset=low,next_offset=low,
                    next_part_index=part_indices[0]+1 if low==first_part['end_offset'] else part_indices[0])
            return answer
        return {'documents':[{'id':docs[0]['id'],'name':docs[0]['name'],'sha256':docs[0]['sha256'],'total_chars':len(text),'text':text[offset:offset+24000],'offset':offset,'next_offset':offset+24000 if len(text)>offset+24000 else None,**self.index_metadata(index)}],'authority':partitions.AUTHORITY}

    def entries(self,project_id,payload,*,video_only=False,video_providers=None):
        video_providers=video_providers or self.video_providers
        if not isinstance(payload,dict) or set(payload)-{'material_ids','numbers','kind','request'}:raise ValueError('자료 ID·번호·생성 설정만 지정하세요.')
        ids=payload.get('material_ids')
        if not isinstance(ids,list) or not 1<=len(ids)<=8 or len(ids)!=len(set(ids)) or any(not isinstance(i,str) for i in ids):raise ValueError('제작 자료를 선택하세요.')
        numbers=payload.get('numbers')
        if numbers is not None and (not isinstance(numbers,list) or not numbers):raise ValueError('추가할 프롬프트 번호를 확인하세요.')
        try:wanted={scene_number(n) for n in numbers} if numbers else None
        except ValueError:raise ValueError('추가할 프롬프트 번호를 확인하세요. 예: 2 또는 S02') from None
        patch=payload.get('request',{})
        from genesis.materials.sources import validate_source_patch,merge_source_request
        validate_source_patch(patch)
        documents=[];images=[];seen=set();errors=[]
        for mid in ids:
            pack=self.load(project_id,mid)
            for item in pack['files']:
                if item['kind']=='image':images.append(item)
                else:
                    parsed,issues=sections(self.document(project_id,pack,item),source_sha256=item['sha256'])
                    if not parsed:errors.append(item['name']+': 번호가 붙은 프롬프트 단락을 확인하세요. 예: ## 01 Video / 긍정 프롬프트 / 부정 프롬프트')
                    documents.extend({**row,'_source':{'material_id':mid,'document_id':item['id'],
                        'number':row['number'],'source_sha256':item['sha256']}} for row in parsed)
        entries=[]
        for section in sorted(documents,key=lambda row:int(row['number'])):
            num=section['number']
            if wanted is not None and num not in wanted:continue
            if num in seen:errors.append(f'{num}번 프롬프트가 여러 문서에 중복됩니다.')
            seen.add(num);errors.extend(section['issues'])
            kind='video' if video_only else section['kind'] or payload.get('kind')
            if kind not in {'image','video'}:errors.append(f'{num}번의 이미지·영상 종류를 지정하세요.');continue
            image_id=patch.get('model_id',section['settings'].get('model_id',self.projects.get(project_id).requests.get('image',{}).get('model_id','z-image-turbo')))
            caps=None
            if kind=='video' and video_providers is not None:
                model_id=patch.get('model_id',self.projects.get(project_id).requests.get('video',{}).get('model_id','ltx-2.3'))
                caps=video_providers.get(model_id)['capabilities']
            selected_explicit={role:[image for image in images if PurePosixPath(image['name']).name.casefold()==PureWindowsPath(name.replace('/','\\')).name.casefold()]
                for role,name in section['images'].items()}
            if ((kind=='video')) and section['images'] and not any(selected_explicit.values()):
                # Validate every selected original before any shared photo is
                # copied. Single and batch preparation use the same binding.
                from genesis.materials.sources import MaterialSource
                from genesis.contracts.queue import QueueEntryInput
                source=section['_source']
                try:
                    for name in section['images'].values():
                        photo_number=image_number(PureWindowsPath(name.replace('/','\\')).name)
                        if photo_number is not None and photo_number!=num:raise ValueError(f'{num}번 사진 번호가 원문 장면과 다릅니다.')
                    _,original,_=MaterialSource(self).prepare(project_id,source,kind,image_model_id=(None))
                    if caps:
                        from genesis.materials.sources import video_material_request
                        original=video_material_request(original,caps)
                    defaults=dict(self.projects.get(project_id).requests.get(kind,{}))
                    raw=merge_source_request(original,patch)
                    if isinstance(raw.get('resolution'),dict):raw['resolution']={**defaults.get('resolution',{}),**raw['resolution']}
                    QueueEntryInput(kind=kind,request={**defaults,**raw,'project_id':project_id})
                    entries.append({'kind':kind,'title':section['title'],'material_source':source,'request':dict(patch)})
                except ValueError as exc:errors.append(f'{num}번: {exc}')
                continue
            raw={**section['settings'],**patch,'prompt':section['positive']}
            if (kind=='video'):
                raw['negative_prompt']=section['negative']
                matched={role:[] for role in ('start','end')}
                explicit=section['images']
                candidates=[i for i in images if image_number(i['name'])==num]
                if explicit:
                    for role,name in explicit.items():
                        found=selected_explicit[role]
                        if len(found)!=1 or image_number(found[0]['name']) not in {None,num}:errors.append(f'{num}번 {role} 사진 연결을 확인하세요.')
                        else:matched[role]=found
                elif len(candidates)==1:matched['start']=candidates
                elif candidates:
                    import re
                    for image in candidates:
                        stem=PurePosixPath(image['name']).stem
                        role='start' if re.search(r'(?i)(?:^|[_ -])(?:start|first|시작)(?:$|[_ -])',stem) else 'end' if re.search(r'(?i)(?:^|[_ -])(?:end|last|끝)(?:$|[_ -])',stem) else None
                        if role:matched[role].append(image)
                    if len(candidates)!=2 or any(len(matched[r])!=1 for r in ('start','end')):errors.append(f'{num}번 사진이 여러 장입니다. 시작·끝 파일명을 명시하세요. 예: {num}_start.png, {num}_end.png')
                for role in ('start','end'):
                    raw[role+'_image_path']=matched[role][0]['reference'] if len(matched[role])==1 else None
                    if len(matched[role])==1:
                        image=matched[role][0];project=self.projects.get(project_id)
                        try:
                            path=Path(project.inputs[int(image['reference'].split(':')[1])]).resolve()
                            if not path.is_relative_to((self.projects.directory(project_id)/'inputs').resolve()) or not path.is_file():raise ValueError()
                            with path.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
                            if actual!=image['sha256']:raise ValueError()
                        except (OSError,ValueError,IndexError):errors.append(f'{num}번 {role} 사진 복사본이 원문과 다릅니다.')
                raw['reference_image_paths']=[]
                if caps:
                    from genesis.materials.sources import video_material_request
                    raw=video_material_request(raw,caps)
            entries.append({'kind':kind,'title':section['title'],'request':raw})
        if wanted and wanted-seen:errors.append('프롬프트가 없는 번호: '+', '.join(sorted(wanted-seen,key=int)))
        if errors:raise ValueError('\n'.join(dict.fromkeys(errors)))
        if not entries:raise ValueError('추가할 번호별 프롬프트가 없습니다.')
        # Selected photo packs already own their inputs. Validate their settings
        # too, before a later AppActions.entry can import any shared fallback.
        from genesis.contracts.queue import QueueEntryInput
        for entry in entries:
            if 'material_source' in entry:continue
            defaults=dict(self.projects.get(project_id).requests.get(entry['kind'],{}));raw=dict(entry['request'])
            if isinstance(raw.get('resolution'),dict):raw['resolution']={**defaults.get('resolution',{}),**raw['resolution']}
            try:QueueEntryInput(kind=entry['kind'],request={**defaults,**raw,'project_id':project_id})
            except ValueError:raise ValueError(f"{entry['title']} 생성 설정을 확인하세요.") from None
        return entries
