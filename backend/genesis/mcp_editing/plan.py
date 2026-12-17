import json
import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

REF = r'^(?:input:(?:0|[1-9][0-9]*)|(?:result|media|audio|voice|music|subtitle|edit-result):[a-f0-9]{32})$'
class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
class Viewport(Strict):
    width: int = Field(ge=64, le=3840)
    height: int = Field(ge=64, le=3840)
class Clip(Strict):
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    asset_id: str = Field(pattern=REF)
    in_: float = Field(alias='in', ge=0, le=3600)
    out: float = Field(gt=0, le=3600)
    timeline_start: float = Field(ge=0, le=600)
    volume: float = Field(default=1, ge=0, le=2)
    layout: Literal['contain','cover'] = 'contain'
class Caption(Strict):
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    start: float = Field(ge=0, le=600)
    end: float = Field(gt=0, le=600)
    text: str = Field(max_length=2000)
class Music(Strict):
    asset_id: str = Field(pattern=REF)
    timeline_start: float = Field(ge=0, le=600)
    in_: float = Field(alias='in', ge=0, le=3600)
    out: float = Field(gt=0, le=3600)
    volume: float = Field(ge=0, le=2)
class Output(Strict):
    name: str = Field(min_length=1, max_length=100, pattern=r'^[^<>:"/\\|?*\x00-\x1f]+$')
    format: Literal['mp4'] = 'mp4'
class EditPlan(Strict):
    schema_version: Literal[1] = 1
    project_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    revision: int = Field(ge=1)
    intent: str = Field(default='',max_length=2000)
    viewport: Viewport
    fps: int = Field(ge=1, le=60)
    clips: list[Clip] = Field(min_length=1, max_length=500)
    captions: list[Caption] = Field(default_factory=list, max_length=5000)
    music: list[Music] = Field(default_factory=list, max_length=20)
    output: Output
    @model_validator(mode='after')
    def valid(self):
        ids=[row.id for row in self.clips+self.captions]
        if len(set(ids))!=len(ids): raise ValueError('장면/자막 ID가 중복됩니다.')
        if any(row.out<=row.in_ for row in self.clips+self.music): raise ValueError('원본 시작·끝 구간을 확인하세요.')
        if any(row.end<=row.start for row in self.captions): raise ValueError('자막 구간을 확인하세요.')
        if self.duration>600: raise ValueError('편집 길이는 10분까지 지원합니다.')
        if self.viewport.width%2 or self.viewport.height%2: raise ValueError('출력 크기는 짝수로 지정하세요.')
        return self
    @property
    def duration(self):
        return max(row.timeline_start+row.out-row.in_ for row in self.clips)

def subtitle_captions(text, suffix):
    if len(text.encode('utf-8'))>2*1024**2: raise ValueError('자막 파일이 큽니다.')
    if suffix=='.json':
        segments=json.loads(text)['segments']
        return [Caption(id=f'sub-{n}',start=row['start'],end=row['end'],text=row['text'].strip()) for n,row in enumerate(segments)]
    def seconds(value):
        parts=value.replace(',','.').split(':')
        if len(parts) not in {2,3}: raise ValueError('자막 시각을 확인하세요.')
        return sum(float(item)*60**n for n,item in enumerate(reversed(parts)))
    result=[]
    for block in re.split(r'\r?\n\s*\r?\n',text.strip()):
        lines=block.splitlines()
        for n,line in enumerate(lines):
            if '-->' in line:
                start,end=line.split('-->',1)
                result.append(Caption(id=f'sub-{len(result)}',start=seconds(start.strip()),end=seconds(end.strip().split()[0]),text='\n'.join(lines[n+1:])))
                break
    if not result: raise ValueError('SRT/VTT 자막 구간이 없습니다.')
    return result
