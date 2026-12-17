"""Locate exact source spans; markdown presentation never rewrites prompt text."""
import hashlib
import re
from pathlib import PurePosixPath, PureWindowsPath


def number(value):
    if not isinstance(value,str) or not re.fullmatch(r'(?i)s?\d+',value):
        raise ValueError('장면 번호는 2 또는 S02 형식으로 지정하세요.')
    return str(int(value.lstrip('Ss')))


def image_number(name):
    match=re.match(r'(?i)^(?:(?:image|img|photo|frame|scene|사진|이미지|장면|s)[ _-]*)?0*(\d+)(?=$|[^\d])',PurePosixPath(name.replace('\\','/')).stem)
    return number(match[1]) if match else None


def clean_label(line):
    return re.sub(r'^[#\s*]+|[\s*：:]+$', '', line.strip())


def label(line):
    return clean_label(re.sub(r'^\s*[-+]\s+','',line))


def kind_for(title):
    video=bool(re.search(r'(?i)\bvideo\b|영상|비디오|\bLTX\b',title))
    image=bool(re.search(r'(?i)\bimage\b|이미지|사진|z.image',title))
    return 'video' if video and not image else 'image' if image and not video else None


def prompt_mode(value):
    if re.fullmatch(r'(?i)(?:긍정\s*프롬프트|positive(?:\s*prompt)?|prompt|프롬프트)',value):return 'positive'
    if re.fullmatch(r'(?i)(?:부정\s*프롬프트|negative(?:\s*prompt)?)',value):return 'negative'
    return None


def _lines(text):
    # Keep CRCRLF as one newline sequence and retain exact source offsets.
    return [(m.start(),m.end(),m.group()) for m in re.finditer(r'[^\r\n]*(?:\r*\n|\r|$)',text) if m.start()!=m.end()]


def _fence(line):
    match=re.match(r'^\s*(`{3,}|~{3,})([^\r\n]*)',line)
    return (match[1][0],len(match[1]),match[2].strip()) if match else None


def _heading(value):
    match=re.match(r'(?i)^(?:(?:scene|shot|video|image|prompt|장면|영상|비디오|이미지|사진|프롬프트|s)[ _#-]*)?(\d{1,6})(?:[.)\]: _-]+|$)(.*)$',value)
    if match:return number(match[1])
    match=re.match(r'(?i)^[a-z][a-z0-9_-]*?[-_](\d{1,6})(?:[.)\]: _-]+.*|$)',value)
    return number(match[1]) if match else None


SOURCE_FIELD = re.compile(r'(?i)^(source[ _]image|image[ _]path|시작(?:\s*(?:사진|이미지))?|끝(?:\s*(?:사진|이미지))?|start(?:[ _]image)?|end(?:[ _]image)?)\s*[:：]\s*(.+?)\s*$')
SETTING_FIELD = re.compile(r'(?i)^(input[ _]mode|time[ _]range|duration(?:_seconds)?|영상\s*길이|길이|comfy_ltx_seconds)\s*[:：]\s*(.*?)\s*$')


def _header_fields(rows):
    fields=[];fence=None
    for start,end,line in rows:
        token=_fence(line)
        if fence:
            if token and token[0]==fence[0] and token[1]>=fence[1] and not token[2]:fence=None
            continue
        if token:fence=token;continue
        value=label(line);source=SOURCE_FIELD.match(value);setting=SETTING_FIELD.match(value)
        if source:
            role='end' if re.match(r'(?i)끝|end',source[1]) else 'start'
            fields.append((role,source[2]))
        elif setting:fields.append((setting[1].lower().replace(' ','_'),setting[2]))
    return fields


def _has_header(rows):
    keys={key for key,value in _header_fields(rows)}
    return len(keys)>=2 and bool(keys & {'start','input_mode'})


