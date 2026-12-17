"""Live deterministic application capability inventory; no LLM runtime."""
from dataclasses import dataclass


@dataclass(frozen=True)
class ActionSpec:
    tasks: tuple[str, ...]
    authorization: str = 'legacy'


ACTIONS = {
    'discover_operations': ActionSpec((), 'read'),
    'describe_operation': ActionSpec((), 'read'),
    'execute_operation': ActionSpec((), 'read'),
    'operation_receipt': ActionSpec((), 'read'),
    'submit_workflow': ActionSpec((), 'read'),
    'get_state': ActionSpec((), 'read'),
    'get_capabilities': ActionSpec((), 'read'),
    'list_cut': ActionSpec((), 'read'),
    'read_cut': ActionSpec((), 'read'),
    'import_cut_result': ActionSpec(('cut',), 'current_request'),
    'set_cut_script': ActionSpec(('cut','materials'), 'current_request'),
    'update_cut_edit': ActionSpec(('cut',), 'current_request'),
    'run_cut': ActionSpec(('cut',), 'current_request'),
    'remember_work': ActionSpec((), 'read'),
    'read_history': ActionSpec((), 'read'),
    'read_material': ActionSpec((), 'read'),
    'list_references': ActionSpec((), 'read'),
    'save_reference_folder': ActionSpec(('references',), 'current_request'),
    'organize_references': ActionSpec(('references',), 'current_request'),
    'set_reference_sort': ActionSpec(('references',), 'current_request'),
    'remove_reference': ActionSpec(('references',), 'current_request'),
    'add_material_items': ActionSpec(('queue',), 'current_request'),
    'set_draft': ActionSpec(('draft','cut'), 'current_request'),
    'add_item': ActionSpec(('queue',), 'current_request'),
    'update_item': ActionSpec(('queue',)),
    'remove_item': ActionSpec(('queue',)),
    'reorder_items': ActionSpec(('queue',)),
    'start_queue': ActionSpec(('generation',)),
    'stop_queue': ActionSpec(('generation',)),
    'generate': ActionSpec(('generation',)),
    'cancel_generation': ActionSpec(('generation','cut')),
    'import_result': ActionSpec(('references', 'draft', 'queue', 'generation')),
    'set_output_directory': ActionSpec(('storage',)),
    'save_results': ActionSpec(('storage',)),
}


ACTIONS = {name: spec for name, spec in ACTIONS.items() if name not in {'remember_work','read_history'}}


READ_ACTIONS = frozenset(name for name, spec in ACTIONS.items() if spec.authorization == 'read')


CURRENT_REQUEST_ACTIONS = frozenset(name for name, spec in ACTIONS.items() if spec.authorization == 'current_request')


