import pytest
from genesis.tts.service import SpeechRequest


def test_all_requested_decades_are_accepted_and_legacy_ages_still_work():
    for age in ('20s', '30s', '40s', '50s', '60s', '70s'):
        assert SpeechRequest(project_id='project', mode='voice', age=age).age == age
    assert SpeechRequest(project_id='project', mode='voice', age='middle').age == '40s'
    with pytest.raises(ValueError):
        SpeechRequest(project_id='project', mode='voice', age='10s')


def test_default_settings_reach_voice_design_prompt():
    from genesis.tts.controls import control_prompt
    request = SpeechRequest(project_id='project', text='안녕하세요', gender='female',
                            age='60s', voice_type='husky', style_preset='narration')
    control = control_prompt(request.model_dump(), has_reference=False)
    assert 'female' in control and '60s' in control and 'husky' in control and 'narrat' in control
    assert 'male voice' not in control.replace('female voice', '')


def test_favorite_reference_retains_identity_and_only_changes_delivery():
    from genesis.tts.controls import control_prompt
    request = SpeechRequest(project_id='project', text='안녕하세요', gender='male', age='70s',
                            style_preset='whisper', style='천천히')
    control = control_prompt(request.model_dump(), has_reference=True)
    assert 'whisper' in control and '천천히' in control
    assert 'male' not in control and '70s' not in control


def test_gender_descriptions_are_distinct():
    from genesis.tts.controls import control_prompt
    for gender, pitch in [('female', 'feminine'), ('male', 'masculine')]:
        control = control_prompt({'gender':gender, 'age':'30s', 'voice_type':'natural', 'style_preset':'default'}, has_reference=False)
        assert gender + ' voice' in control and pitch in control
