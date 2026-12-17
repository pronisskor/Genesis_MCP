"""Retain operation/workflow assertions, replacing removed LLM features with explicit neutral fixtures."""
import ast
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
path=ROOT/'backend/tests/test_operations_core.py'
text=path.read_text(encoding='utf-8')
fixture='''
from types import SimpleNamespace
from pydantic import BaseModel, ConfigDict

class FixtureSettings(BaseModel):
    model_config=ConfigDict(extra='forbid')
    mode:str='agent'
    provider:str='codex'
    model:str

class FixtureConnection(BaseModel):
    provider:str
    model:str

def install_operation_fixture(app):
    """A test-only settings endpoint exercises generic deferred effects, not an LLM."""
    fixture=SimpleNamespace(lock=app.state.automation.transaction_lock,
        configure=lambda body:FixtureConnection(provider=body.provider,model=body.model))
    app.state.operation_fixture=fixture
    @app.put('/prompt/connection',openapi_extra={'defer_during_transaction':True})
    def fixture_configure(body:FixtureSettings):
        from genesis.operations.provider_lock import provider_call
        return provider_call(fixture,lambda:fixture.configure(body))
    return fixture

'''
assert 'def install_operation_fixture' not in text
text=text.replace('class OperationsCoreTests(unittest.TestCase):',fixture+'\nclass OperationsCoreTests(unittest.TestCase):',1)
text=text.replace('        self.app.state.chat.operations = self.operations','        self.app.state.automation.actions.operations = self.operations\n        self.fixture=install_operation_fixture(self.app)',1)
text=text.replace('self.app.state.chat.actions','self.app.state.automation.actions')
text=text.replace('self.app.state.prompts','self.fixture').replace('app.state.prompts','app.state.operation_fixture')
text=text.replace('        from genesis.prompts.contracts import ConnectionPublic','        ConnectionPublic=FixtureConnection')
text=text.replace("app=create_app(Path(ROOT),'owned-restart-test')\n", "app=create_app(Path(ROOT),'owned-restart-test')\nsys.path.insert(0,str(Path(BACKEND)/'tests'))\nfrom test_operations_core import install_operation_fixture\ninstall_operation_fixture(app)\n")
text=text.replace('from genesis.chat.contracts import ChatAction','from genesis.automation.contracts import AppAction').replace('ChatAction(', 'AppAction(').replace('from genesis.chat.capabilities import catalog','from genesis.automation.capabilities import catalog')

def method(name,value):
    global text
    owner=next(n for n in ast.parse(text).body if isinstance(n,ast.ClassDef) and n.name=='OperationsCoreTests')
    node=next(n for n in owner.body if isinstance(n,ast.FunctionDef) and n.name==name)
    lines=text.splitlines(True)
    text=''.join(lines[:node.lineno-1])+value+''.join(lines[node.end_lineno:])