def prompt_body_start(rows):
    """Only explicit prompt markers or a structured shot after a real header."""
    fence=None;candidate=None;shot_seen=False
    for index,(start,end,line) in enumerate(rows):
        token=_fence(line)
        if fence:
            if token and token[0]==fence[0] and token[1]>=fence[1] and not token[2]:fence=None
            continue
        if prompt_mode(label(line))=='positive':return start
        if token:
            if candidate is None and not shot_seen and _has_header(rows[:index]):candidate=start
            fence=token;continue
        if re.match(r'(?i)^\s*\[SHOT\](?:\s|$)',line):
            if not shot_seen and candidate is None and _has_header(rows[:index]):candidate=start
            shot_seen=True
    return candidate


def mixed_prompt_header(text):
    """Detect a whole scene wrapper; never delete matching words inside a prompt."""
    rows=_lines(text);start=prompt_body_start(rows)
    return start is not None and _has_header([row for row in rows if row[0]<start])


def sections(text, *, source_sha256=None):
    lines=_lines(text);heads=[];fence=None;scene_level=None;style=None;document_kind=None
    for index,(start,end,line) in enumerate(lines):
        token=_fence(line)
        if fence:
            if token and token[0]==fence[0] and token[1]>=fence[1] and not token[2]:fence=None
            continue
        if token:fence=token;continue
        markdown=re.match(r'^\s*(#{1,6})\s+',line)
        value=clean_label(line);num=_heading(value)
        if not heads and markdown and len(markdown[1])==1:document_kind=kind_for(value) or document_kind
        if num is None:continue
        if markdown:
            level=len(markdown[1])
            if style=='list' or scene_level is not None and level>scene_level:continue
            scene_level=level if scene_level is None else min(scene_level,level);style='heading'
        else:
            if style=='heading' or not re.match(r'^\s*\d+[.)]\s+',line):continue
            following=next((label(row[2]) for row in lines[index+1:index+5] if row[2].strip()),'')
            if not prompt_mode(following):continue
            style='list'
        heads.append((index,num,kind_for(value) or document_kind,value))
    if not heads:
        body_start=prompt_body_start(lines)
        header=[row for row in lines if body_start is not None and row[0]<body_start]
        if body_start is not None and _has_header(header):
            sources=[value for key,value in _header_fields(header) if key=='start']
            shots=sum(bool(re.match(r'(?i)^\s*\[SHOT\](?:\s|$)',line)) for start,end,line in lines)
            if shots!=1 or len(sources)!=1:return [],['장면이 여러 개이거나 시작 사진이 모호합니다. 장면별 번호 제목을 지정하세요.']
            num=image_number(sources[0].strip('`" '))
            if num is None:return [],['사진 이름에서 장면 번호를 확인할 수 없습니다. 장면 번호 제목을 지정하세요.']
            title=next((label(row[2]) for row in header if row[2].strip()),f'{num} Video')
            heads=[(-1,num,'video',title)]
    result=[];issues=[];seen=set();identity=source_sha256 or hashlib.sha256(text.encode('utf-8')).hexdigest()
    for ordinal,(index,num,kind,title) in enumerate(heads):
        if num in seen:issues.append(f'{num}번 프롬프트가 중복됩니다.')
        seen.add(num);end_index=heads[ordinal+1][0] if ordinal+1<len(heads) else len(lines)
        begin=lines[index][0] if index>=0 else 0;end=lines[end_index][0] if end_index<len(lines) else len(text)
        spans={'positive':[],'negative':[]};fenced={'positive':False,'negative':False}
        body_start=prompt_body_start(lines[index+1:end_index])
        mode=None;named=body_start is not None;ignored=False;settings_block=False;fence=None;fence_mode=None;content_start=None
        images={};settings={};section_issues=[];folder_hint=None
        for start,line_end,line in lines[index+1:end_index]:
            token=_fence(line)
            if fence:
                if token and token[0]==fence[0] and token[1]>=fence[1] and not token[2]:
                    if fence_mode:spans[fence_mode].append([content_start,start]);fenced[fence_mode]=True
                    fence=None;fence_mode=None;mode=None
                continue
            if start==body_start:mode='positive';ignored=False;settings_block=False
            value=label(line);new_mode=prompt_mode(value)
            if new_mode:mode=new_mode;named=True;ignored=False;settings_block=False;continue
            if re.fullmatch(r'(?i)(?:설정|settings)',value):mode=None;ignored=False;settings_block=True;named=True;continue
            if re.fullmatch(r'(?i)(?:내용\s*요약|summary|설명)',value):mode=None;ignored=True;settings_block=False;continue
            if re.match(r'^\s*#{1,6}\s+',line) and mode is None:
                if settings_block:section_issues.append(f'{num}번 지원하지 않는 설정 항목을 확인하세요.')
                elif body_start is None or start>=body_start:ignored=True
                continue
            if token:
                if settings_block:section_issues.append(f'{num}번 설정은 코드 블록 밖에 명시해 주세요.')
                fence=token;fence_mode=mode or ('positive' if not named and not ignored else None);content_start=line_end
                continue
            if mode is None and not ignored:
                field=SOURCE_FIELD.match(value)
                if field:
                    raw_name=field[2].strip('`" ');path=PureWindowsPath(raw_name) if '\\' in raw_name else PurePosixPath(raw_name)
                    role='end' if re.match(r'(?i)끝|end',field[1]) else 'start'
                    images[role]=path.name
                    if path.parent.name and path.parent.name not in {'.','..'}:folder_hint=path.parent.name
                    continue
                input_mode=re.match(r'(?i)^input[ _]mode\s*[:：]\s*(.*?)\s*$',value)
                if input_mode:
                    if input_mode[1].lower() not in {'image-to-video','text-to-video','i2v','t2v'}:section_issues.append(f'{num}번 입력 방식을 확인하세요.')
                    continue
                duration=re.match(r'(?i)^(?:duration(?:_seconds)?|영상\s*길이|길이)\s*[:：]\s*(.*?)\s*$',value)
                if duration:
                    valid=re.fullmatch(r'(\d+(?:\.\d+)?)\s*(?:초|s|seconds)?',duration[1],re.I)
                    if valid:settings['duration_seconds']=float(valid[1])
                    else:section_issues.append(f'{num}번 영상 길이 값을 확인하세요.')
                    continue
                if re.match(r'(?i)^(?:time[ _]range|comfy_ltx_seconds)\s*[:：]',value):continue
            if settings_block:
                if line.strip():section_issues.append(f'{num}번 지원하지 않는 설정 항목을 확인하세요.')
                continue
            if mode and (spans[mode] or line.strip()):spans[mode].append([start,line_end])
            elif not named and not ignored and line.strip():mode='positive';spans[mode].append([start,line_end])
        if fence and fence_mode:section_issues.append(f'{num}번 프롬프트 코드 블록을 닫아 주세요.')
        for key in spans:
            if not fenced[key] and spans[key]:
                while spans[key] and not text[slice(*spans[key][0])].strip('\r\n'):spans[key].pop(0)
                while spans[key] and not text[slice(*spans[key][-1])].strip('\r\n'):spans[key].pop()
                if spans[key]:
                    a,b=spans[key][-1];spans[key][-1]=[a,b-len(text[a:b])+len(text[a:b].rstrip('\r\n'))]
        positive=''.join(text[a:b] for a,b in spans['positive']);negative=''.join(text[a:b] for a,b in spans['negative'])
        if not positive.strip():section_issues.append(f'{num}번 긍정 프롬프트가 없습니다.')
        issues.extend(section_issues)
        result.append({'number':num,'kind':kind,'title':title,'positive':positive,'negative':negative,
            'images':images,'image_folder_hint':folder_hint,'settings':settings,'issues':section_issues,
            'section_id':'section-'+hashlib.sha256(f'{identity}:{begin}'.encode()).hexdigest()[:24],
            'offset':begin,'end_offset':end,'spans':spans})
    return result,issues

