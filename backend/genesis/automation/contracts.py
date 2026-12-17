from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from genesis.automation.capabilities import ACTIONS


class AppAction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: Literal[*ACTIONS]
    arguments: str = Field(max_length=50000)


class PhotoReference(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reference: str = Field(pattern=r'^input:\d+$')
    role: Literal['reference', 'start', 'end'] = 'reference'
