"""Pinned H3 performance choices; importing never starts CUDA or downloads assets."""
import json
from pathlib import Path
import stat

LORA4_NAME='minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors'
LORA4_BYTES=1956193000
LORA4_SHA256='5b9ab5ade15d0775676d01a907268a69a1468dc6033b3b0d3ded5502f3ebb84c'
LORA4_URL='https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/e5eb578a89295337b8ff433a035929ce0279e0b6/loras/'+LORA4_NAME
VAE8_NAME='minimax_h3_video_vae_int8_convrot.safetensors'
VAE8_BYTES=2811065184
VAE8_SHA256='52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e'
VAE8_URL='https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/7a2065e37f5ff9d3c4e605f164d4cac388eff8e8/vae/'+VAE8_NAME
_BASE={'flags':[],'shared_lora':False,'sage_mode':None,'memory_mode':None,
       'chunk_rows':None,'qkv_mode':None,'steps':8,'vae_tiled':None,
       'ffn_chunks':None,'head_chunks':None,'vae_int8':False,'sol_stage1':False,'refine':True}
PROFILES={
 'stock':{},
 'nvme':{'flags':['--fast-disk']},
 'shared_lora':{'shared_lora':True},
 'nvme_shared':{'flags':['--fast-disk'],'shared_lora':True},
 'nvme_shared_standard':{'flags':['--fast-disk'],'shared_lora':True,
     'memory_mode':'Standard','chunk_rows':4096,'qkv_mode':'Auto'},
 'nvme_shared_sage':{'flags':['--fast-disk'],'shared_lora':True,
     'sage_mode':'sageattn_qk_int8_pv_fp16_cuda','qkv_mode':'Auto',
     'memory_mode':'Standard','chunk_rows':4096},
 'nvme_shared_turbo4':{'flags':['--fast-disk'],'shared_lora':True,'steps':4},
 'nvme_shared_sage_turbo4':{'flags':['--fast-disk'],'shared_lora':True,'steps':4,
     'sage_mode':'sageattn_qk_int8_pv_fp16_cuda','qkv_mode':'Auto',
     'memory_mode':'Standard','chunk_rows':4096},
 'nvme_shared_turbo4_tile384':{'flags':['--fast-disk'],'shared_lora':True,'steps':4,'vae_tiled':384},
 'nvme_shared_sage_turbo4_tile384':{'flags':['--fast-disk'],'shared_lora':True,'steps':4,'vae_tiled':384,
     'sage_mode':'sageattn_qk_int8_pv_fp16_cuda','qkv_mode':'Auto',
     'memory_mode':'Standard','chunk_rows':4096},
}

# Adaptive first wave: stage-one pressure first, then separately identified
# 4-step/3+1 experiments with the pinned producer-recommended acceleration LoRA.
PROFILES.update({
 'nvme_shared_ffn2':{'flags':['--fast-disk'],'shared_lora':True,'ffn_chunks':2},
 'nvme_shared_ffn2_head4':{'flags':['--fast-disk'],'shared_lora':True,
     'ffn_chunks':2,'head_chunks':4},
 'nvme_shared_sage_ffn2_head4':{'flags':['--fast-disk'],'shared_lora':True,
     'ffn_chunks':2,'head_chunks':4,'sage_mode':'sageattn_qk_int8_pv_fp16_cuda',
     'qkv_mode':'Auto','memory_mode':'Standard','chunk_rows':4096},
 'nvme_shared_turbo4_ffn2_head4_tile384':{'flags':['--fast-disk'],'shared_lora':True,
     'steps':4,'ffn_chunks':2,'head_chunks':4,'vae_tiled':384},
 'nvme_shared_sage_turbo4_ffn2_head4_tile384':{'flags':['--fast-disk'],'shared_lora':True,
     'steps':4,'ffn_chunks':2,'head_chunks':4,'vae_tiled':384,
     'sage_mode':'sageattn_qk_int8_pv_fp16_cuda','qkv_mode':'Auto',
     'memory_mode':'Standard','chunk_rows':4096},
 'nvme_shared_sage_turbo4_ffn2_head4_tile512':{'flags':['--fast-disk'],'shared_lora':True,
     'steps':4,'ffn_chunks':2,'head_chunks':4,'vae_tiled':512,
     'sage_mode':'sageattn_qk_int8_pv_fp16_cuda','qkv_mode':'Auto',
     'memory_mode':'Standard','chunk_rows':4096},
 'nvme_shared_sage_turbo4_ffn4_head8_tile384':{'flags':['--fast-disk'],'shared_lora':True,
     'steps':4,'ffn_chunks':4,'head_chunks':8,'vae_tiled':384,
     'sage_mode':'sageattn_qk_int8_pv_fp16_cuda','qkv_mode':'Auto',
     'memory_mode':'Standard','chunk_rows':4096},
})

# Explicit numerical-change trials. This opts into Comfy's FP16 accumulation
# kernels and is never labelled numerically equivalent to the stock profile.
for _name in (
    'nvme_shared_sage_turbo4_ffn2_head4_tile384',
    'nvme_shared_sage_turbo4_ffn2_head4_tile512',
    'nvme_shared_turbo4_ffn2_head4_tile384',
):
    PROFILES[_name+'_fast']={**PROFILES[_name],
        'flags':['--fast-disk','--fast','fp16_accumulation']}
