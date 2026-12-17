"""Keep document headers out of prompts without rewriting any prompt span."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image
from scope_fixtures import create_app
from genesis.chat.contracts import AgentReply, ChatAction, ChatSend
from genesis.chat.contracts import Conversation, ChatMessage, PromptBlock
from genesis.chat.memory import prepare
from genesis.materials.parser import sections
from genesis.materials import partitions
from genesis.prompts import guides


POSITIVE = """[SHOT] One continuous medium-wide shot.
[SCENE] The same kitchen breakfast scene as the source image, with unchanged lighting.
[ACTION] The man gently sits in the existing chair beside him at the breakfast table with a natural smile. The woman continues handling the existing jam jar with a natural smile, staying beside the table.
[CHARACTER] Preserve the existing man and woman's source identities and clothing. No additional people enter or appear.
[CAMERA] Locked-off camera throughout, keeping the original kitchen, table and window framing and focal length. No zoom in, zoom out, push-in, pull-back or reframing.
[AUDIO] A soft chair movement, quiet jar and tableware sounds, fabric rustle and distant city ambience. No speech, narration or background music."""
HEADER = """**아침 식탁에 앉기**

Source image: C:/Users/Public/example-project/references/2.png

Input mode: image-to-video

Time Range: 00:08-00:16

duration_seconds: 8

comfy_ltx_seconds: 8


