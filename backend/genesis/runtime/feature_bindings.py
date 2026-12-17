"""Explicit local feature paths; no model discovery, downloads, or GPU imports."""
import json
import os
from pathlib import Path
import stat

KEYS = {'video_models','image_models','voice_root','music_models','music_sdk','cut_models','cut_cuda','ffmpeg'}

def local_path(value):
    if not isinstance(value,str) or not value or not Path(value).is_absolute():
        raise ValueError('기능 연결에는 절대 경로를 사용하세요.')
    path=Path(value).absolute()
    for item in (path,*path.parents):
        try:info=item.lstat()
        except FileNotFoundError:continue
        if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&0x400:
            raise ValueError('기능 연결에 재분석 경로를 사용할 수 없습니다.')
    return path

class FeatureBindings:
    def __init__(self,root,runtime):
        self.paths={};file=Path(root)/'setup/feature-links.json'
        if not file.is_file():return
        local_path(str(file))
        if file.stat().st_size>65536:raise ValueError('기능 연결 기록이 너무 큽니다.')
        value=json.loads(file.read_text(encoding='utf-8-sig'))
        if (set(value)-{'schema_version','product','paths'} or value.get('schema_version')!=1
                or value.get('product')!='com.genesis.mcp' or not isinstance(value.get('paths'),dict)
                or set(value['paths'])-KEYS):
            raise ValueError('기능 연결 기록을 확인하세요.')
        self.paths={key:local_path(path) for key,path in value['paths'].items()}
        if any(key.startswith('cut_') for key in self.paths):
            if runtime is None or runtime.mode!='common':raise ValueError('컷 편집의 공통 Python 연결을 확인하세요.')
            os.environ['GENESIS_CUT_RUNTIME']=str(runtime.runtime_root)
            for key,env in [('cut_models','GENESIS_CUT_MODELS'),('cut_cuda','GENESIS_CUT_CUDA_DLLS'),('ffmpeg','GENESIS_FFMPEG')]:
                if key in self.paths:os.environ[env]=str(self.paths[key])

    def get(self,key,default=None):return self.paths.get(key,default)

    def music_config(self):
        if not any(key in self.paths for key in ('music_models','music_sdk')):return None
        from genesis.music.runtime import configuration
        return configuration(model_root=self.get('music_models'),sdk_root=self.get('music_sdk'))