method('test_registered_photo_pixels_are_written_individually_beyond_chat_attachment_limit','''    def test_registered_photo_sources_are_prepared_individually_without_a_model_limit(self):
        from PIL import Image
        import hashlib
        sources=[]
        for index in range(9):
            source=self.root/f'photo-{index}.png';Image.new('RGB',(32,32),(index*20,40,60)).save(source);sources.append(source)
        self.app.state.projects.import_inputs(self.pid,sources)
        for index in range(9):
            receipt=self.operations.execute(self.pid,'media.prepare',{'source_reference':f'input:{index}',
                'instruction':'앞으로 자연스럽게 이동','request':{'duration_seconds':8}},context=self.context('photo-'+str(index)))
            output=receipt['outputs']
            self.assertEqual(output['request']['duration_seconds'],8)
            self.assertEqual(output['source_images'][0]['sha256'],hashlib.sha256(sources[index].read_bytes()).hexdigest())
            self.assertEqual(output['source_images'][0]['width'],32)
            self.assertEqual(output['source_images'][0]['reference'],f'input:{index}')
            self.assertFalse(output['prompt_generated']);self.assertTrue(output['external_agent_required'])
            self.assertNotIn('prompt',output['request'])
            self.assertFalse(hasattr(self.app.state,'prompts'))
''')
method('test_video_motion_numbers_expand_the_same_presets_with_real_pixels_and_duration','''    def test_video_motion_descriptions_preserve_source_and_duration_for_external_writer(self):
        from PIL import Image
        from genesis.automation.motion import PRESETS
        import hashlib
        source=self.root/'preset-source.png';Image.new('RGB',(32,32),'blue').save(source)
        self.app.state.projects.import_input(self.pid,source)
        for number in ['1','2','3']:
            receipt=self.operations.execute(self.pid,'media.prepare',{'kind':'video','source_reference':'input:0',
                'instruction':number,'request':{'duration_seconds':8}},context=self.context('preset-source-'+number))
            self.assertEqual(receipt['outputs']['instruction'],PRESETS[number])
            self.assertEqual(receipt['outputs']['request']['duration_seconds'],8)
            self.assertEqual(receipt['outputs']['source_images'][0]['sha256'],hashlib.sha256(source.read_bytes()).hexdigest())
            self.assertFalse(receipt['outputs']['prompt_generated'])
        free='천천히 오른쪽으로 시선을 돌려줘'
        result=self.operations.execute(self.pid,'media.prepare',{'source_reference':'input:0','instruction':free},context=self.context('free-source'))
        self.assertEqual(result['outputs']['instruction'],free)
        result=self.operations.execute(self.pid,'media.prepare',{'kind':'image','source_reference':'input:0','instruction':'1'},context=self.context('image-number'))
        self.assertEqual(result['outputs']['instruction'],'1')
''')
method('test_authored_prompt_source_is_exact_through_common_operation','''    def test_external_authored_prompt_is_exact_and_legacy_chat_source_is_rejected(self):
        original='  Exact positive\\n\\nDo not normalize this.  '
        self.operations.execute(self.pid,'legacy.set_draft',{'kind':'video',
            'request':{'prompt':original,'negative_prompt':'  negative\\nverbatim  ','duration_seconds':8}},context=self.context('exact'))
        draft=self.app.state.projects.get(self.pid).requests['video']
        self.assertEqual(draft['prompt'],original)
        self.assertEqual(draft['negative_prompt'],'  negative\\nverbatim  ')
        with self.assertRaises(ValueError):
            self.operations.execute(self.pid,'legacy.set_draft',{'kind':'video','prompt_source':{'message_id':'old-chat','block_index':0},
                'request':{'duration_seconds':8}},context=self.context('no-chat-source'))
        self.assertFalse(hasattr(self.app.state,'chat'))
''')
method('test_large_ui_selection_is_paged_without_truncating_actual_members','''    def test_large_ui_selection_is_paged_without_truncating_actual_members(self):
        from genesis.operations.contracts import UIContext
        ids=['reference-'+str(n) for n in range(701)]
        ui=UIContext(revision=1,project_id=self.pid,tab='video',selection={'reference_ids':ids})
        self.assertEqual(len(ui.selection.reference_ids),701)
        context=self.context('selection-page',ui_context=ui.model_dump(mode='json'))
        page=self.operations.execute(self.pid,'ui.selection.read',{'offset':660,'limit':60},context=context)
        self.assertEqual(page['result']['ids'],ids[660:]);self.assertEqual(page['result']['total'],701)
''')
ast.parse(text)
assert 'self.app.state.chat' not in text and 'self.app.state.prompts' not in text
path.write_text(text,encoding='utf-8')
for name in ['test_workflows.py','test_workflow_recovery.py']:
    file=ROOT/'backend/tests'/name
    source=file.read_text(encoding='utf-8').replace('genesis.chat.cancellation','genesis.automation.cancellation')
    file.write_text(source,encoding='utf-8')
print('Neutral operation assertions and explicit test-only deferred fixture updated.')
