"""Install only missing music weights from a pinned official revision."""
import hashlib,json,os,threading,urllib.request
from pathlib import Path

class ModelInstaller:
    def __init__(self,root):
        self.root=Path(root);self.lock=threading.RLock();self.cancelled=threading.Event();self.thread=None
        self.value={'active':False,'state':'idle','progress':0.0,'error':None}

    def status(self):
        with self.lock:return dict(self.value)

    def start(self):
        with self.lock:
            if self.value['active']:return self.status()
            self.cancelled.clear();self.value.update(active=True,state='downloading',progress=0.0,error=None)
            self.thread=threading.Thread(target=self._run,daemon=True);self.thread.start();return self.status()

    def cancel(self):self.cancelled.set();return self.status()

    def _run(self):
        try:
            manifest=json.loads((Path(__file__).parent/'resources/models.json').read_text(encoding='utf-8'))
            total=sum(row['bytes'] for row in manifest['files'].values());complete=0
            for name,row in manifest['files'].items():
                if self.cancelled.is_set():raise InterruptedError()
                file=self.root/name
                for part in [file,*file.parents]:
                    if part.is_symlink() or part.is_junction():raise ValueError('모델 폴더의 연결을 확인해 주세요.')
                if file.is_file() and file.stat().st_size==row['bytes']:
                    with file.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
                    if actual==row['sha256']:complete+=row['bytes'];continue
                file.parent.mkdir(parents=True,exist_ok=True);temporary=file.with_suffix(file.suffix+'.part')
                offset=temporary.stat().st_size if temporary.exists() else 0
                # A full invalid download cannot be resumed at EOF (HTTP 416).
                if offset>=row['bytes']:temporary.unlink();offset=0
                request=urllib.request.Request(row['url'],headers={'Range':f'bytes={offset}-'} if offset else {})
                with urllib.request.urlopen(request,timeout=5) as response:
                    if offset and response.status!=206:offset=0
                    with temporary.open('ab' if offset else 'wb') as stream:
                        while chunk:=response.read(4*1024*1024):
                            if self.cancelled.is_set():raise InterruptedError()
                            offset+=len(chunk)
                            if offset>row['bytes']:raise ValueError('모델 다운로드 크기가 다릅니다.')
                            stream.write(chunk)
                            with self.lock:self.value['progress']=(complete+offset)/total
                with temporary.open('rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
                if temporary.stat().st_size!=row['bytes'] or actual!=row['sha256']:
                    temporary.unlink()
                    raise ValueError('모델 파일 검증에 실패했습니다. 다시 준비해 주세요.')
                os.replace(temporary,file);complete+=row['bytes']
            with self.lock:self.value.update(state='ready',progress=1.0)
        except InterruptedError:
            with self.lock:self.value.update(state='cancelled')
        except Exception as error:
            with self.lock:self.value.update(state='failed',error=str(error)[:300])
        finally:
            with self.lock:self.value['active']=False

    def close(self):
        self.cancelled.set()
        if self.thread:self.thread.join(timeout=3)
