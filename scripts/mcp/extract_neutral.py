"""Extract deterministic helpers before removing their former LLM owners."""
import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
G = ROOT / 'backend/genesis'
state = json.loads((ROOT.parent / '.code-edit/state.json').read_text(encoding='utf-8-sig'))
assert state['current_task_id'] == 'TASK-03' and state['tasks']['TASK-03']['status'] == 'RUNNING'


def read(name): return (G / name).read_text(encoding='utf-8')
def write(name, value):
    target = G / name
    assert target.resolve().is_relative_to(G.resolve())
    target.parent.mkdir(parents=True, exist_ok=True)
    if name.endswith('.py'): ast.parse(value, filename=name)
    target.write_text(value, encoding='utf-8')
def replace(text, before, after):
    assert text.count(before) == 1, before[:100]
    return text.replace(before, after, 1)
def region(text, start, end, replacement):
    assert text.count(start) == 1, (start, end)
    a = text.index(start)
    b = text.index(end, a + len(start))
    assert a < b
    return text[:a] + replacement + text[b:]
def segment(text, node):
    start = min([node.lineno, *[d.lineno for d in getattr(node, 'decorator_list', [])]])
    return ''.join(text.splitlines(True)[start-1:node.end_lineno])
def method(text, name, replacement):
    owner = next(n for n in ast.parse(text).body if isinstance(n, ast.ClassDef) and n.name == 'OperationService')
    node = next(n for n in owner.body if isinstance(n, ast.FunctionDef) and n.name == name)
    lines = text.splitlines(True)
    return ''.join(lines[:node.lineno-1]) + replacement + ''.join(lines[node.end_lineno:])


assert (G / 'chat/actions.py').exists(), 'The original helpers must exist until extraction and rewiring finish.'
for name in ['actions.py', 'cancellation.py', 'photos.py']:
    text = read('chat/' + name).replace('genesis.chat.', 'genesis.automation.')
    text = text.replace('ChatAction', 'AppAction').replace('ChatPhoto', 'PhotoReference')
    text = text.replace('genesis_chat_turn', 'genesis_automation_request').replace('chat_photo_input_pool', 'automation_photo_input_pool')
    write('automation/' + name, text)

text = read('chat/capabilities.py')
names = {'ActionSpec','ACTIONS','READ_ACTIONS','CURRENT_REQUEST_ACTIONS','FEATURES','catalog','scope_inventory'}
parts = ['"""Live deterministic application capability inventory; no LLM runtime."""\nfrom dataclasses import dataclass\n']
for node in ast.parse(text).body:
    name = node.name if isinstance(node, (ast.ClassDef, ast.FunctionDef)) else node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None
    if name not in names: continue
    parts.append(segment(text, node))
    if name == 'ACTIONS': parts.append("ACTIONS = {name: spec for name, spec in ACTIONS.items() if name not in {'remember_work','read_history'}}\n")
    if name == 'FEATURES': parts.append("FEATURES = tuple(row for row in FEATURES if row[0] not in {'prompts','agent_connection'})\n")
write('automation/capabilities.py', '\n\n'.join(parts) + '\n')
text = read('chat/continuation.py')
node = next(n for n in ast.parse(text).body if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id == 'PRESETS')
write('automation/motion.py', '"""Existing motion descriptions for an external prompt writer; no model calls."""\n' + segment(text, node) + '\n')

