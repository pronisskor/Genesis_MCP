import json,shutil
from copy import deepcopy
from pathlib import Path
from uuid import uuid4
from genesis.storage.projects import atomic_json,now,safe_id

class MusicStore:
    def __init__(self,root,projects):self.root=Path(root)/'music';self.projects=projects

    def job_path(self,identity):return self.root/'jobs'/(safe_id(identity)+'.json')

    def save_job(self,value):atomic_json(self.job_path(value['id']),value)

    def load_job(self,identity):
        path=self.job_path(identity)
        if not path.is_file():raise KeyError(identity)
        return json.loads(path.read_text(encoding='utf-8'))

    def results(self,project_id):
        self.projects.get(project_id)
        path=self.root/'results'/safe_id(project_id)/'index.json'
        return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else []

    def publish(self,job,result):
        folder=self.root/'results'/safe_id(job['project_id'])/job['id'];folder.mkdir(parents=True,exist_ok=False)
        try:
            for kind in ['wav','mp3']:shutil.copyfile(result[kind],folder/('song.'+kind))
            row={'id':job['id'],'project_id':job['project_id'],'name':job['request']['caption'][:60],
                 'created_at':now(),'duration_seconds':job['request']['duration_seconds'],'request':deepcopy(job['request']),
                 'elapsed_seconds':result['elapsed_seconds'],'runtime':result['runtime']}
            atomic_json(folder/'metadata.json',row)
            rows=self.results(job['project_id']);rows.insert(0,row)
            atomic_json(folder.parent/'index.json',rows)
            return row
        except BaseException:
            if folder.resolve().is_relative_to((self.root/'results').resolve()):shutil.rmtree(folder)
            raise

    def audio(self,project_id,identity,kind):
        if kind not in {'wav','mp3'}:raise ValueError('음악 파일 형식을 확인하세요.')
        rows=self.results(project_id)
        if not any(row['id']==identity for row in rows):raise FileNotFoundError(identity)
        folder=self.root/'results'/safe_id(project_id)/safe_id(identity)
        file=folder/('song.'+kind)
        if file.is_symlink() or folder.is_symlink() or folder.is_junction() or not file.resolve().is_relative_to((self.root/'results').resolve()):raise ValueError('음악 결과 위치를 확인하세요.')
        if not file.is_file():raise FileNotFoundError(identity)
        return file
