"""Monotonic reference matching. Script discrepancies never authorize deletion."""
import unicodedata


def normalize(text):
    return ''.join(c.casefold() for c in unicodedata.normalize('NFKC', text) if c.isalnum())


def align_script(words, script):
    normalized = []; offsets = []
    for index, char in enumerate(script):
        part = normalize(char)
        normalized.extend(part)
        offsets.extend([index] * len(part))
    text = ''.join(normalized)
    cursor = 0; matches = []; unmatched = []; covered = []
    for index, word in enumerate(words):
        token = normalize(word['text'])
        position = text.find(token, cursor) if token else -1
        if position < 0:
            unmatched.append(index)
            continue
        stop = position + len(token)
        matches.append({'word': index, 'script_start': offsets[position], 'script_end': offsets[stop - 1] + 1})
        covered.append((position, stop)); cursor = stop
    missing = []; cursor = 0
    for start, end in covered:
        if start > cursor:
            missing.append({'start': offsets[cursor], 'end': offsets[start - 1] + 1})
        cursor = end
    if cursor < len(text):
        missing.append({'start': offsets[cursor], 'end': len(script)})
    return {'matches': matches, 'unmatched_words': unmatched, 'missing_script': missing,
            'authority': 'reference only; missing/adlib/mismatched text is retained'}
