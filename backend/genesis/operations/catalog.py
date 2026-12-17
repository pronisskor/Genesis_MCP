"""Typed desktop/UI contracts shared with the registered frontend handlers."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class MediaControl(Strict):
    kind: Literal['result','upscale','cut_source'] = 'result'
    result_id: str | None = Field(default=None,min_length=1)
    asset_id: str | None = Field(default=None,min_length=1)
    action: Literal['play','pause','seek','volume','fullscreen']
    time: float | None = None
    volume: float | None = None

    @model_validator(mode='after')
    def owned_identity(self):
        if self.kind=='result':
            if not (self.result_id or self.asset_id):raise ValueError('재생할 결과 ID가 필요합니다.')
            if self.result_id and self.asset_id and self.result_id!=self.asset_id:raise ValueError('결과 ID는 하나만 선택하세요.')
        elif not self.asset_id or self.result_id is not None:
            raise ValueError('가져온 미디어는 종류에 맞는 asset_id를 지정하세요.')
        return self


def model(name, **fields):
    return create_model(name, __base__=Strict, **fields)


TEXT = (str, ...)
PROJECT = {'project_id': TEXT}
DESKTOP = {
    'ui.home': model('Home'),
    'projects.open': model('OpenProject', **PROJECT),
    'ui.tab': model('Tab', tab=(Literal['image', 'video', 'upscale', 'cut'], ...)),
    'ui.panel': model('Panel', panel=(Literal['queue','composer','settings','references','advanced','preview'], ...), open=(bool, ...), settings_tab=(Literal['general','agent','about'] | None, None)),
    'ui.layout': model('Layout', composer_share=(float | None, None), agent_boundary=(float | None, None)),
    'ui.select_asset': model('SelectAsset', kind=(Literal['result','reference','upscale','cut_source','cut_analysis','cut_edit'], ...), asset_id=TEXT, version=(int | None, None)),
    'ui.preview_asset': model('PreviewAsset', kind=(Literal['result','reference','input','material','upscale','cut_source'], ...), asset_id=(str | None, None), index=(int | None, None)),
    'ui.media_control': MediaControl,
    'ui.reference_selection': model('ReferenceSelection', mode=(Literal['all','none','ids'], ...), ids=(list[str] | None, None), folder_id=(str | None, None)),
    'files.import_images': model('ImportImages', **PROJECT, paths=(list[str] | None, None)),
    'files.import_materials': model('ImportMaterials', **PROJECT, paths=(list[str] | None, None)),
    'files.import_upscale': model('ImportUpscale', **PROJECT, path=(str | None, None)),
    'files.import_cut_source': model('ImportCutSource', **PROJECT, path=(str | None, None)),
    'files.import_cut_script': model('ImportCutScript', **PROJECT, path=(str | None, None)),
    'files.import_image_folder': model('ImportImageFolder', **PROJECT, path=(str | None, None), recursive=(bool, False)),
    'preferences.get': model('GetPreferences'),
    'preferences.set': model('SetPreferences', patch=(dict, ...)),
    'output.choose_folder': model('ChooseFolder'),
    'results.save_as': model('SaveAs', **PROJECT, result_id=TEXT),
    'results.reveal': model('Reveal', **PROJECT, result_id=TEXT),
    'app.about': model('About'),
    'app.open_folder': model('OpenFolder', target=(Literal['logs','output'], ...)),
    'app.notification_test': model('NotificationTest'),
    'clipboard.copy_prompt': model('CopyPrompt', text=TEXT),
}


def desktop_specs():
    for identity, contract in DESKTOP.items():
        read = identity in {'preferences.get', 'app.about'}
        effect = ('read' if read else 'settings' if identity in {'preferences.set','agent.setup','app.notification_test'}
                  else 'import' if identity.startswith('files.import_') else 'storage' if identity in {'output.choose_folder','results.save_as','results.reveal'} else 'ui')
        yield {'operation_id': identity, 'description': identity.replace('.', ' '),
               'executor': 'ui' if identity.startswith('ui.') or identity == 'projects.open' else 'desktop',
               'input_schema': contract.model_json_schema(), 'effects': [effect],
               'connected': True, 'ipc': {'handler': identity, 'contract': 'INTERFACES v1'}}
