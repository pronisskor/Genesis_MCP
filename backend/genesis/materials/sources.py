"""Bind a document scene to exact prompts and registered photo originals."""
import hashlib
from pathlib import Path,PurePosixPath,PureWindowsPath
from fastapi import HTTPException
from genesis.storage import references
from genesis.storage.shared_references import SharedReferenceStore
from genesis.chat.cancellation import checkpoint


def digest(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def video_material_request(raw, capabilities):
    """Adapt photo roles only; original prompt characters remain authoritative."""
    value=dict(raw)
    if not capabilities.get('negative_prompt',True) and value.get('negative_prompt'):
        raise ValueError('선택한 영상 모델은 원문의 부정 프롬프트를 지원하지 않습니다.')
    if capabilities.get('input_mode')=='references':
        value.update(reference_image_paths=[value[key] for key in ('start_image_path','end_image_path') if value.get(key)],
                     start_image_path=None,end_image_path=None)
    return value


def validate_source_patch(patch):
    if not isinstance(patch, dict) or set(patch) & {'prompt', 'negative_prompt', 'project_id', 'start_image_path', 'end_image_path', 'reference_image_paths', 'qwen'}:
        raise ValueError('원문 프롬프트와 번호 연결 사진은 바꿀 수 없습니다.')


def merge_source_request(original, patch):
    value = {**original, **patch}
    return value




class MaterialSource:
    def __init__(self,materials):self.materials=materials;self.projects=materials.projects

    def prepare(self,project_id,source,kind,*,image_model_id=None):
        allowed={'material_id','document_id','number','section_id','source_sha256','reference_id','end_reference_id','folder_id'}
        if not isinstance(source,dict) or set(source)-allowed or kind not in {'image','video'}:raise ValueError('제작 자료의 원문 장면을 선택하세요.')
        if not isinstance(source.get('material_id'),str):raise ValueError('제작 자료 번호를 확인하세요.')
        section=self.materials.section(project_id,source['material_id'],source.get('document_id'),source.get('number'),kind=kind,section_id=source.get('section_id'))
        if section.get('kind') and section['kind']!=kind:raise ValueError('원문 프롬프트의 이미지·영상 종류와 요청 종류가 다릅니다.')
        if source.get('source_sha256',section['source_sha256'])!=section['source_sha256']:raise ValueError('선택한 제작 자료 원문이 달라졌습니다. 원문을 다시 확인하세요.')
        raw={**section['settings'],'prompt':section['positive']}
        if kind=='video':raw.update(negative_prompt=section['negative'],start_image_path=None,end_image_path=None,reference_image_paths=[])
        image_id=image_model_id or raw.get('model_id') or self.projects.get(project_id).requests.get('image',{}).get('model_id','z-image-turbo')
        bindings={}
        images=dict(section.get('images',{}))
        if (kind=='video'):
            for role,key in [('start','reference_id'),('end','end_reference_id')]:
                name=images.get(role)
                explicit=source.get(key)
                if name or explicit:
                    bindings[role]=self.photo(project_id,section,name,explicit,source.get('folder_id'))
                    raw[role+'_image_path']=str(bindings[role]['path'])
        return section,raw,bindings

    def photo(self,project_id,section,name,explicit,folder_id):
        basename=PureWindowsPath(name.replace('/','\\')).name if name else None
        if explicit is not None and not isinstance(explicit,str):raise ValueError('등록된 레퍼런스 번호로 사진을 선택하세요.')
        # Imported pack photos are already project-owned. Check their original
        # manifest hash as well as existence; a modified copy is never reused.
        pack=self.materials.load(project_id,section['material_id'])
        local=[i for i in pack['files'] if i['kind']=='image' and (not basename or PurePosixPath(i['name']).name.casefold()==basename.casefold())]
        if explicit and explicit.startswith('input:'):
            local=[i for i in local if i.get('reference')==explicit]
            if len(local)!=1:raise ValueError('선택한 사진이 원문 장면의 사진과 일치하지 않습니다.')
        if local and not folder_id and (not explicit or explicit.startswith('input:')):
            if len(local)!=1:raise ValueError('원문 장면에 같은 이름의 사진이 여러 장입니다. 사진을 지정하세요.')
            item=local[0];project=self.projects.get(project_id);index=int(item['reference'].split(':')[1])
            if not 0<=index<len(project.inputs):raise ValueError('원문 사진 연결을 찾을 수 없습니다.')
            path=Path(project.inputs[index]).resolve();container=(self.projects.directory(project_id)/'inputs').resolve()
            if not path.is_relative_to(container) or not path.is_file() or digest(path)!=item['sha256']:raise ValueError('원문 사진 복사본이 변경되어 생성하지 않았습니다.')
            return {'path':path,'sha256':item['sha256'],'reference_id':None}
        library=SharedReferenceStore(self.projects)
        try:
            with self.projects.lock,library.lock:
                data,_=library.sync()
                selected=library.folder_id(data,project_id,folder_id) if folder_id else None
                if explicit:
                    identifier=library.reference_id(data,project_id,explicit)
                    candidates=[data['items'][identifier]]
                    if selected is not None and candidates[0].get('folder_id')!=selected:raise ValueError('선택한 사진이 지정한 레퍼런스 폴더에 없습니다.')
                else:
                    hint=section.get('image_folder_hint')
                    if selected is None and hint:
                        folders=[f['id'] for f in data['folders'].values() if f['name'].casefold()==hint.casefold()]
                        if len(folders)>1:raise ValueError('사진 폴더가 여러 개입니다. 사용할 폴더를 지정하세요.')
                        if folders:selected=folders[0]
                    candidates=[i for i in data['items'].values() if i['id'] not in data['deleted_ids'] and
                        (not basename or i['name'].casefold()==basename.casefold()) and (selected is None or i.get('folder_id')==selected)]
                if len(candidates)!=1:raise ValueError('원문에 맞는 등록 사진을 하나로 확인할 수 없습니다. 레퍼런스 사진 또는 폴더를 지정하세요.')
                item=candidates[0]
                if basename and item['name'].casefold()!=basename.casefold():raise ValueError('선택한 사진이 원문 장면의 사진과 일치하지 않습니다.')
                path=library.asset_path(item,verify=True)
                return {'path':path,'sha256':item['sha256'],'reference_id':item['id']}
        except HTTPException as exc:raise ValueError(str(exc.detail)) from None

    def bind(self,project_id,bindings,*,input_mode='start_end'):
        paths={}
        for role,value in bindings.items():
            checkpoint()
            try:path=references.select(self.projects,project_id,value['reference_id']) if value['reference_id'] else value['path']
            except HTTPException as exc:raise ValueError(str(exc.detail)) from None
            if digest(path)!=value['sha256']:raise ValueError('선택한 사진 복사본이 원문과 달라 생성하지 않았습니다.')
            paths[role+'_image_path']=str(path)
        return video_material_request(paths,{'input_mode':input_mode})