text = read('operations/service.py')
text = text.replace('One app-owned operation surface for chat, UI and durable workflows.', 'One app-owned operation surface for GUI, authorized adapters and durable workflows.')
text = replace(text, "        self._fallback_actions = None\n        if hasattr(app.state,'chat'):\n            app.state.chat.actions.operations=self\n", "        app.state.automation.actions.operations = self\n")
text = method(text, '_actions', '''    def _actions(self):
        actions = self.app.state.automation.actions
        actions.workflows = self.workflows
        return actions
''')
text = region(text, '            from genesis.operations.vision import ContinueInstruction, MediaInstruction\n', '            # Legacy operations remain adapters', '''            from genesis.automation.media import MediaPreparation
            self.specs['media.prepare'] = dict(operation_id='media.prepare',
                description='외부 에이전트용 등록 사진 정보와 요청 설정 조회; 프롬프트 작성이나 생성은 실행하지 않음',
                executor='backend', input_schema=MediaPreparation.model_json_schema(),
                effects=['read'], connected=True, service='genesis.automation.media.prepare_media')
            if 'video.continue_direct' in self.bindings:
                self.bindings['video.continue'] = self.bindings['video.continue_direct']
                self.specs['video.continue'] = dict(self.specs['video.continue_direct'], operation_id='video.continue')
''')
text = text.replace('genesis.chat.capabilities', 'genesis.automation.capabilities').replace('genesis.chat.actions', 'genesis.automation.actions').replace('genesis.chat.cancellation', 'genesis.automation.cancellation')
text = replace(text, "            prompt_lock = getattr(getattr(self.app.state, 'prompts', None), 'lock', None)\n            deferred = binding and (binding.route.path == '/projects/{project_id}' and binding.method == 'DELETE' or\n                binding.route.path in {'/prompt/connection','/prompt/connection/login','/prompt/connection/test'} and binding.method != 'GET')\n            if deferred and prompt_lock and prompt_lock.locked():", "            transaction_lock = getattr(self.app.state.automation, 'transaction_lock', None)\n            deferred = binding and (binding.route.path == '/projects/{project_id}' and binding.method == 'DELETE' or\n                (binding.route.openapi_extra or {}).get('defer_during_transaction') is True)\n            if deferred and transaction_lock and transaction_lock.locked():")
text = region(text, "        if operation == 'video.continue':\n", "        if operation.startswith('legacy.'):\n", "        if operation == 'media.prepare':\n            from genesis.automation.media import prepare_media\n            return prepare_media(self.app, project_id, arguments)\n")
text = region(text, "            if operation=='legacy.read_history':\n", '            with self.app.state.queue.lock,self.app.state.jobs.lock,self.app.state.projects.lock:\n', '')
text = region(text, "            if operation == 'prompts.write':\n", "            if binding.method=='POST' and binding.route.path in", '')
text = text.replace('from genesis.chat.contracts import ChatAction', 'from genesis.automation.contracts import AppAction').replace('ChatAction(', 'AppAction(')
text = method(text, '_authored_arguments', '''    def _authored_arguments(self, project_id, arguments):
        if 'prompt_source' in arguments:
            raise ValueError('내장 대화 이력 대신 외부 에이전트가 작성한 프롬프트 원문을 request에 포함하세요.')
        return arguments
''')
text = text.replace('from genesis.chat.contracts import ChatPhoto', 'from genesis.automation.contracts import PhotoReference').replace('from genesis.chat.photos import resolve_photos', 'from genesis.automation.photos import resolve_photos').replace('ChatPhoto(reference=', 'PhotoReference(reference=')
text = text.replace('Called after ChatService has saved its final reply and released its lock.', 'Flush host effects after the current app transaction releases its snapshot.')
assert 'self.app.state.chat' not in text and 'self.app.state.prompts' not in text and 'genesis.chat.' not in text
write('operations/service.py', text)
write('operations/routes.py', read('operations/routes.py').replace('genesis.chat.photos', 'genesis.automation.photos'))
write('workflows/manager.py', read('workflows/manager.py').replace('genesis.chat.cancellation', 'genesis.automation.cancellation'))
text = read('operations/catalog.py')
text = '\n'.join(line for line in text.split('\n') if "'ui.chat_scroll':" not in line and "'agent.setup':" not in line)
text = text.replace("Literal['agent','queue','composer','settings','references','advanced','preview']", "Literal['queue','composer','settings','references','advanced','preview']")
write('operations/catalog.py', text)

