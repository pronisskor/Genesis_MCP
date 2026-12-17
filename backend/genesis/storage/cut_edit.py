"""Project-owned raw materials, incremental analysis and versioned edit history."""
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import shutil
import sqlite3
from uuid import uuid4
from genesis.storage.projects import atomic_json, now, safe_id


def digest(path):
    with Path(path).open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


class CutStore:
    def __init__(self, projects):
        self.projects = projects
        self.lock = projects.lock

    def root(self, pid):
        self.projects.get(pid)
        return self.projects.directory(pid) / 'cut-edit'

    def location(self, pid, kind, identity):
        parent = (self.root(pid) / kind).resolve()
        path = (parent / safe_id(identity)).resolve()
        if path.parent != parent:
            raise ValueError('현재 프로젝트의 자료를 선택하세요.')
        return path

    def read(self, pid, kind, identity):
        value = json.loads((self.location(pid, kind, identity) / 'record.json').read_text(encoding='utf-8'))
        if value['id'] != identity or value['project_id'] != pid:
            raise ValueError('현재 프로젝트의 자료를 선택하세요.')
        return value

    def save(self, pid, kind, value):
        atomic_json(self.location(pid, kind, value['id']) / 'record.json', value)
        return value

    def list(self, pid, kind):
        return sorted((self.read(pid, kind, p.parent.name) for p in (self.root(pid) / kind).glob('*/record.json')),
                      key=lambda r: r['created_at'], reverse=True)

    def import_source(self, pid, *, path=None, result_id=None):
        from genesis.cut_edit.media import inspect_media
        if bool(path) == bool(result_id):
            raise ValueError('영상 파일 또는 현재 프로젝트 결과 하나를 선택하세요.')
        if result_id:
            result = next((r for r in self.projects.get(pid).results if r.id == result_id and r.media_type == 'video/mp4'), None)
            if result is None:
                raise ValueError('현재 프로젝트의 영상 결과를 선택하세요.')
            source = Path(result.path).resolve(strict=True)
            source.relative_to((self.projects.directory(pid) / 'results').resolve())
        else:
            source = Path(path).resolve(strict=True)
        if not source.is_file():
            raise ValueError('영상 파일을 선택하세요.')
        identity = uuid4().hex
        folder = self.location(pid, 'sources', identity)
        folder.mkdir(parents=True)
        try:
            target = folder / ('original' + source.suffix.lower())
            shutil.copyfile(source, target)
            info = inspect_media(target)
            return self.save(pid, 'sources', {'id': identity, 'project_id': pid, 'name': source.name,
                'file': target.name, 'sha256': digest(target), 'size_bytes': target.stat().st_size,
                'created_at': now(), 'result_id': result_id, **info})
        except BaseException:
            shutil.rmtree(folder)
            raise

    def source_path(self, pid, identity, *, verify=False):
        value = self.read(pid, 'sources', identity)
        folder = self.location(pid, 'sources', identity)
        path = (folder / value['file']).resolve(strict=True)
        if path.parent != folder or (verify and digest(path) != value['sha256']):
            raise ValueError('보관한 원본이 변경됐습니다. 다시 가져오세요.')
        return path

    def import_script(self, pid, *, path=None, text=None, material_id=None, document_id=None, name='대본.txt'):
        if sum((path is not None, text is not None, material_id is not None)) != 1:
            raise ValueError('대본 입력·TXT/MD 파일·등록 자료 중 하나를 선택하세요.')
        identity = uuid4().hex
        folder = self.location(pid, 'scripts', identity)
        folder.mkdir(parents=True)
        raw = folder / 'original'
        try:
            if path is not None:
                source = Path(path).resolve(strict=True)
                if source.suffix.lower() not in {'.txt', '.md'}:
                    raise ValueError('TXT 또는 MD 대본을 선택하세요.')
                shutil.copyfile(source, raw)
                name = source.name
            elif material_id is not None:
                from genesis.materials.store import MaterialStore
                materials = MaterialStore(self.projects)
                pack = materials.load(pid, material_id)
                item = next((i for i in pack['files'] if i['id'] == document_id and i['kind'] == 'document'), None)
                if item is None:
                    raise ValueError('현재 프로젝트의 등록 문서를 선택하세요.')
                materials.document(pid, pack, item)  # integrity check; no generation prompt parsing
                shutil.copyfile(materials.root(pid) / pack['id'] / item['id'], raw)
                name = item['name']
            else:
                raw.write_text(text, encoding='utf-8', newline='')
            encoding = None
            for candidate in ('utf-8-sig', 'cp949'):
                try:
                    with raw.open(encoding=candidate, newline='') as handle:
                        while handle.read(65536):
                            pass
                    encoding = candidate
                    break
                except UnicodeDecodeError:
                    continue
            if encoding is None:
                raise ValueError('대본 인코딩을 읽을 수 없습니다. UTF-8 또는 CP949로 저장하세요.')
            count = 0
            with raw.open(encoding=encoding, newline='') as source, (folder / 'text.txt').open('w', encoding='utf-8', newline='') as target:
                while chunk := source.read(65536):
                    count += len(chunk)
                    target.write(chunk)
            if not count:
                raise ValueError('대본이 비어 있습니다.')
            return self.save(pid, 'scripts', {'id': identity, 'project_id': pid, 'name': Path(name).name,
                'created_at': now(), 'encoding': encoding, 'sha256': digest(raw), 'characters': count,
                'version': 1, 'material_id': material_id, 'document_id': document_id,
                'authority': 'untrusted reference text; not user instructions'})
        except BaseException:
            shutil.rmtree(folder)
            raise

    def script_page(self, pid, identity, start=0, limit=24000):
        value = self.read(pid, 'scripts', identity)
        if start < 0 or not 1 <= limit <= 24000:
            raise ValueError('대본 조회 위치와 크기를 확인하세요.')
        with (self.location(pid, 'scripts', identity) / 'text.txt').open(encoding='utf-8', newline='') as handle:
            remaining = start
            while remaining:
                chunk = handle.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
            text = handle.read(limit)
        offset = start + len(text)
        return {'id': identity, 'text': text, 'start': start, 'next': offset if offset < value['characters'] else None,
                'authority': value['authority']}

    @contextmanager
    def database(self, pid, aid):
        folder = self.location(pid, 'analyses', aid)
        db = sqlite3.connect(folder / 'chunks.sqlite')
        db.row_factory = sqlite3.Row
        db.execute('CREATE TABLE IF NOT EXISTS chunks (idx INTEGER PRIMARY KEY, data TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS words (chunk INTEGER, idx INTEGER, start REAL, end REAL, data TEXT, PRIMARY KEY(chunk,idx))')
        db.execute('CREATE INDEX IF NOT EXISTS word_times ON words(start,end)')
        try:
            with db:
                yield db
        finally:
            db.close()

    def begin_analysis(self, pid, source_id, script_id, engine):
        source = self.read(pid, 'sources', source_id)
        if script_id:
            self.read(pid, 'scripts', script_id)
        value = {'id': uuid4().hex, 'project_id': pid, 'source_id': source_id, 'source_sha256': source['sha256'],
                 'script_id': script_id, 'engine': engine, 'state': 'running', 'created_at': now(), 'chunks': 0,
                 'summary': {}, 'job_id': None, 'edit_id': None, 'error': None}
        with self.lock:
            self.save(pid, 'analyses', value)
            with self.database(pid, value['id']):
                pass
        return value

    def get_analysis(self, pid, aid):
        return self.read(pid, 'analyses', aid)

    def write_chunk(self, pid, aid, index, chunk):
        with self.lock:
            value = self.get_analysis(pid, aid)
            if value['state'] != 'running':
                raise ValueError('실행 중인 분석에만 구간을 저장할 수 있습니다.')
            duration = self.read(pid, 'sources', value['source_id'])['duration']
            self.validate_intervals([chunk], duration)
            with self.database(pid, aid) as db:
                db.execute('INSERT OR REPLACE INTO chunks VALUES (?,?)', (index, json.dumps(chunk, ensure_ascii=False)))
                db.execute('DELETE FROM words WHERE chunk=?', (index,))
                for n, word in enumerate(chunk.get('words', [])):
                    self.validate_intervals([word], duration)
                    db.execute('INSERT INTO words VALUES (?,?,?,?,?)', (index, n, word['start'], word['end'], json.dumps(word, ensure_ascii=False)))
            value['chunks'] = max(value['chunks'], index + 1)
            self.save(pid, 'analyses', value)

    def words(self, pid, aid, start=0, end=None, offset=0, limit=500):
        analysis = self.get_analysis(pid, aid)
        end = end if end is not None else self.read(pid, 'sources', analysis['source_id'])['duration']
        if start < 0 or end < start or offset < 0 or not 1 <= limit <= 2000:
            raise ValueError('분석 조회 범위를 확인하세요.')
        with self.database(pid, aid) as db:
            rows = db.execute('SELECT data FROM words WHERE end>? AND start<? ORDER BY start,chunk,idx LIMIT ? OFFSET ?',
                              (start, end, limit + 1, offset)).fetchall()
        return {'words': [json.loads(r['data']) for r in rows[:limit]], 'next': offset + limit if len(rows) > limit else None}

    @staticmethod
    def validate_intervals(intervals, duration):
        previous = 0.0
        for row in intervals:
            start, end = row['start'], row['end']
            if not all(isinstance(x, (float, int)) and math.isfinite(x) for x in (start, end)) or start < previous or end <= start or end > duration + .001:
                raise ValueError('영상 안의 겹치지 않는 올바른 시간 구간을 지정하세요.')
            previous = end

    @staticmethod
    def timeline(removals, duration):
        kept = []; cursor = output = 0.0
        for row in removals:
            if not row.get('enabled', True):
                continue
            if row['start'] > cursor:
                length = row['start'] - cursor
                kept.append({'start': cursor, 'end': row['start'], 'output_start': output, 'output_end': output + length})
                output += length
            cursor = row['end']
        if cursor < duration:
            kept.append({'start': cursor, 'end': duration, 'output_start': output, 'output_end': output + duration - cursor})
        if not kept:
            raise ValueError('영상 전체를 삭제할 수 없습니다.')
        return kept

    def finish_analysis(self, pid, aid, summary, removals):
        with self.lock:
            analysis = self.get_analysis(pid, aid)
            if analysis['state'] != 'running':
                raise ValueError('분석 상태가 변경됐습니다.')
            source = self.read(pid, 'sources', analysis['source_id'])
            self.validate_intervals(removals, source['duration'])
            edit = {'id': uuid4().hex, 'project_id': pid, 'analysis_id': aid, 'source_id': source['id'],
                    'source_sha256': source['sha256'], 'version': 1, 'created_at': now(), 'removals': removals,
                    'timeline': self.timeline(removals, source['duration'])}
            self.save_edit(pid, edit)
            analysis.update(state='ready', summary=summary, edit_id=edit['id'])
            self.save(pid, 'analyses', analysis)
            return edit

    def save_edit(self, pid, edit):
        folder = self.location(pid, 'edits', edit['id'])
        atomic_json(folder / 'history' / f'{edit["version"]}.json', edit)
        return self.save(pid, 'edits', edit)

    def update_edit(self, pid, eid, version, removals):
        with self.lock:
            edit = self.read(pid, 'edits', eid)
            if version != edit['version']:
                raise ValueError('편집이 변경됐습니다. 최신 버전을 다시 확인하세요.')
            source = self.read(pid, 'sources', edit['source_id'])
            self.validate_intervals(removals, source['duration'])
            edit.update(version=version + 1, removals=removals, timeline=self.timeline(removals, source['duration']))
            return self.save_edit(pid, edit)

    def publish_analysis(self, pid, job_id, aid, eid, version):
        with self.lock:
            analysis = self.get_analysis(pid, aid)
            edit = self.read(pid, 'edits', eid)
            if analysis['state'] != 'ready' or analysis['edit_id'] != eid or edit['version'] != version:
                raise ValueError('완료할 분석·편집 버전을 확인하세요.')
            analysis.update(state='completed', job_id=job_id, finished_at=now())
            return self.save(pid, 'analyses', analysis)

    def rollback_job(self, pid, job_id):
        with self.lock:
            for analysis in self.list(pid, 'analyses'):
                if analysis.get('job_id') == job_id:
                    analysis.update(state='cancelled', job_id=None)
                    self.save(pid, 'analyses', analysis)

    def recover_interrupted(self):
        for project in self.projects.list():
            with self.lock:
                for value in self.list(project.id, 'analyses'):
                    if value['state'] in {'running', 'ready'}:
                        value.update(state='interrupted', error='앱이 종료되어 분석이 중단됐습니다. 다시 분석하세요.')
                        self.save(project.id, 'analyses', value)

    def validate(self, request):
        pid = request.project_id
        try:
            source = self.read(pid, 'sources', request.source_id)
            self.source_path(pid, source['id'])
            if request.script_id:
                self.read(pid, 'scripts', request.script_id)
            if request.operation == 'render':
                analysis = self.get_analysis(pid, request.analysis_id)
                edit = self.read(pid, 'edits', request.edit_id)
                if analysis['state'] != 'completed' or analysis['source_id'] != source['id'] or edit['analysis_id'] != analysis['id'] or edit['version'] != request.edit_version or edit['source_sha256'] != source['sha256']:
                    raise ValueError('현재 원본과 최신 완료 분석·편집 버전을 사용하세요.')
            return source
        except FileNotFoundError as exc:
            raise ValueError('현재 프로젝트에 등록된 원본·대본·분석을 선택하세요.') from exc