FEATURES = (
    ('cut_edit', '컷 편집: 영상·대본 선택, 자동 언어/음성 구분, 분석·불필요 구간 정리·복원·출력·목록·취소', 'cut', ('list_cut','read_cut','import_cut_result','set_cut_script','update_cut_edit','run_cut','cancel_generation'), 'backend'),
    ('prompts', '이미지·영상 프롬프트 작성·수정·원문 조회', 'prompt', ('remember_work','read_history'), 'chat'),
    ('drafts', '이미지·영상·업스케일 입력·길이·화면 비율·해상도·품질 설정', 'draft', ('set_draft',), 'backend'),
    ('generation', '이미지·영상 생성, 이미지·영상 업스케일, 프레임 보간, 진행·취소', 'generation', ('generate','cancel_generation','get_state'), 'backend'),
    ('queue', '작업 목록 추가·수정·삭제·순서·실행·중지', 'queue', ('add_item','update_item','remove_item','reorder_items','start_queue','stop_queue'), 'backend'),
    ('materials', '첨부 자료 원문 분할·번호별 조회·원문/사진 직접 연결·목록 추가', 'materials', ('read_material','set_draft','add_material_items','generate'), 'backend'),
    ('reference_library', '레퍼런스 검색·폴더 생성/이름 변경·사진 일괄 이동·번호순 정렬·목록 삭제', 'references', ('list_references','save_reference_folder','organize_references','set_reference_sort','remove_reference'), 'backend'),
    ('results', '생성 결과 확인·기존 결과를 입력으로 사용·결과 폴더 저장', 'storage', ('get_state','import_result','save_results','set_output_directory'), 'backend'),
    ('app_help', '제네시스 기능·사용법·현재 생성 모델 안내', 'app', ('get_capabilities','get_state'), 'chat'),
    ('projects', '홈·프로젝트 목록·생성·열기·이름 변경·삭제', 'projects', (), 'ui'),
    ('import_files', '사진·영상·TXT·MD·ZIP 파일 선택과 가져오기', 'materials', (), 'desktop'),
    ('appearance_notifications', '언어·테마·화면 배율·완료/실패/소리 알림', 'settings', (), 'desktop'),
    ('agent_connection', '연결 서비스·모델·응답 수준·연결 시험·본인 로그인', 'settings', (), 'desktop'),
    ('app_information', '앱 정보·버전·라이선스·로그/결과 폴더 열기·알림 시험', 'app', (), 'desktop'),
    ('native_result_save', '결과 다른 이름 저장 대화상자·탐색기 표시', 'storage', (), 'desktop'),
    ('view_controls', '탭·패널·사진 확대·영상 재생·텍스트 복사', 'app', (), 'ui'),
)


FEATURES = tuple(row for row in FEATURES if row[0] not in {'prompts','agent_connection'})


def catalog(operations=None):
    if operations is not None:
        specs=[s for s in operations.describe() if s.get('connected') and s.get('callable',True)]
        def matches(feature,s):
            identity=s['operation_id'];path=s.get('api',{}).get('path','')
            predicates={
                'projects':identity.startswith('projects.'),
                'import_files':identity.startswith(('files.import_','inputs.')) or ('/materials' in path and s.get('api',{}).get('method')=='POST'),
                'appearance_notifications':identity in {'preferences.get','preferences.set','app.notification_test'},
                'agent_connection':identity.startswith('agent.') or path.startswith('/prompt/connection') or path=='/prompt/models',
                'app_information':identity.startswith('app.'),
                'native_result_save':identity in {'results.save_as','results.reveal'},
                'view_controls':identity.startswith(('ui.','clipboard.')),
                'cut_edit':'/cut' in path or identity.startswith('legacy.') and 'cut' in identity,
                'prompts':identity.startswith('prompts.'),
                'drafts':'/draft/' in path or identity=='legacy.set_draft',
                'generation':'generate' in s.get('effects',[]),
                'queue':'/queue' in path,
                'materials':'/materials' in path or identity in {'legacy.read_material','legacy.add_material_items'},
                'reference_library':'/references' in path or '/reference-folders' in path,
                'results':'/results' in path or identity.startswith('results.') or identity in {'legacy.save_results','legacy.set_output_directory'},
                'app_help':identity.startswith('app.') or path in {'/health','/video/models','/system/resources'},
            }
            return predicates.get(feature,False)
        output=[]
        for key,name,task,actions,executor in FEATURES:
            connected=[s['operation_id'] for s in specs if matches(key,s)]
            output.append(dict(id=key,name=name,task=task,internal=True,connected=bool(connected),
                actions=['execute_operation'] if connected else [],operations=connected,executor=executor,
                connection_note='공통 실행기에 연결됨' if connected else '현재 실행 가능한 기능을 확인할 수 없습니다.'))
        return output
    return [dict(id=key, name=name, task=task, internal=True, connected=bool(actions),
                 actions=list(actions), executor=executor,
                 connection_note='에이전트 실행 연결됨' if actions else '아직 에이전트에 연결되지 않은 기능입니다. 화면에서 사용할 수 있습니다.')
            for key, name, task, actions, executor in FEATURES]


def scope_inventory():
    return '\n'.join(f'- {c["name"]} ({c["task"]}); consult the live operation_inventory for execution' for c in catalog())