for _name,_remove in (
    ('nvme_shared_sage_turbo4_ffn2_tile384_fast',('head_chunks',)),
    ('nvme_shared_sage_turbo4_tile384_fast',('head_chunks','ffn_chunks')),
):
    PROFILES[_name]={key:value for key,value in
        PROFILES['nvme_shared_sage_turbo4_ffn2_head4_tile384_fast'].items() if key not in _remove}

_INT8={'flags':['--fast-disk','--disable-pinned-memory','--fast','fp16_accumulation'],
       'shared_lora':True,'steps':4,'vae_int8':True,
       'memory_mode':'Standard','chunk_rows':4096,'qkv_mode':'Auto'}
PROFILES.update({
 'nvme_shared_turbo4_int8vae_nopin':dict(_INT8),
 'nvme_shared_turbo4_int8vae_nopin_sol':{**_INT8,'sol_stage1':True},
 'nvme_shared_native8_int8vae_nopin_sol':{**_INT8,'steps':8,'sol_stage1':True},
 'nvme_shared_turbo4_int8vae_nopin_sol_reserve':{**_INT8,'sol_stage1':True,
     'flags':[*_INT8['flags'],'--reserve-vram','1.5']},
 'nvme_shared_full4_int8vae_nopin':{**_INT8,'refine':False},
 'nvme_shared_full4_int8vae_nopin_sol':{**_INT8,'refine':False,'sol_stage1':True},
 'nvme_shared_full4_int8vae_nopin_sol_reserve':{**_INT8,'refine':False,'sol_stage1':True,
     'flags':[*_INT8['flags'],'--reserve-vram','1.5']},
})

def _plain(path):
    path=Path(path)
    if not path.is_absolute():raise ValueError('H3 acceleration asset must be explicitly configured')
    for part in (path,*path.parents):
        metadata=part.lstat()
        if stat.S_ISLNK(metadata.st_mode) or getattr(metadata,'st_file_attributes',0)&0x400:
            raise ValueError('Linked H3 performance asset is not supported')
    if path.resolve()!=path:raise ValueError('Canonical performance asset path required')
    return path

def _verified_asset(value,name,size,digest,url):
    if not isinstance(value,str):raise ValueError('Selected H3 profile requires its pinned asset: '+name)
    path=_plain(value)
    if path.name!=name or not path.is_file():
        raise ValueError('Selected H3 acceleration asset filename differs')
    metadata=path.stat()
    if metadata.st_size!=size:raise ValueError('Selected H3 acceleration asset size differs')
    manifest=json.loads(Path(str(path)+'.verified.json').read_text(encoding='utf8'))
    if (manifest.get('path')!=str(path) or manifest.get('bytes')!=size
            or manifest.get('mtime_ns')!=metadata.st_mtime_ns or manifest.get('sha256')!=digest):
        raise ValueError('H3 acceleration asset must first pass its pinned download SHA256 verification')
    return {'name':name,'path':str(path),'bytes':size,
            'sha256':digest,'verification':'verified_download_with_current_size_and_mtime','source':url}

def _lora_asset(value):
    return _verified_asset(value,LORA4_NAME,LORA4_BYTES,LORA4_SHA256,LORA4_URL)

def _vae_asset(value):
    return _verified_asset(value,VAE8_NAME,VAE8_BYTES,VAE8_SHA256,VAE8_URL)

def load_profile(root, first_pass_steps=None):
    settings=json.loads((Path(root)/'settings.json').read_text(encoding='utf8'))
    config=settings.get('performance',{})
    if config is None:config={}
    if not isinstance(config,dict) or set(config)-{'profile','lora_path','vae_path'}:
        raise ValueError('Unknown H3 performance setting')
    name=config.get('profile','stock')
    if not isinstance(name,str) or name not in PROFILES:
        raise ValueError('Unknown H3 performance profile')
    profile={**_BASE,**PROFILES[name],'id':name}
    if first_pass_steps is not None:
        if type(first_pass_steps) is not int or not 3 <= first_pass_steps <= 7:
            raise ValueError('H3 확대 전 계산 횟수는 3~7회로 선택하세요.')
        profile.update(steps=first_pass_steps+1, refine=True)
    profile['flags']=list(profile['flags'])
    profile['lora']=_lora_asset(config.get('lora_path')) if profile['steps']==4 else None
    profile['vae']=_vae_asset(config.get('vae_path')) if profile['vae_int8'] else None
    return profile

def extra_model_paths(root,profile):
    paths={}
    if profile.get('lora'):
        asset=_lora_asset(profile['lora']['path'])
        paths['genesis_h3_performance']={'base_path':str(Path(asset['path']).parent),'loras':'.'}
    if profile.get('vae'):
        asset=_vae_asset(profile['vae']['path'])
        paths['genesis_h3_performance_vae']={'base_path':str(Path(asset['path']).parent),'vae':'.'}
    return paths

def public_profile(profile):
    result={key:value for key,value in profile.items() if key not in ('lora','vae')}
    for name in ('lora','vae'):
        result[name]={key:value for key,value in profile[name].items() if key!='path'} if profile.get(name) else None
    return result

# Compatibility with the successful low-memory upscale trial.
PROFILES["upscale_trial_lowmem"] = {**PROFILES["nvme_shared_turbo4_int8vae_nopin"], "chunk_rows": 2048, "memory_mode": "Lower VRAM (slower)"}
