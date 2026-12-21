"""Project recorded generation values without reading media or the current draft."""
from pathlib import PureWindowsPath


def _object(value):
    return value if isinstance(value, dict) else {}


def _dimensions(width, height):
    if all(type(value) is int and value > 0 for value in (width, height)):
        return [width, height]
    return None


def _recorded_dimensions(value):
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return _dimensions(*value)
    return None


def _name(value):
    return PureWindowsPath(value).name if isinstance(value, str) and value else None


def _present(values):
    return {key: value for key, value in values.items() if value is not None}


def video_generation_settings(metadata, request, input_metadata):
    plan = _object(metadata.get('resolution'))
    options = _object(request.get('resolution'))
    settings = {**request, **metadata}
    continuation = _object(metadata.get('continuation')) if metadata.get('operation') == 'continue' else {}
    joined = _object(continuation.get('joined_media'))
    timing = _object(metadata.get('generation_timing'))
    limits = _object(metadata.get('h3_reference_size_limits'))
    size_options = _object(_object(request.get('h3_reference_size_overrides')).get(options.get('preset')))
    steps = metadata.get('steps')
    if not isinstance(steps, list) or len(steps) != 2 or settings.get('model_id') != 'minimax-h3':
        steps = [None, None]
    seed = settings.get('seed')

    def input_name(path):
        if isinstance(path, str):
            return _name(_object(input_metadata.get(path)).get('name')) or _name(path)
        return None

    paths = request.get('reference_image_paths')
    paths = paths if isinstance(paths, list) else []
    details = metadata.get('h3_reference_sizes')
    details = details if isinstance(details, list) else []
    references = []
    for index in range(min(100, max(len(details), len(paths)))):
        detail = _object(details[index]) if index < len(details) else {}
        reference = _present({
            'name': _name(detail.get('name')) or (input_name(paths[index]) if index < len(paths) else None),
            'role': detail.get('role'),
            'original': _recorded_dimensions(detail.get('original')),
            'prepared': _recorded_dimensions(detail.get('prepared')),
        })
        if reference:
            references.append({'index': index + 1, **reference})

    audio_ids = request.get('h3_audio_reference_ids')
    return _present({
        'model': settings.get('model_id'),
        'preset': metadata.get('preset') or options.get('preset'),
        'ratio': plan.get('selected_ratio') or options.get('ratio'),
        'ratio_basis': plan.get('ratio_basis') or options.get('ratio_basis'),
        'source_size_explicit': options.get('source_size_explicit'),
        'stage1_size': _dimensions(metadata.get('stage1_width'), metadata.get('stage1_height'))
        or _dimensions(plan.get('stage1_width'), plan.get('stage1_height')),
        'final_size': _dimensions(joined.get('width'), joined.get('height'))
        or _dimensions(metadata.get('width'), metadata.get('height'))
        or _dimensions(plan.get('final_width'), plan.get('final_height')),
        'target_mp': plan.get('target_mp', options.get('target_mp')),
        'actual_stage1_mp': plan.get('actual_stage1_mp'),
        'requested_seconds': metadata.get('requested_duration_seconds',
                                         continuation.get('requested_additional_seconds', request.get('duration_seconds'))),
        'output_seconds': continuation.get('total_seconds', metadata.get('duration_seconds')),
        'added_seconds': continuation.get('added_seconds'),
        'fps': settings.get('fps'),
        'frame_count': joined.get('frame_count', metadata.get('frame_count')),
        'segment_frames': continuation.get('segment_frame_count'),
        'generation_seconds': timing.get('request_to_saved_seconds'),
        'upscale': metadata.get('upscale_factor', metadata.get('video_latent_upscale', settings.get('upscale_factor'))),
        'sampler': settings.get('sampler'),
        'scheduler': metadata.get('scheduler'),
        'first_pass_steps': metadata.get('h3_first_pass_steps', steps[0] if steps[0] is not None else request.get('h3_first_pass_steps')),
        'refine_steps': metadata.get('h3_refine_steps', steps[1] if steps[1] is not None else request.get('h3_refine_steps')),
        'seed': str(seed) if type(seed) is int else None,
        'randomize_seed': request.get('h3_randomize_seed'),
        'reference_count': metadata.get('reference_count', len(paths) if 'reference_image_paths' in request else None),
        'audio_reference_count': metadata.get('audio_reference_count', len(audio_ids) if isinstance(audio_ids, list) else None),
        'audio_sample_rate': metadata.get('audio_sample_rate'),
        'source_audio_referenced': continuation.get('source_audio_referenced'),
        'start_image': input_name(request.get('start_image_path')),
        'end_image': input_name(request.get('end_image_path')),
        'image_condition_strength': metadata.get('image_condition_strength')
        if not request.get('start_image_path') and not request.get('end_image_path') else settings.get('image_condition_strength'),
        'image_interpolation': settings.get('image_interpolation')
        if request.get('start_image_path') or request.get('end_image_path') else None,
        'reference_auto_offset': size_options.get('auto_offset') if limits else None,
        'character_short_edge': limits.get('character'),
        'background_short_edge': limits.get('background'),
        'prop_short_edge': limits.get('prop'),
        'references': references or None,
    })
