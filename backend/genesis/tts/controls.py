"""VoxCPM2 voice design versus reference-preserving delivery instructions."""
import re
AGES = {'young':'20s', 'middle':'40s', 'older':'70s'}
VOICE_TYPES = {'natural':'natural, clear vocal texture', 'soft':'soft, smooth vocal texture',
               'clear':'crisp, articulate vocal texture', 'husky':'slightly husky vocal texture'}
STYLES = {'default':'', 'bright':'bright and cheerful delivery',
          'calm':'calm and relaxed delivery', 'whisper':'speaking in a soft whisper',
          'narration':'clear, measured storytelling narration'}


def generation_kwargs(request):
    """Match the mode handling and prompt format of OpenBMB/VoxCPM 2.0.3 app.py."""
    text = (request.get('text') or '').strip()
    if not text:
        raise ValueError('읽을 대사를 입력하세요.')
    reference = request.get('reference') or None
    mode = request.get('clone_mode', 'reference')
    if mode not in {'reference', 'continuation'}:
        raise ValueError('복제 방식을 다시 선택하세요.')
    transcript = (request.get('reference_text') or '').strip()
    if mode == 'continuation' and (not reference or not transcript):
        raise ValueError('참고 대사가 저장된 목소리를 선택하세요.')
    control = '' if mode == 'continuation' else control_prompt(request, has_reference=bool(reference))
    control = re.sub(r'[()（）]', '', control).strip()
    result = dict(text=f'({control}){text}' if control else text,
                  reference_wav_path=reference, cfg_value=2.0, inference_timesteps=10,
                  normalize=False, denoise=False)
    if mode == 'continuation':
        result.update(prompt_wav_path=reference, prompt_text=transcript)
    return result


def control_prompt(request, *, has_reference):
    delivery = STYLES[request.get('style_preset', 'default')]
    custom = request.get('style', '').strip()
    if has_reference:
        return ', '.join(filter(None, (delivery, custom)))
    gender = request.get('gender', 'female')
    identity = {'female':'female voice with a distinctly feminine timbre and a natural medium-high pitch',
                'male':'male voice with a distinctly masculine timbre and a natural medium-low pitch'}[gender]
    age = AGES.get(request.get('age'), request.get('age', '40s'))
    texture = VOICE_TYPES[request.get('voice_type', 'natural')]
    return ', '.join(filter(None, (f'A Korean-speaking {identity}', f'in their {age}', texture, delivery, custom)))