"""
DOCUMENT = HEADER + POSITIVE
MANUAL = {'preset': '720p', 'ratio': '9:16', 'ratio_basis': 'video',
          'target_mp': .37, 'source_size_auto': False, 'source_size_explicit': False}


class PromptHeaderParserTests(unittest.TestCase):
    def check_scene(self, text, positive=POSITIVE, negative=''):
        rows, issues = sections(text)
        self.assertEqual(issues, [])
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['number'], '2')
        self.assertEqual(row['positive'], positive)
        self.assertEqual(row['negative'], negative)
        self.assertEqual(row['images'], {'start': '2.png'})
        self.assertEqual(row['settings'], {'duration_seconds': 8.0})
        self.assertEqual(''.join(text[a:b] for a, b in row['spans']['positive']), positive)

    def test_user_standalone_form_and_numbered_form_have_exact_same_prompt(self):
        self.check_scene(DOCUMENT)
        self.check_scene('## 02 Video\n' + DOCUMENT)

    def test_crlf_and_separate_negative_are_preserved(self):
        negative = 'blur, identity drift\nDo not invent a new person.'
        text = ('## 02 Video\n'+DOCUMENT+'\n\n**NEGATIVE PROMPT**\n'+negative).replace('\n', '\r\n')
        self.check_scene(text, POSITIVE.replace('\n', '\r\n'), negative.replace('\n', '\r\n'))

    def test_title_before_explicit_prompt_does_not_become_prompt_content(self):
        text = '## 02 Video\n'+HEADER+'**POSITIVE PROMPT**\n```text\n'+POSITIVE+'\n```\n'
        self.check_scene(text, POSITIVE+'\n')

    def test_literal_metadata_inside_explicit_prompt_is_never_stripped(self):
        body = 'Source image: painted text on a poster\nInput mode: is printed on a screen\nTime Range: spoken words\nDuration: 12\n'+POSITIVE
        text = '## 02 Video\nSource image: 2.png\nduration_seconds: 8\nPositive Prompt\n```text\n'+body+'\n```\n'
        self.check_scene(text, body+'\n')

    def test_literal_metadata_after_shot_stays_in_unfenced_body(self):
        body = POSITIVE+'\nDuration: 12 is written on the existing clock.\nSource image: visible words remain props.'
        self.check_scene('## 02 Video\n'+HEADER+body, body)

    def test_ambiguous_unnumbered_scenes_and_unknown_photo_number_are_not_guessed(self):
        for text in (DOCUMENT+'\n\n'+DOCUMENT.replace('/2.png', '/3.png'),
                     DOCUMENT.replace('/2.png', '/breakfast.png')):
            with self.subTest(text=text[-50:]):
                rows, issues = sections(text)
                self.assertEqual(rows, [])
                self.assertTrue(issues)

    def test_long_history_keeps_original_prompt_pair_without_ai_summarization(self):
        pair = PromptBlock(kind='video', title='원문', text=POSITIVE,
                           negative_prompt='  exact negative\r\nline 2  ')
        value = Conversation(project_id='owned-history', messages=[ChatMessage(
            id='original', turn_id='source', role='assistant', content='설명',
            created_at='fixture', prompt_blocks=[pair])])
        for index in range(40):
            value.messages.append(ChatMessage(id=str(index), turn_id=str(index),
                role='assistant', content='general discussion '*900, created_at='fixture'))
        before = value.model_dump_json()
        calls = []
        transcript = prepare(value, {}, lambda text: calls.append(text) or 'summary')
        self.assertEqual(calls, [])
        self.assertEqual(value.model_dump_json(), before)
        self.assertEqual(value.messages[0].prompt_blocks[0].model_dump(), pair.model_dump())
        self.assertTrue(any(row.get('id') == 'original' for row in transcript))


class PromptInputBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = create_app(self.root/'data', 'owned-input-boundary')
        self.projects = self.app.state.projects
        self.pid = self.projects.create('input only').id
        self.photo = self.root/'2.png'
        Image.new('RGB', (768, 1024), 'blue').save(self.photo)
        self.projects.import_input(self.pid, self.photo)
        self.projects.save_request(self.pid, 'video', {'prompt': 'existing exact positive',
            'negative_prompt': 'existing exact negative', 'duration_seconds': 17,
            'seed': 777, 'resolution': MANUAL})
        self.doc = self.root/'breakfast.md'
        self.doc.write_text(DOCUMENT, encoding='utf-8', newline='')
        self.original = self.doc.read_bytes()
        self.materials = self.app.state.chat.materials
        self.pack = self.materials.import_files(self.pid, [str(self.doc)])[0]
        self.document = self.pack['files'][0]
        self.source = {'material_id': self.pack['id'], 'document_id': self.document['id'], 'number': '2'}
        # A RED guard test must never reach a GPU even if admission is defective.
        def cpu_fixture(*args):
            raise RuntimeError('Owned CPU guard fixture; no GPU calculation')
        self.app.state.jobs.services['video'] = cpu_fixture

    def tearDown(self):
        self.app.state.queue.shutdown()
        self.app.state.jobs.shutdown()
        self.tmp.cleanup()

    def test_material_input_and_list_use_original_body_photo_and_duration_without_generation(self):
        self.app.state.chat.actions.execute(self.pid, ChatAction(name='set_draft', arguments=json.dumps({
            'kind': 'video', 'material_source': self.source})))
        draft = self.projects.get(self.pid).requests['video']
        self.assertEqual(draft['prompt'], POSITIVE)
        self.assertEqual(draft['negative_prompt'], '')
        self.assertEqual(draft['duration_seconds'], 8)
        self.assertEqual(draft['seed'], 777)
        self.assertEqual(draft['resolution'], MANUAL)
        self.assertEqual(Path(draft['start_image_path']).read_bytes(), self.photo.read_bytes())
        self.app.state.chat.actions.execute(self.pid, ChatAction(name='add_material_items', arguments=json.dumps({
            'kind': 'video', 'material_ids': [self.pack['id']], 'numbers': ['2']})))
        item = self.app.state.queue.get(self.pid).items[0]
        self.assertEqual((item.request.prompt, item.request.duration_seconds), (POSITIVE, 8))
        self.assertEqual(item.request.resolution.model_dump(), MANUAL)
        self.assertEqual(self.app.state.jobs.jobs, {})
        self.assertEqual(self.doc.read_bytes(), self.original)

    def test_old_partition_cache_is_rebuilt_while_original_document_is_unchanged(self):
        self.materials.document_index(self.pid, self.pack, self.document)
        cache = self.materials.root(self.pid)/self.pack['id']/'partitions'/self.document['id']/'manifest.json'
        old = json.loads(cache.read_text(encoding='utf-8'))
        old['schema_version'] = 4
        old.pop('manifest_sha256', None)
        old['manifest_sha256'] = hashlib.sha256(partitions.encoded(old).encode()).hexdigest()
        cache.write_text(json.dumps(old), encoding='utf-8')
        row = self.materials.section(self.pid, self.pack['id'], self.document['id'], '2')
        self.assertEqual(row['positive'], POSITIVE)
        self.assertGreater(json.loads(cache.read_text())['schema_version'], 4)
        self.assertEqual(self.doc.read_bytes(), self.original)

    def test_actual_chat_guide_has_complete_bad_and_good_examples_and_material_source(self):
        from genesis.prompts.input_guide import INPUT_GUIDE, EXAMPLE_ACTION
        seen = []
        def runner(cfg, key, guide, transcript, folder, execute):
            seen.append(guide)
            return AgentReply(reply='입력 방식을 확인했습니다.', actions=[])
        self.app.state.chat.runner = runner
        view = self.app.state.chat.send(self.pid, ChatSend(request_id='guide', message='문서 입력 방식을 설명해줘.', generation_kind='video'))
        self.assertEqual(view.conversation.messages[-1].role, 'assistant')
        self.assertEqual(len(seen), 1)
        self.assertIn(INPUT_GUIDE, seen[0])
        self.assertEqual(seen[0].count('PROMPT INPUT BOUNDARY —'), 1)
        self.assertIn('material_source', INPUT_GUIDE)
        self.assertIn(POSITIVE, INPUT_GUIDE)
        self.assertIn(INPUT_GUIDE, guides.APP_ADAPTER)
        self.assertIn(INPUT_GUIDE, guides.PROVIDER_ADAPTER)
        self.assertEqual(EXAMPLE_ACTION['request']['prompt'], POSITIVE)
        self.app.state.chat.actions.execute(self.pid, ChatAction(name='set_draft', arguments=json.dumps(EXAMPLE_ACTION)))
        draft = self.projects.get(self.pid).requests['video']
        self.assertEqual((draft['prompt'], draft['duration_seconds']), (POSITIVE, 8))
        self.assertEqual(Path(draft['start_image_path']).read_bytes(), self.photo.read_bytes())

    def test_verified_prompt_source_preserves_literal_header_words_for_all_destinations(self):
        literal = 'Source image: painted text on a poster\nInput mode: is printed on a screen\nTime Range: spoken words\nDuration: 12\n[SHOT] Hold on the poster.'
        negative = '  exact negative\r\nline 2  '
        self.app.state.chat.runner = lambda *args, **kwargs: AgentReply(reply='원문 프롬프트', actions=[],
            prompt_blocks=[PromptBlock(kind='video', text=literal, negative_prompt=negative)])
        view = self.app.state.chat.send(self.pid, ChatSend(request_id='literal-source',
            message='영상 프롬프트 작성해.', generation_kind='video',
            attachments=[{'reference': 'input:0', 'role': 'start'}]))
        source = view.conversation.messages[-1]
        self.assertEqual(source.role, 'assistant')
        captured = []
        def cpu_request(request, *args):
            captured.append(request)
            raise RuntimeError('Owned CPU request capture; no GPU calculation')
        self.app.state.jobs.services['video'] = cpu_request
        for index, (name, message) in enumerate((('set_draft', '그대로 왼쪽 입력칸에 적용해.'),
                ('add_item', '그대로 목록에 추가해.'), ('generate', '그대로 이 영상 1개 생성해.'))):
            with self.subTest(action=name):
                outcomes = []
                def runner(cfg, key, guide, transcript, folder, execute, **kwargs):
                    outcomes.append(execute(ChatAction(name=name, arguments=json.dumps({'kind': 'video',
                        'prompt_source': {'message_id': source.id, 'block_index': 0}, 'request': {}}))))
                    return AgentReply(reply='원문 적용 결과', actions=[])
                self.app.state.chat.runner = runner
                outcome_view = self.app.state.chat.send(self.pid, ChatSend(request_id='literal-'+str(index), message=message, generation_kind='video'))
                self.assertEqual(len(outcomes), 1, [(m.role, m.content) for m in outcome_view.conversation.messages[-2:]])
                self.assertTrue(outcomes[0]['ok'], outcomes)
                if name == 'set_draft':
                    request = self.projects.get(self.pid).requests['video']
                    self.assertEqual((request['prompt'], request['negative_prompt']), (literal, negative))
                    self.assertEqual(Path(request['start_image_path']).read_bytes(), self.photo.read_bytes())
                elif name == 'add_item':
                    request = self.app.state.queue.get(self.pid).items[-1].request
                    self.assertEqual((request.prompt, request.negative_prompt), (literal, negative))
                else:
                    job = next(iter(self.app.state.jobs.jobs.values()))
                    self.app.state.jobs.wait_terminal(job.id)
                    self.assertEqual((captured[0].prompt, captured[0].negative_prompt), (literal, negative))

    def test_agent_mixed_header_is_rejected_before_draft_queue_or_job_mutation(self):
        for index, (name, message) in enumerate((('set_draft', '왼쪽 입력칸에 이 영상 프롬프트를 적용해.'),
                ('add_item', '이 영상 작업을 목록에 추가해.'), ('generate', '이 영상 1개 생성해.'))):
            with self.subTest(action=name):
                before = self.projects.get(self.pid).model_dump()
                outcomes = []
                def runner(cfg, key, guide, transcript, folder, execute):
                    context = next(row['content'] for row in transcript if row.get('role') == 'context')
                    self.assertIn(name, context['allowed_actions'])
                    outcomes.append(execute(ChatAction(name=name, arguments=json.dumps({'kind': 'video',
                        'request': {'prompt': DOCUMENT, 'start_image_path': 'input:0', 'duration_seconds': 8}}))))
                    return AgentReply(reply='입력 구분을 확인합니다.', actions=[])
                self.app.state.chat.runner = runner
                self.app.state.chat.send(self.pid, ChatSend(request_id='mixed-'+str(index), message=message, generation_kind='video'))
                self.assertEqual(len(outcomes), 1)
                self.assertFalse(outcomes[0]['ok'])
                self.assertIn('본문', json.dumps(outcomes[0], ensure_ascii=False))
                self.assertEqual(self.projects.get(self.pid).model_dump(), before)
                self.assertEqual(self.app.state.queue.get(self.pid).items, [])
                self.assertEqual(self.app.state.jobs.jobs, {})


if __name__ == '__main__':
    unittest.main()
