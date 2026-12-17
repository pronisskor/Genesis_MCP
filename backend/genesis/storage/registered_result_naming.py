"""Registered item names for MiniGene H3 results only."""
from pathlib import Path
from genesis.storage.result_naming import safe_project_name,utf16_length,_truncate,validate_result_path

MODELS={'minimax-h3'}

def supports_registered_name(metadata):
    return (metadata.get('model_id') in MODELS and metadata.get('kind')!='cut'
            and metadata.get('operation') not in {'image','video','interpolate'})

def registered_basename(title,extension,number=0,folders=()):
    if extension not in {'.png','.mp4'} or type(number) is not int or number<0:
        raise ValueError('결과 파일 이름을 확인하세요.')
    title=str(title).strip()
    if title.lower().endswith(extension):title=title[:-len(extension)]
    stem=safe_project_name(title)
    suffix='' if number==0 else f'_{number:02d}'
    budget=255-utf16_length(suffix+extension)
    for folder in folders:
        budget=min(budget,259-utf16_length(str(Path(folder).absolute()))-1-utf16_length(suffix+extension))
    if budget<1:raise ValueError('결과 저장 경로가 너무 깁니다. 더 짧은 저장 폴더를 선택하세요.')
    stem=_truncate(stem,budget).rstrip(' .') or '_'
    stem=_truncate(safe_project_name(stem),budget).rstrip(' .') or '_'
    name=stem+suffix+extension
    for folder in folders:validate_result_path(Path(folder)/name)
    return name
