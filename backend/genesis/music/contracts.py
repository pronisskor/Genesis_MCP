from typing import Literal
from pydantic import BaseModel,ConfigDict,Field,model_validator

class MusicRequest(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    project_id:str=Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    caption:str=Field(min_length=1,max_length=2000)
    lyrics:str=Field(default='',max_length=8000)
    instrumental:bool=False
    duration_seconds:float=Field(default=120,ge=10,le=120)
    language:Literal['ko','en','ja','zh','unknown']='ko'
    bpm:int=Field(default=120,ge=10,le=300,strict=True)
    seed:int|None=Field(default=None,ge=0,lt=2**64,strict=True)
    timesignature:Literal['2','3','4','6']='4'
    keyscale:str=Field(default='E minor',pattern=r'^(C|C#|Db|D|D#|Eb|E|F|F#|Gb|G|G#|Ab|A|A#|Bb|B) (major|minor)$')

    @model_validator(mode='after')
    def valid_caption(self):
        self.caption=self.caption.strip();self.lyrics=self.lyrics.strip()
        if not self.caption:raise ValueError('어떤 느낌의 노래인지 적어 주세요.')
        return self
