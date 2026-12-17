"""Independent English repetition verification using local MIT Wav2Vec2 weights.

CTC recognition confirms both occurrences without being given their text. Token
peaks receive bounded acoustic margins; neighboring retained words bound them.
"""
import math
from pathlib import Path
import unicodedata


def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFKC',text).upper() if 'A'<=c<='Z' or c=="'")


def decoded_words(emission, labels, origin):
    """Collapse CTC repeats/blanks; keep the complete runs and their scores."""
    import numpy as np
    ids=emission.argmax(-1)
    characters=[]
    cursor=0
    while cursor<len(ids):
        stop=cursor+1
        while stop<len(ids) and ids[stop]==ids[cursor]:stop+=1
        token=int(ids[cursor])
        if token:
            # The public model has stride320 and receptive field400 at16kHz.
            characters.append({'text':labels[token],'start':origin+cursor*.02+.0125,
                'end':origin+stop*.02+.0125,
                'probability':float(np.exp(emission[cursor:stop,token]).mean())})
        cursor=stop
    result=[];letters=[]
    def finish():
        if letters:
            result.append({'text':''.join(c['text'] for c in letters),'start':letters[0]['start'],
                'end':letters[-1]['end'],'probability':sum(c['probability'] for c in letters)/len(letters)})
            letters.clear()
    for char in characters:
        if char['text']=='|':finish()
        else:letters.append(char)
    finish()
    return result


class RepetitionVerifier:
    def __init__(self,checkpoint):
        self.checkpoint=Path(checkpoint)
        self.model=None
        self.labels=('-', '|', 'E', 'T', 'A', 'O', 'N', 'I', 'H', 'S', 'R', 'D', 'L', 'U', 'M',
                     'W', 'C', 'F', 'G', 'Y', 'P', 'B', 'V', 'K', "'", 'X', 'J', 'Q', 'Z')

    def __call__(self,audio,selected,pair_index,offset):
        import numpy as np
        import torch
        if self.model is None:
            from torchaudio.models import wav2vec2_base
            self.model=wav2vec2_base(aux_num_out=29).eval()
            self.model.load_state_dict(torch.load(self.checkpoint,map_location='cpu',weights_only=True))
        first,second,following=selected[pair_index:pair_index+3]
        left=max(0.,selected[0]['start']-offset-.3)
        right=min(len(audio)/16000,selected[-1]['end']-offset+.3)
        if right<=left or right-left>12:
            return {'accepted':False,'reason':'independent acoustic context unavailable'}
        piece=np.array(audio[round(left*16000):round(right*16000)],dtype=np.float32,copy=True)
        with torch.inference_mode():
            logits,_=self.model(torch.from_numpy(piece).unsqueeze(0))
            emission=logits[0].log_softmax(-1).numpy()
        recognized=decoded_words(emission,self.labels,offset+left)
        expected=[normalize(w['text']) for w in (first,second,following)]
        matches=[]
        for i in range(len(recognized)-2):
            rows=recognized[i:i+3]
            if [normalize(w['text']) for w in rows]!=expected:continue
            if max(abs(rows[0]['start']-first['start']),abs(rows[1]['start']-second['start']))>.5:continue
            if min(w['probability'] for w in rows)<.6:continue
            if pair_index and (not i or normalize(recognized[i-1]['text'])!=normalize(selected[pair_index-1]['text'])):continue
            matches.append(i)
        if len(matches)!=1:
            return {'accepted':False,'reason':'two repetitions and adjacent content not independently confirmed',
                    'method':'Wav2Vec2 base960h English CTC; unconstrained greedy recognition'}
        i=matches[0];one,two,after=recognized[i:i+3]
        previous=recognized[i-1] if i else None
        # 60ms is three model frames, bounded by neighboring token cores. It
        # restores context around CTC peaks without spanning another word.
        margin=.06
        start=max(one['start']-margin,(previous['end']+one['start'])/2 if previous else offset+left)
        end=min(one['end']+margin,(one['end']+two['start'])/2)
        next_start=max(two['start']-margin,(one['end']+two['start'])/2)
        previous_end=min(previous['end']+margin,(previous['end']+one['start'])/2) if previous else start
        if not all(math.isfinite(t) for t in (start,end,next_start,previous_end)) or not(previous_end<=start<end<=next_start):
            return {'accepted':False,'reason':'independent word boundaries overlap'}
        return {'accepted':True,'start':start,'end':end,'next_word_start':next_start,
            'previous_word_end':previous_end,'probability':min(one['probability'],two['probability'],after['probability']),
            'method':'Wav2Vec2 base960h English CTC; both repeats and adjacent content recognized independently; bounded3-frame margins',
            'reference_labels_used':False}
