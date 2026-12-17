"""Evidence-based conservative cuts; every deletion has original-time reasons."""
import math
from genesis.cut_edit.script import normalize


def valid(word, duration):
    return all(isinstance(word.get(k), (int, float)) and math.isfinite(word[k]) for k in ('start', 'end')) and 0 <= word['start'] < word['end'] <= duration + .001


def propose(words, speech, duration, preset, script=None, *, protected=(), include_edges=True):
    cuts = []
    pad = .12 if preset == 'shorts' else .2
    minimum = .65 if preset == 'shorts' else 1.0
    pauses = .24 if preset == 'shorts' else .42
    # VAD islands with no recognized text are still speech and remain protected.
    islands = []
    for row in sorted(speech, key=lambda r: r['start']):
        if not valid(row, duration):
            continue
        if islands and row['start'] <= islands[-1]['end']:
            islands[-1]['end'] = max(islands[-1]['end'], row['end'])
        else:
            islands.append({'start': row['start'], 'end': row['end']})
    cursor = 0
    for island in islands + ([{'start': duration, 'end': duration}] if include_edges else []):
        gap = island['start'] - cursor
        edge = cursor == 0 or island['start'] == duration
        if gap >= minimum and (include_edges or not edge):
            a = cursor + (pad if cursor else 0)
            b = island['start'] - (pad if island['start'] < duration else 0)
            if not edge:
                a += pauses / 2; b -= pauses / 2
            if b > a and not any(w.get('end', 0) > a and w.get('start', duration) < b for w in words if valid(w, duration)):
                cuts.append({'start': a, 'end': b, 'reason': 'silence', 'evidence': 'VAD gap; no aligned word intersects; pause margins retained', 'enabled': True, 'uncertain': False})
        cursor = max(cursor, island['end'])
    utterances = []; current = []
    for word in words:
        if not valid(word, duration):
            if current:
                utterances.append(current); current = []
            continue
        if current and (word['start'] - current[-1]['end'] >= .3 or word.get('speaker') != current[-1].get('speaker')):
            utterances.append(current); current = []
        current.append(word)
    if current:
        utterances.append(current)
    # Repeated text can be valid grammar, a proper name or a quotation.
    # Word timing and recognition probability do not resolve that ambiguity.
    function_words = {
        'en': {'i', 'the', 'a', 'an', 'and', 'our', 'of', 'it', 'we', 'you', 'this', 'one'},
        'ko': {'그', '저', '이', '제', '제가', '저는'},
        'ja': {'その', 'あの', 'えっと'}, 'zh': {'这个', '那个', '我', '我们'}}
    for index, (first, second, following) in enumerate(zip(words, words[1:], words[2:])):
        first_text = first['text'].strip()
        second_text = second['text'].strip()
        context = words[max(0, index - 1):index + 2]
        if any(any(mark in w['text'] for mark in ('"', '“', '”', '‘', '’', '«', '»')) for w in context):
            continue
        if index and words[index - 1]['text'].rstrip().endswith(':'):
            continue
        if first_text[:1].islower() and second_text[:1].isupper():
            continue
        token = normalize(first['text'])
        if token not in function_words.get(first.get('language'), set()) or normalize(second['text']) != token:
            continue
        if not all(valid(w, duration) for w in (first, second, following)):
            continue
        if any(w.get('uncertain') or w.get('overlap') or w.get('interpolated') or w.get('probability', 0) < .75 for w in (first, second, following)):
            continue
        if len({w.get('speaker') for w in (first, second, following)}) != 1:
            continue
        if not (.07 <= first['end'] - first['start'] <= .6 and 0 <= second['start'] - first['end'] <= .18 and 0 <= following['start'] - second['end'] <= .25):
            continue
        if any(w['text'].rstrip().endswith(('.', '!', '?', ',', '。', '！', '？')) for w in (first, second)):
            continue
        verification = first.get('repetition_verification')
        if first.get('language') == 'en' and not (verification and verification.get('accepted')):
            continue
        start = first['start']; end = min(first['end'], second['start'] - .015)
        evidence = 'immediate repeated function word; same speaker; short first word; following content retained'
        if verification is not None:
            if not verification.get('accepted'):
                continue
            start, end = verification.get('start'), verification.get('end')
            if not valid({'start': start, 'end': end}, duration):
                continue
            previous_end, next_start = verification.get('previous_word_end'), verification.get('next_word_start')
            if not all(isinstance(t, (int, float)) and math.isfinite(t) for t in (previous_end, next_start)):
                continue
            if start < previous_end or end > next_start - .015:
                continue
            evidence += '; ' + verification['method']
        if end > start:
            cuts.append({'start': start, 'end': end, 'reason': 'stutter', 'enabled': True, 'uncertain': False,
                         'evidence': evidence})
    for first, second in zip(utterances, utterances[1:]):
        if len(first) < 3 or len(second) < len(first) + 2:
            continue
        if second[0]['start'] - first[-1]['end'] > 2.5 or first[0].get('speaker') != second[0].get('speaker'):
            continue
        involved = first + second
        if any(w.get('uncertain') or w.get('overlap') or w.get('interpolated') or w.get('probability', 0) < .65 for w in involved):
            continue
        prefix = normalize(''.join(w['text'] for w in first))
        following = normalize(''.join(w['text'] for w in second))
        # At least three meaningful repeated words, with a longer completed take.
        # Whole sentence repetition/emphasis and short repetitions are preserved.
        if len(prefix) < 8 or not following.startswith(prefix) or len(following) < len(prefix) * 1.3:
            continue
        if first[-1]['text'].rstrip().endswith(('.', '!', '?', '。', '！', '？')) and not first[-1].get('clipped'):
            continue
        a = max(0, first[0]['start'] - .06)
        b = min(second[0]['start'] - .10, first[-1]['end'] + .08)
        if b > a:
            cuts.append({'start': a, 'end': b, 'reason': 'restart',
                         'evidence': 'same speaker; >=3 repeated prefix words; incomplete first take; longer continuation; reliable word times',
                         'enabled': True, 'uncertain': False})
    # Merge adjacent removal reasons; never let one cut span a protected interval.
    result = []
    for row in sorted(cuts, key=lambda r: r['start']):
        if any(p['end'] > row['start'] and p['start'] < row['end'] for p in protected):
            row = {**row, 'enabled': False, 'uncertain': True, 'evidence': row['evidence'] + '; overlap/uncertain speech protected'}
        if result and row['start'] < result[-1]['end']:
            # Preserve the narrower speech cut rather than deleting through a word.
            if row['reason'] != 'silence':
                result[-1]['end'] = row['start']
            else:
                row['start'] = result[-1]['end']
        if row['end'] > row['start']:
            result.append(row)
    return result
