"""ACE-Step 1.5's supplied graph, with only song inputs parameterized."""
import math

MODELS = {
    'diffusion_models/acestep_v1.5_turbo.safetensors': 4787825604,
    'text_encoders/qwen_0.6b_ace15.safetensors': 1191588248,
    'text_encoders/qwen_1.7b_ace15.safetensors': 3708523360,
    'vae/ace_1.5_vae.safetensors': 337431732,
}


def build(request):
    seconds=float(request.get('duration_seconds',120))
    seed=request.get('seed',31)
    if not math.isfinite(seconds) or not 10<=seconds<=120:raise ValueError('노래 길이는 10~120초로 입력하세요.')
    if type(seed) is not int or not 0<=seed<2**64:raise ValueError('시드 값을 확인하세요.')
    caption=request.get('caption','').strip()
    if not caption:raise ValueError('어떤 느낌의 노래인지 적어 주세요.')
    lyrics=request.get('lyrics','').strip()
    if request.get('instrumental') or not lyrics:lyrics='[Instrumental]'
    def node(kind,**inputs):return {'class_type':kind,'inputs':inputs}
    return {
      '104':node('UNETLoader',unet_name='acestep_v1.5_turbo.safetensors',weight_dtype='default'),
      '105':node('DualCLIPLoader',clip_name1='qwen_0.6b_ace15.safetensors',clip_name2='qwen_1.7b_ace15.safetensors',type='ace',device='default'),
      '106':node('VAELoader',vae_name='ace_1.5_vae.safetensors'),
      '94':node('TextEncodeAceStepAudio1.5',clip=['105',0],tags=caption,lyrics=lyrics,seed=seed,bpm=request.get('bpm',190),
          duration=seconds,timesignature=request.get('timesignature','4'),language=request.get('language','ko'),keyscale=request.get('keyscale','E minor'),
          generate_audio_codes=True,cfg_scale=2.0,temperature=.85,top_p=.9,top_k=0,min_p=0.0),
      '47':node('ConditioningZeroOut',conditioning=['94',0]),
      '78':node('ModelSamplingAuraFlow',model=['104',0],shift=3.0),
      '98':node('EmptyAceStep1.5LatentAudio',seconds=seconds,batch_size=1),
      '3':node('KSampler',model=['78',0],seed=seed,steps=8,cfg=1.0,sampler_name='euler',scheduler='simple',
          positive=['94',0],negative=['47',0],latent_image=['98',0],denoise=1.0),
      '18':node('VAEDecodeAudio',samples=['3',0],vae=['106',0]),
      '107':node('SaveAudioMP3',audio=['18',0],filename_prefix='music/song',quality='V0'),
      # Save a lossless branch too; WAV export must not be decoded from the MP3.
      '109':node('SaveAudio',audio=['18',0],filename_prefix='music/master'),
    }
