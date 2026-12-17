"""Refine only observed immediate repetitions, never invent a missing repetition."""
import unicodedata


def normalize(text):
    return ''.join(c.casefold() for c in unicodedata.normalize('NFKC', text) if c.isalnum())


def refine_repetitions(model, audio, words, offset, *, precision=.02, boundary_verifier=None):
    refined = 0
    for index in range(len(words) - 2):
        first, second = words[index:index + 2]
        if normalize(first['text']) != normalize(second['text']) or not normalize(first['text']):
            continue
        if second['start'] - first['end'] > .3 or first['speaker'] != second['speaker'] or first.get('speaker_uncertain') or second.get('speaker_uncertain'):
            continue
        if min(first['probability'], second['probability']) < .5:
            continue
        begin = max(0, index - 3); end = min(len(words), index + 5)
        selected = words[begin:end]
        left = max(0., selected[0]['start'] - offset - .2)
        right = min(len(audio) / 16000, selected[-1]['end'] - offset + .2)
        if right <= left or right - left > 12:
            if boundary_verifier is not None and first['language'] == 'en':
                first['repetition_verification'] = {'accepted': False,
                    'reason': 'independent acoustic context unavailable'}
                first['uncertain'] = True
            continue
        piece = audio[round(left * 16000):round(right * 16000)]
        # English repeat deletion requires an independent acoustic observation.
        # Keep ASR times and this separate cut evidence distinguishable: token
        # confidence is not the probability that a word boundary is correct.
        if boundary_verifier is not None and first['language'] == 'en':
            verification = boundary_verifier(audio, selected, index - begin, offset)
            first['repetition_verification'] = verification
            if not verification['accepted']:
                first['uncertain'] = True
        result = model.align(piece, ''.join(w['text'] for w in selected), language=first['language'],
                             verbose=None, suppress_silence=False, original_split=False)
        if result is None:
            first['uncertain'] = second['uncertain'] = True
            continue
        model.refine(piece, result, precision=precision, verbose=None, rel_dur_change=None, abs_dur_change=.5)
        aligned = [w for segment in result.to_dict()['segments'] for w in segment['words']]
        if len(aligned) != len(selected) or any(normalize(a['word']) != normalize(w['text']) for a, w in zip(aligned, selected)):
            continue
        for local in (index - begin, index - begin + 1):
            original = selected[local]; new = aligned[local]
            start, stop = new['start'] + left + offset, new['end'] + left + offset
            confidence = float(new.get('probability', 0))
            if confidence < .75 or stop - start < .06 or abs(start - original['start']) > .5 or abs(stop - original['end']) > .5:
                original['uncertain'] = True
                original['refinement_status'] = 'alignment confidence insufficient; retained'
                continue
            previous = words.index(original) - 1
            following = previous + 2
            if previous >= 0 and start < words[previous]['end'] - .12:
                original['uncertain'] = True
                continue
            if following < len(words) and stop > words[following]['start'] + .12:
                original['uncertain'] = True
                continue
            # Better word timing does not resolve mixed tracks, uncertain ASR
            # content or any other existing protection on the original word.
            retained_uncertainty = bool(original.get('uncertain') or original.get('speaker_uncertain'))
            original.update(raw_start=original['start'], raw_end=original['end'], start=start, end=stop,
                alignment='stable-ts2.19.1 acoustic masking refinement', alignment_probability=confidence,
                refinement_status='observed repetition aligned; not an independent transcript', uncertain=retained_uncertainty)
            refined += 1
    return refined