# Move material operations before removing the dedicated chat transport.
text = read('api/routes_chat.py')
parts = ['from fastapi import APIRouter, Request, HTTPException\nfrom pydantic import BaseModel, ConfigDict, Field\nrouter = APIRouter()\n']
for node in ast.parse(text).body:
    if isinstance(node, ast.ClassDef) and node.name == 'MaterialImport' or isinstance(node, ast.FunctionDef) and node.name.startswith('material_'):
        parts.append(segment(text, node).replace('request.app.state.chat.materials', 'request.app.state.automation.materials'))
write('automation/routes.py', '\n\n'.join(parts) + '\n')
text = read('api/routes_operations.py')
text = '\n'.join(line for line in text.split('\n') if not any(value in line for value in ['from genesis.chat.', 'from genesis.api.routes_chat import', 'from genesis.operations.projects import', 'from genesis.prompts.']))
text = text[:text.index("@router.get('/app/chat'")]
write('api/routes_operations.py', text)
text = read('api/routes_projects.py').replace('from genesis.prompts.providers import ProviderError', 'from genesis.automation.service import OperationBusyError')
text = text.replace('request.app.state.chat.delete_project', 'request.app.state.automation.delete_project').replace('except ProviderError as exc:', 'except OperationBusyError as exc:')
write('api/routes_projects.py', text)

text = read('api/app.py')
text = '\n'.join(line for line in text.split('\n') if line not in ['from genesis.api.routes_prompts import router as prompts_router', 'from genesis.prompts.service import PromptService', 'from genesis.prompts.settings import ConnectionStore'])
text = region(text, '    app.state.prompts = PromptService(', '    from genesis.api.routes_upscale import router as upscale_router\n', '''    from genesis.automation.service import AutomationService
    app.state.automation = AutomationService(projects, queue, jobs,
        output_preferences=output_preferences, results=results, video_providers=video_providers)
    from genesis.automation.routes import router as material_router
    app.include_router(material_router)
''')
text = text.replace('queue_router, prompts_router)', 'queue_router)')
text = text.replace('    app.state.chat.operations = operations\n    app.state.chat.workflows = workflows\n    app.state.chat.actions.workflows = workflows\n', '    app.state.automation.actions.workflows = workflows\n')
text = region(text, '    # amer-file-bridge:', '    from genesis.api.routes_h3_result_preview import', '    # External clients use the bounded MCP surface, never the old chat/file bridge.\n')
assert 'ChatService' not in text and 'PromptService' not in text and 'app.state.chat' not in text and 'app.state.prompts' not in text
write('api/app.py', text)

# Pure cancellation remains a compatibility import for protected material helpers.
write('chat/cancellation.py', '"""Compatibility namespace for deterministic material cancellation; no agent runtime."""\nfrom genesis.automation.cancellation import *\n')
removed = []
for folder, keep in [('chat', {'__init__.py', 'cancellation.py'}), ('prompts', set())]:
    for file in sorted((G / folder).rglob('*.py')):
        if file.name in keep: continue
        assert file.resolve().is_relative_to((G / folder).resolve())
        removed.append(str(file.relative_to(ROOT)))
        file.unlink()
for name in ['api/routes_chat.py', 'api/routes_prompts.py', 'operations/vision.py']:
    file = G / name
    if file.exists(): removed.append(str(file.relative_to(ROOT))); file.unlink()
for file in (G / 'automation').glob('*.py'): ast.parse(file.read_text(encoding='utf-8'))
record = {'task': 'TASK-03', 'extracted_before_removal': ['AppActions', 'capabilities', 'photos', 'cancellation'],
          'removed_program_files': removed, 'removed_system_agents': False, 'generation_engine_modified': False}
(ROOT / 'docs/mcp/agent-removal-files.json').write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print(json.dumps({'extracted_pure_helpers': True, 'removed_agent_program_files': len(removed), 'original_apps_untouched': True}))
