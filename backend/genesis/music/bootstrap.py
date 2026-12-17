"""Start an isolated music Comfy process without changing its read-only SDK."""
import importlib.abc,importlib.machinery,importlib.metadata,json,os,runpy,sys
from pathlib import Path

def main():
    sdk,runtime,receipt,nonce=map(str,sys.argv[1:5]);args=sys.argv[5:]
    from genesis_newpy_runtime import engine_packages
    packages=engine_packages(runtime,'h3')
    if packages is None:raise RuntimeError('공통 음악 실행 라이브러리를 찾지 못했습니다.')
    sys.path[:0]=[sdk,str(packages)]
    sys.argv=[str(Path(sdk)/'main.py'),*args]
    record={'pid':os.getpid(),'python':str(Path(sys.executable).resolve()),'python_version':'.'.join(map(str,sys.version_info[:3])),
            'torch':importlib.metadata.version('torch'),'engine_packages':str(packages),'sdk':sdk}
    # Let main initialize native memory hooks before anything imports Torch.
    class ServerHook(importlib.abc.MetaPathFinder):
        def find_spec(self,fullname,path=None,target=None):
            if fullname!='server':return None
            spec=importlib.machinery.PathFinder.find_spec(fullname,path);original_loader=spec.loader
            class Loader(importlib.abc.Loader):
                def create_module(self,spec):return original_loader.create_module(spec)
                def exec_module(self,module):
                    original_loader.exec_module(module)
                    from aiohttp import web
                    original=module.PromptServer.__init__
                    def initialize(self,*a,**kw):
                        original(self,*a,**kw)
                        async def owner(request):return web.json_response({'pid':os.getpid(),'nonce':nonce})
                        self.routes.get('/minigene/music-owner')(owner)
                    module.PromptServer.__init__=initialize
                    record['torch']=sys.modules['torch'].__version__
                    record['torch_module']=sys.modules['torch'].__file__
                    Path(receipt).write_text(json.dumps(record,indent=2),encoding='utf-8')
            spec.loader=Loader();return spec
    sys.meta_path.insert(0,ServerHook())
    runpy.run_path(str(Path(sdk)/'main.py'),run_name='__main__')

if __name__=='__main__':main()
