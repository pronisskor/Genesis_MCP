"""Independent real-service workflow tests; inference is the only media double."""
from pathlib import Path
import json
import hashlib
import os
import subprocess
import sys
import time
from copy import deepcopy
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).absolute().parents[2] / 'scripts/agent-capability-orchestration'))
from worker4_support import OperationAppCase, ROOT, action, objects, continuation_plan, sha


class AgentWorkflowIntegrationTests(OperationAppCase):
    def test_workflow_http_is_registered_and_authenticated(self):
        path = f'/projects/{self.pid}/workflows'
        response = self.get(path)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsInstance(response.json(), list)
        self.assertEqual(self.client.get(path).status_code, 401)

    def test_four_intended_steps_chain_real_media_and_same_request_does_not_repeat(self):
        self.workflows()
        self.install_media_fixture()
        source, original = self.seed_video()
        original_sha = sha(original)
        prompts = ['[CAMERA] Walk forward.', '[CAMERA] Walk forward.',
                   '[CAMERA] Gradually stop.', '[CAMERA] Slowly look around.']
        plan = continuation_plan(source.id, prompts)
        admitted = self.submit_plan(plan)
        finished = self.wait_workflow(admitted['id'], timeout=30)
        self.assertEqual(finished['state'], 'completed', finished)
        replay = self.submit_plan(plan)
        self.assertEqual(replay['id'], admitted['id'])
        results = self.app.state.projects.get(self.pid).results
        self.assertEqual(len(results), 5)
        self.assertEqual([row['request']['prompt'] for row in self.generated_requests], prompts)
        self.assertEqual([row['request']['duration_seconds'] for row in self.generated_requests], [8, 8, 8, 8])
        previous = source.id
        for index, result in enumerate(results[1:], 1):
            metadata = result.metadata['continuation']
            self.assertEqual(metadata['source_result_id'], previous)
            self.assertEqual(metadata['joined_media']['frame_count'], 25 + 192 * index)
            self.assertTrue(metadata['joined_media']['has_audio'])
            previous = result.id
        self.assertEqual(sha(original), original_sha)
        self.assertEqual(sha(source.path), source.sha256)
        self.assertEqual([step['state'] for step in finished['steps']], ['completed'] * 4)

    def test_three_independent_eight_second_branches_keep_the_same_original(self):
        self.workflows()
        self.install_media_fixture()
        source, _ = self.seed_video()
        plan = continuation_plan(source.id, ['forward', 'stop', 'look around'], linked=False)
        done = self.wait_workflow(self.submit_plan(plan)['id'], timeout=30)
        self.assertEqual(done['state'], 'completed', done)
        results = self.app.state.projects.get(self.pid).results
        self.assertEqual([r.metadata['continuation']['source_result_id'] for r in results[1:]], [source.id] * 3)
        self.assertEqual([r.metadata['continuation']['joined_media']['frame_count'] for r in results[1:]], [217] * 3)
        self.assertEqual(sha(source.path), source.sha256)

    def test_inference_failure_prevents_every_later_step_and_preserves_original(self):
        self.workflows()
        self.install_media_fixture(fail=True)
        source, _ = self.seed_video()
        plan = continuation_plan(source.id, ['first', 'must not run'])
        done = self.wait_workflow(self.submit_plan(plan)['id'])
        self.assertEqual(done['state'], 'failed', done)
        self.assertEqual(len(self.generated_requests), 1)
        self.assertEqual(len(self.app.state.projects.get(self.pid).results), 1)
        self.assertEqual(sha(source.path), source.sha256)
        self.assertIsNone(self.app.state.jobs.active_id)

    def test_workflow_cancel_stops_active_media_and_never_admits_the_next_step(self):
        self.workflows()
        self.install_media_fixture(block=True)
        source, _ = self.seed_video()
        admitted = self.submit_plan(continuation_plan(source.id, ['first', 'must not run']))
        try:
            self.assertTrue(self.inference_entered.wait(5), self.workflows().get(self.pid, admitted['id']))
            active_id = self.app.state.jobs.active_id
            response = self.post(f'/projects/{self.pid}/workflows/{admitted["id"]}/cancel', {})
            self.assertEqual(response.status_code, 200, response.text)
            done = self.wait_workflow(admitted['id'])
            self.assertEqual(done['state'], 'cancelled', done)
            terminal = self.app.state.jobs.wait_terminal(active_id)
            self.assertEqual(terminal.state, 'cancelled')
        finally:
            self.inference_release.set()
        self.assertEqual(len(self.generated_requests), 1)
        self.assertEqual(len(self.app.state.projects.get(self.pid).results), 1)
        self.assertEqual(sha(source.path), source.sha256)

    def test_repeated_real_terminal_notifications_do_not_repeat_a_workflow_effect(self):
        self.workflows()
        self.install_media_fixture()
        source, _ = self.seed_video()
        jobs = self.app.state.jobs
        listeners, events = [], []
        subscribe = jobs.subscribe_terminal
        remove_observer = subscribe(lambda event: events.append(deepcopy(event)))
        def observe(callback):
            listeners.append(callback)
            return subscribe(callback)
        try:
            with patch.object(jobs, 'subscribe_terminal', side_effect=observe):
                admitted = self.submit_plan(continuation_plan(source.id, ['same', 'same'], duration=1))
            done = self.wait_workflow(admitted['id'])
            self.assertEqual(done['state'], 'completed', done)
            self.assertTrue(events and listeners)
            for event in events[:]:
                for callback in listeners:
                    callback(deepcopy(event))
                    callback(deepcopy(event))
            time.sleep(.1)
            self.assertEqual(len(self.generated_requests), 2)
            self.assertEqual(len(self.app.state.projects.get(self.pid).results), 3)
            self.assertEqual(self.workflows().get(self.pid, admitted['id'])['state'], 'completed')
        finally:
            remove_observer()

    def test_future_reference_and_cycles_are_rejected_without_any_job(self):
        self.workflows()
        source, _ = self.seed_video()
        valid = continuation_plan(source.id, ['first', 'second'])
        future = json.loads(json.dumps(valid))
        future['steps'][0]['arguments']['source_result_id'] = {'from_step': 's2', 'output': 'results', 'index': 0}
        cycle = json.loads(json.dumps(valid))
        cycle['steps'][0]['depends_on'] = ['s2']
        for index, plan in enumerate((future, cycle)):
            response = self.post(f'/projects/{self.pid}/workflows', {'request_id': f'invalid-{index}', 'plan': plan})
            self.assertIn(response.status_code, {400, 409, 422}, response.text)
        self.assertEqual(self.app.state.jobs.jobs, {})
        self.assertEqual(len(self.app.state.projects.get(self.pid).results), 1)

    def test_numberless_instruction_reaches_real_last_frame_prompt_and_media_service(self):
        operations = self.operations()
        self.install_media_fixture()
        source, _ = self.seed_video()
        authored = '[SHOT] One continuous take.\n[CAMERA] Ease to a natural stop.\n[AUDIO] Natural street sound.'
        calls = []
        def author(cfg, key, guide, text, folder, **kwargs):
            from PIL import Image
            images = kwargs.get('images', [])
            self.assertEqual(len(images), 1, 'The actual last frame must be sent as vision input')
            with Image.open(images[0]['path']) as image:
                self.assertEqual(image.size, (256, 256))
                red, green, blue = image.convert('RGB').getpixel((5, 5))
                self.assertGreater(red, 200)
                self.assertLess(blue, 50)
            calls.append({'text': text, 'image_sha256': sha(images[0]['path'])})
            return json.dumps({'prompt': authored, 'negative_prompt': 'cuts, zoom'}, ensure_ascii=False)
        self.app.state.prompts.invoke = author
        request = {'source_result_id': source.id, 'instruction': '촬영자가 걷는 속도를 줄여 자연스럽게 제자리에 서도록 이어 줘.',
                   'duration_seconds': 8, 'seed': 701}
        receipt = operations.execute(self.pid, 'video.continue', request,
                                     context=self.context('natural-stop'))
        self.assertEqual(receipt['state'], 'accepted', receipt)
        job = self.app.state.jobs.wait_terminal(receipt['submitted_job'])
        self.assertEqual(job.state, 'completed', job.error)
        self.assertEqual(len(calls), 1)
        self.assertIn(request['instruction'], calls[0]['text'])
        generated = self.generated_requests[0]['request']
        self.assertEqual(generated['prompt'], authored)
        self.assertEqual(generated['negative_prompt'], 'cuts, zoom')
        self.assertEqual(generated['duration_seconds'], 8)
        self.assertEqual(generated['seed'], 701)
        result = self.app.state.projects.get(self.pid).results[-1]
        self.assertEqual(result.metadata['continuation']['source_result_id'], source.id)
        self.assertEqual(sha(source.path), source.sha256)

    def restart_probe(self, mode, folder):
        script = ROOT / 'scripts/agent-capability-orchestration/worker4_restart_probe.py'
        result = subprocess.run([sys.executable, '-B', str(script), mode, str(folder)],
                                cwd=ROOT, capture_output=True, text=True, encoding='utf-8', timeout=45,
                                env={**os.environ, 'PYTHONUTF8': '1'},
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        folder.mkdir(exist_ok=True)
        (folder / (mode + '.stdout.log')).write_text(result.stdout, encoding='utf-8')
        (folder / (mode + '.stderr.log')).write_text(result.stderr, encoding='utf-8')
        return result

    def test_new_process_keeps_completed_workflow_results_without_repeating_inference(self):
        self.workflows()
        folder = self.root / 'process-completed'
        first = self.restart_probe('complete', folder)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        completed = json.loads((folder / 'COMPLETED.json').read_text('utf-8'))
        second = self.restart_probe('recover', folder)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        recovered = json.loads((folder / 'RECOVERED.json').read_text('utf-8'))
        self.assertEqual(recovered['workflow']['state'], 'completed', recovered)
        self.assertEqual(recovered['result_ids'], completed['result_ids'])
        self.assertEqual(recovered['inference_calls'], 1)
        self.assertTrue(recovered['original_unchanged'] and recovered['source_unchanged'])
        baseline = recovered['job_event_baseline']
        self.assertTrue(baseline['baseline'])
        completed_job = recovered['workflow']['steps'][0]['job_id']
        self.assertIn(completed_job, [event['id'] for event in baseline['events']])

    def test_process_loss_after_actual_publish_never_reexecutes_the_saved_effect(self):
        self.workflows()
        folder = self.root / 'process-publication-cut'
        first = self.restart_probe('crash_after_publish', folder)
        self.assertEqual(first.returncode, 23, first.stdout + first.stderr)
        saved = json.loads((folder / 'CRASH_SAVED.json').read_text('utf-8'))
        second = self.restart_probe('recover', folder)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        recovered = json.loads((folder / 'RECOVERED.json').read_text('utf-8'))
        self.assertIn(recovered['workflow']['state'], {'completed', 'interrupted'}, recovered)
        self.assertEqual(len(recovered['result_ids']), 2)
        self.assertTrue(set(saved['result_ids']).issubset(recovered['result_ids']))
        self.assertEqual(recovered['inference_calls'], 1, 'A committed result must not be generated again')
        self.assertTrue(recovered['original_unchanged'] and recovered['source_unchanged'])

    def test_home_natural_language_creates_and_opens_a_real_project_via_the_tool_loop(self):
        self.operations()
        def open_created(events):
            created = next(row for event in events if event.get('role') == 'tool'
                           for row in objects(event['content']) if row.get('name') == '산책 작업' and row.get('id'))
            return {'actions': [action('execute_operation', {'operation_id': 'projects.open',
                'arguments': {'project_id': created['id']}, 'invocation_id': 'open-created'})]}
        self.install_scripted_agent([
            {'actions': [action('discover_operations', {'query': 'projects', 'limit': 100}),
                         action('execute_operation', {'operation_id': 'projects.create',
                             'arguments': {'name': '산책 작업'}, 'invocation_id': 'create-project'})]},
            open_created, {'reply': '프로젝트를 만들고 열기를 요청했습니다.'}],
            operations=['projects.create', 'projects.open'])
        response = self.post('/app/chat', {'request_id': 'home-natural', 'message': '산책 작업 프로젝트를 하나 마련하고 바로 열어 줘.',
            'ui_context': {'revision': 1, 'project_id': None, 'tab': 'home', 'selection': {}}})
        self.assertEqual(response.status_code, 200, response.text)
        created = next((p for p in self.app.state.projects.list() if p.name == '산책 작업'), None)
        self.assertIsNotNone(created, response.text)
        commands = self.operations().desktop.claim('worker4-screen')
        self.assertEqual([c['operation_id'] for c in commands], ['projects.open'])
        self.assertEqual(commands[0]['arguments']['project_id'], created.id)
        self.assertNotIn('app-agent-workspace', [p.id for p in self.app.state.projects.list()])
        self.assertEqual(self.app.state.jobs.jobs, {})

    def test_selected_video_question_cannot_execute_a_model_proposed_generation(self):
        self.operations()
        source, _ = self.seed_video()
        self.install_scripted_agent([
            {'actions': [action('execute_operation', {'operation_id': 'video.continue',
                'arguments': {'source_result_id': source.id, 'instruction': '계속 걸어가', 'duration_seconds': 8},
                'invocation_id': 'unrequested'})]}, {'reply': '선택한 영상의 이어 만들기 기능을 설명합니다.'}],
            tasks=['app'])
        response = self.post(f'/projects/{self.pid}/chat', {'request_id': 'selected-question',
            'message': '선택한 영상은 어떻게 이어서 만들 수 있어?', 'generation_kind': 'video',
            'ui_context': {'revision': 1, 'project_id': self.pid, 'tab': 'video', 'selection': {'result_id': source.id}}})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.app.state.jobs.jobs, {})
        self.assertEqual(len(self.app.state.projects.get(self.pid).results), 1)
        failed = [m for m in response.json()['conversation']['messages'] if m.get('action') == 'execute_operation']
        self.assertTrue(failed)
        self.assertTrue(all(m.get('ok') is False for m in failed))

    def test_filename_request_overrides_other_selected_video_through_discovery_and_execution(self):
        self.operations()
        self.install_media_fixture()
        source, _ = self.seed_video('named-original')
        selected, _ = self.seed_video('different-selected')
        filename = Path(source.path).name
        def choose_named(events):
            rows = [row for event in events if event.get('role') == 'tool' for row in objects(event['content'])
                    if isinstance(row.get('path'), str) and Path(row['path']).name == filename and row.get('id')]
            rows = list({row['id']: row for row in rows}.values())
            self.assertEqual(len(rows), 1)
            return {'actions': [action('execute_operation', {'operation_id': 'video.continue',
                'arguments': {'source_result_id': rows[0]['id'], 'prompt': '[CAMERA] Exact supplied original prompt.',
                              'negative_prompt': 'cuts', 'duration_seconds': 8}, 'invocation_id': 'named-continue'})]}
        self.install_scripted_agent([
            {'actions': [action('execute_operation', {'operation_id': 'results.list', 'arguments': {}, 'invocation_id': 'list-results'})]},
            choose_named, {'reply': '지정한 영상의 이어 만들기를 접수했습니다.'}],
            operations=['results.list', 'video.continue'])
        response = self.post(f'/projects/{self.pid}/chat', {'request_id': 'named-video',
            'message': f'{filename}을 원본으로 이 프롬프트 그대로 8초 이어 줘: [CAMERA] Exact supplied original prompt.',
            'generation_kind': 'video', 'ui_context': {'revision': 1, 'project_id': self.pid,
                'tab': 'video', 'selection': {'result_id': selected.id}}})
        self.assertEqual(response.status_code, 200, response.text)
        receipts = [row for m in response.json()['conversation']['messages'] if m.get('action') == 'execute_operation'
                    for row in objects(json.loads(m['content'])) if row.get('submitted_job')]
        self.assertTrue(receipts, response.text)
        job = self.app.state.jobs.wait_terminal(receipts[-1]['submitted_job'])
        self.assertEqual(job.state, 'completed', job.error)
        result = self.app.state.projects.get(self.pid).results[-1]
        self.assertEqual(result.metadata['continuation']['source_result_id'], source.id)
        self.assertEqual(self.generated_requests[0]['request']['prompt'], '[CAMERA] Exact supplied original prompt.')
        self.assertEqual(sha(source.path), source.sha256)
        self.assertEqual(sha(selected.path), selected.sha256)

    def test_home_workflow_creates_project_then_imports_and_generates_in_that_new_target(self):
        self.workflows()
        self.install_media_fixture()
        from PIL import Image
        photo = self.root / 'owned-home-photo.png'
        Image.new('RGB', (256, 256), 'green').save(photo)
        original_sha = sha(photo)
        new_project = {'from_step': 'new', 'output': 'id'}
        plan = {'steps': [
            {'id': 'new', 'operation': 'projects.create', 'arguments': {'name': '홈에서 이어지는 작업'}, 'depends_on': []},
            {'id': 'photo', 'project_id': new_project, 'operation': 'inputs.import',
             'arguments': {'path': str(photo)}, 'depends_on': ['new']},
            {'id': 'video', 'project_id': new_project, 'operation': 'video.generate',
             'arguments': {'prompt': '[SHOT] Original supplied prompt.', 'negative_prompt': 'cuts',
                           'duration_seconds': 1, 'start_image_path': 'input:0'}, 'depends_on': ['photo']},
        ]}
        self.install_scripted_agent([
            {'actions': [action('submit_workflow', {'plan': plan})]}, {'reply': '새 프로젝트의 사진 입력과 영상 생성을 접수했습니다.'}],
            operations=['projects.create', 'inputs.import', 'video.generate'])
        response = self.post('/app/chat', {'request_id': 'home-target-chain',
            'message': f'새 프로젝트를 마련하고 {photo} 사진을 넣은 다음 이 원문으로 영상까지 만들어 줘.',
            'ui_context': {'revision': 1, 'project_id': None, 'tab': 'home', 'selection': {}}})
        self.assertEqual(response.status_code, 200, response.text)
        pending = self.app.state.workflows.list('app-agent-workspace')
        self.assertEqual(len(pending), 1, response.text)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            done = self.workflows().get('app-agent-workspace', pending[0]['id'])
            if done['state'] in {'completed', 'failed', 'cancelled', 'interrupted'}:
                break
            time.sleep(.02)
        self.assertEqual(done['state'], 'completed', done)
        project = next(p for p in self.app.state.projects.list() if p.name == '홈에서 이어지는 작업')
        self.assertEqual(len(project.inputs), 1)
        self.assertEqual(len(project.results), 1)
        self.assertEqual(self.generated_requests[0]['request']['project_id'], project.id)
        self.assertEqual(self.generated_requests[0]['start_sha256'], original_sha)
        self.assertEqual(sha(photo), original_sha)
        self.assertEqual(self.app.state.projects.get('app-agent-workspace').results, [])

    def test_cancel_workflow_can_run_while_an_earlier_generation_workflow_waits_for_gpu(self):
        self.workflows().start()
        self.install_media_fixture(block=True)
        source, _ = self.seed_video()
        started = self.operations().execute(self.pid, 'video.continue',
            {'source_result_id': source.id, 'prompt': 'active', 'duration_seconds': 1}, context=self.context('active-direct'))
        self.assertTrue(self.inference_entered.wait(5))
        waiting = self.submit_plan(continuation_plan(source.id, ['waiting'], duration=1), request_id='waiting-gpu')
        control = {'steps': [
            {'id': 'cancel', 'operation': 'jobs.cancel', 'arguments': {'job_id': started['submitted_job']}, 'depends_on': []},
            {'id': 'settings', 'operation': 'preferences.set', 'arguments': {'patch': {'theme': 'dark'}}, 'depends_on': ['cancel']},
        ]}
        try:
            cancelling = self.submit_plan(control, request_id='cancel-then-settings')
            ready = self.wait_workflow(cancelling['id'], states=('awaiting_desktop', 'failed'), timeout=5)
            self.assertEqual(ready['state'], 'awaiting_desktop', ready)
            self.assertEqual(self.app.state.jobs.get(started['submitted_job']).state, 'cancelled')
            self.workflows().cancel(self.pid, waiting['id'])
            commands = self.operations().desktop.claim('worker4-screen')
            self.assertEqual([c['operation_id'] for c in commands], ['preferences.set'])
        finally:
            self.inference_release.set()
            self.workflows().cancel(self.pid, waiting['id'])

    def test_cancelling_desktop_wait_prevents_the_pending_command_from_being_claimed(self):
        self.workflows()
        plan = {'steps': [{'id': 'settings', 'operation': 'preferences.set',
                           'arguments': {'patch': {'theme': 'dark'}}, 'depends_on': []}]}
        admitted = self.submit_plan(plan)
        waiting = self.wait_workflow(admitted['id'], states=('awaiting_desktop', 'failed'))
        self.assertEqual(waiting['state'], 'awaiting_desktop', waiting)
        self.workflows().cancel(self.pid, admitted['id'])
        self.assertEqual(self.operations().desktop.claim('worker4-screen'), [])
        done = self.workflows().get(self.pid, admitted['id'])
        self.assertEqual(done['state'], 'cancelled')

    def test_folder_all_44_photos_are_paged_seen_as_pixels_and_bound_to_generation(self):
        self.workflows()
        self.install_media_fixture()
        folder, sources = self.seed_reference_folder(44)
        from PIL import Image
        pixels = {}
        expected_hashes = []
        for number, source in enumerate(sources, 1):
            with Image.open(source) as image:
                pixels[image.convert('RGB').getpixel((5, 5))] = number
            expected_hashes.append(sha(source))
        visions = []
        def author(cfg, key, guide, text, temporary, **kwargs):
            images = kwargs.get('images', [])
            self.assertEqual(len(images), 1, 'Every production photo needs actual vision pixels')
            with Image.open(images[0]['path']) as image:
                rgb = image.convert('RGB')
                number = pixels[rgb.getpixel((5, 5))]
                pixel_sha = hashlib.sha256(rgb.tobytes()).hexdigest()
            visions.append({'number': number, 'pixel_sha256': pixel_sha})
            return json.dumps({'prompt': f'[SCENE] Actual owned photo {number}.\n[CAMERA] Slow natural advance.',
                               'negative_prompt': 'cuts, invented scenery'})
        self.app.state.prompts.invoke = author
        def build_all(events):
            rows = {row['id']: row for event in events if event.get('role') == 'tool'
                    for row in objects(event['content']) if str(row.get('id', '')).startswith('ref-')
                    and str(row.get('name', '')).startswith('S')}
            self.assertEqual(len(rows), 44, 'The model must receive both real reference pages')
            by_name = {row['name']: row for row in rows.values()}
            steps = []
            for number in range(1, 45):
                row = by_name[f'S{number:02}.png']
                steps.append({'id': f'photo{number}', 'operation': 'generation.from_instruction',
                    'arguments': {'kind': 'video', 'source_reference': row['id'],
                        'instruction': '이 사진의 실제 풍경을 유지하며 천천히 전진하는 영상으로 처리해.',
                        'request': {'duration_seconds': 8, 'seed': number + 1000}},
                    'depends_on': [f'photo{number - 1}'] if number > 1 else []})
            return {'actions': [action('submit_workflow', {'plan': {'steps': steps}})]}
        self.install_scripted_agent([
            {'actions': [action('execute_operation', {'operation_id': 'references.list',
                'arguments': {'folder_id': folder.id, 'offset': 0, 'limit': 24}, 'invocation_id': 'first-page'})]},
            {'actions': [action('execute_operation', {'operation_id': 'references.list',
                'arguments': {'folder_id': folder.id, 'offset': 24, 'limit': 24}, 'invocation_id': 'second-page'})]},
            build_all, {'reply': '폴더 전체 사진의 순차 생성을 접수했습니다.'}],
            operations=['references.list', 'generation.from_instruction'])
        message = {'request_id': 'all-folder-photos', 'message': '이 폴더의 사진 전부를 이름 순서로 한 장씩 8초 영상으로 처리해 줘.',
            'generation_kind': 'video', 'ui_context': {'revision': 1, 'project_id': self.pid, 'tab': 'video',
                'selection': {'reference_folder_id': folder.id}}}
        response = self.post(f'/projects/{self.pid}/chat', message)
        self.assertEqual(response.status_code, 200, response.text)
        pending = self.workflows().list(self.pid)
        self.assertEqual(len(pending), 1, response.text)
        done = self.wait_workflow(pending[0]['id'], timeout=90)
        self.assertEqual(done['state'], 'completed', done)
        self.assertEqual([row['number'] for row in visions], list(range(1, 45)))
        self.assertEqual([row['start_sha256'] for row in self.generated_requests], expected_hashes)
        self.assertEqual([row['request']['duration_seconds'] for row in self.generated_requests], [8] * 44)
        self.assertEqual([row['request']['prompt'] for row in self.generated_requests],
                         [f'[SCENE] Actual owned photo {n}.\n[CAMERA] Slow natural advance.' for n in range(1, 45)])
        self.assertEqual(len(self.app.state.projects.get(self.pid).results), 44)
        self.assertEqual([sha(source) for source in sources], expected_hashes)
        for number, step in enumerate(done['steps']):
            receipt = self.operations().get_receipt(self.pid, step['invocation_id'])
            self.assertEqual(receipt['outputs']['source_images'][0]['sha256'], expected_hashes[number])
        self.case_facts.update(vision=visions, original_photo_sha256=expected_hashes,
                               source_hashes_match=True, photos=44, completed_results=44)
        self.assertEqual(len(self.model_requests), 4, 'Completion must not poll or reinvoke the model')
        replay = self.post(f'/projects/{self.pid}/chat', message)
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(len(self.workflows().list(self.pid)), 1)
        self.assertEqual(len(self.generated_requests), 44)

    def test_cancel_during_vision_writing_interrupts_provider_and_admits_no_media_step(self):
        self.workflows()
        from PIL import Image
        from genesis.chat.cancellation import current_token
        import threading
        source, _ = self.seed_video()
        entered = threading.Event()
        release = threading.Event()
        tokens = []
        def waiting_author(*args, **kwargs):
            tokens.append(current_token.get())
            entered.set()
            release.wait(10)
            return json.dumps({'prompt': '[SHOT] Must never be submitted.', 'negative_prompt': 'cuts'})
        self.app.state.prompts.invoke = waiting_author
        plan = {'steps': [
            {'id': 'vision', 'operation': 'video.continue', 'arguments': {
                'source_result_id': source.id, 'instruction': '자연스럽게 전진', 'duration_seconds': 8}, 'depends_on': []},
            {'id': 'later', 'operation': 'app.about', 'arguments': {}, 'depends_on': ['vision']},
        ]}
        admitted = self.submit_plan(plan)
        try:
            self.assertTrue(entered.wait(5))
            self.workflows().cancel(self.pid, admitted['id'])
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and (not tokens or tokens[0] is None or not tokens[0].cancelled.is_set()):
                time.sleep(.01)
            self.assertTrue(tokens and tokens[0] is not None, 'Workflow vision must install a cancellable provider token')
            self.assertTrue(tokens[0].cancelled.is_set(), 'Workflow cancel must reach the active provider token')
        finally:
            release.set()
        time.sleep(.1)
        self.assertEqual(self.app.state.jobs.jobs, {})
        self.assertEqual(self.operations().desktop.claim('worker4-screen'), [])
        self.assertEqual(sha(source.path), source.sha256)

    def test_free_text_after_completion_request_submits_three_linked_eight_second_steps(self):
        self.workflows()
        self.install_media_fixture()
        source, _ = self.seed_video()
        movements = ['촬영자가 현재 방향으로 자연스럽게 전진', '걷는 속도를 서서히 줄여 제자리에 정지', '현재 위치에서 자연스럽게 주변을 둘러보기']
        author_calls = []
        def author(cfg, key, guide, text, temporary, **kwargs):
            from PIL import Image
            images = kwargs.get('images', [])
            self.assertEqual(len(images), 1)
            with Image.open(images[0]['path']) as image:
                red, green, blue = image.convert('RGB').getpixel((5, 5))
            if not author_calls:
                self.assertGreater(red, 200)
            else:
                self.assertGreater(blue, 200)
            payload = json.loads(text)
            author_calls.append(payload['instruction'])
            return json.dumps({'prompt': '[CAMERA] ' + payload['instruction'], 'negative_prompt': 'cuts, jumps'}, ensure_ascii=False)
        self.app.state.prompts.invoke = author
        def plan_reply(events):
            context = next(e['content'] for e in reversed(events) if e.get('role') == 'context')
            self.assertEqual(context['ui_context']['selection']['result_id'], source.id)
            steps = []
            for index, instruction in enumerate(movements, 1):
                steps.append({'id': f'motion{index}', 'operation': 'video.continue',
                    'arguments': {'source_result_id': source.id if index == 1 else {'from_step': f'motion{index - 1}', 'output': 'results', 'index': 0},
                                  'instruction': instruction, 'duration_seconds': 8},
                    'depends_on': [f'motion{index - 1}'] if index > 1 else []})
            return {'actions': [action('submit_workflow', {'plan': {'steps': steps}})]}
        self.install_scripted_agent([plan_reply, {'reply': '세 구간을 순서대로 이어 만들도록 접수했습니다.'}], operations=['video.continue'])
        response = self.post(f'/projects/{self.pid}/chat', {'request_id': 'free-text-sequence',
            'message': '선택한 클립에 전진, 서서히 멈춤, 주변 둘러보기를 차례로 덧붙여 줘. 각 구간은 8초, 앞 구간이 끝나면 다음 구간으로 이어 줘.',
            'generation_kind': 'video', 'ui_context': {'revision': 1, 'project_id': self.pid,
                'tab': 'video', 'selection': {'result_id': source.id}}})
        self.assertEqual(response.status_code, 200, response.text)
        values = self.workflows().list(self.pid)
        self.assertEqual(len(values), 1, response.text)
        done = self.wait_workflow(values[0]['id'], timeout=30)
        self.assertEqual(done['state'], 'completed', done)
        self.assertEqual(author_calls, movements)
        self.assertEqual([row['request']['duration_seconds'] for row in self.generated_requests], [8, 8, 8])
        results = self.app.state.projects.get(self.pid).results
        self.assertEqual(len(results), 4)
        self.assertEqual(results[-1].metadata['continuation']['joined_media']['frame_count'], 601)
        self.assertEqual(len(self.model_requests), 2)
        self.assertEqual(sha(source.path), source.sha256)

    def test_queue_completion_outputs_feed_the_next_operation_under_the_same_gpu_owner(self):
        self.workflows()
        self.install_media_fixture()
        from genesis.contracts.queue import QueueEntryInput
        for prompt in ('queued first', 'queued second'):
            self.app.state.queue.add(self.pid, QueueEntryInput(kind='video', request={
                'project_id': self.pid, 'prompt': prompt, 'duration_seconds': 1}))
        plan = {'steps': [
            {'id': 'queue', 'operation': 'queue.start', 'arguments': {}, 'depends_on': []},
            {'id': 'continue', 'operation': 'video.continue', 'arguments': {
                'source_result_id': {'from_step': 'queue', 'output': 'results', 'index': 1},
                'prompt': 'continue second queued result', 'duration_seconds': 1}, 'depends_on': ['queue']},
        ]}
        done = self.wait_workflow(self.submit_plan(plan)['id'], timeout=30)
        self.assertEqual(done['state'], 'completed', done)
        queue = self.app.state.queue.get(self.pid)
        self.assertEqual([item.state for item in queue.items], ['completed', 'completed'])
        results = self.app.state.projects.get(self.pid).results
        self.assertEqual(len(results), 3)
        self.assertEqual(results[-1].metadata['continuation']['source_result_id'], queue.items[1].output_ids[0])
        self.assertEqual([row['request']['prompt'] for row in self.generated_requests],
                         ['queued first', 'queued second', 'continue second queued result'])
        self.assertIsNone(self.app.state.jobs.sequence_id)

    def test_deferred_backend_delete_uses_its_actual_completion_without_a_gui_command(self):
        from genesis.operations.projects import APP_AGENT_PROJECT_ID
        import time
        workflows, operations = self.workflows(), self.operations()
        context = self.context('deferred-delete')
        authorization = {**context['authorization'], 'operations': ['projects.delete', 'projects.list']}
        plan = {'steps': [
            {'id': 'delete', 'operation': 'projects.delete', 'project_id': self.pid, 'arguments': {}, 'depends_on': []},
            {'id': 'list', 'operation': 'projects.list', 'arguments': {}, 'depends_on': ['delete']},
        ]}
        lock = self.app.state.prompts.lock
        actual_events = []
        unsubscribe = operations.desktop.subscribe_terminal(lambda receipt: actual_events.append(receipt))
        self.addCleanup(unsubscribe)
        self.assertTrue(lock.acquire(blocking=False))
        flow = None
        waiting = None
        try:
            flow = workflows.submit(APP_AGENT_PROJECT_ID, plan, request_id='backend-deferred-workflow',
                authorization=authorization, ui_context=context['ui_context'])
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                waiting = workflows.get(APP_AGENT_PROJECT_ID, flow['id'])
                if waiting['steps'][0].get('result'):
                    break
                time.sleep(.01)
            self.case_facts['deferred_before_unlock'] = waiting
            self.case_facts['desktop_commands_during_backend_wait'] = list(operations.desktop.commands.values())
            self.assertEqual(operations.desktop.claim('owned-renderer-before-unlock'), [],
                             'A backend-owned deferred operation must never be delivered to a GUI consumer')
            self.assertTrue(waiting['steps'][0].get('result'), waiting)
            self.assertTrue(self.app.state.projects.directory(self.pid).exists(), 'The held conversation lock must delay deletion')
        finally:
            lock.release()
            operations.flush_deferred()
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            done = workflows.get(APP_AGENT_PROJECT_ID, flow['id'])
            if done['state'] in {'completed', 'failed', 'cancelled', 'interrupted'}:
                break
            time.sleep(.01)
        self.case_facts['deferred_after_unlock'] = done
        self.assertEqual(done['state'], 'completed', done)
        self.assertEqual([step['state'] for step in done['steps']], ['completed', 'completed'])
        self.assertFalse(self.app.state.projects.directory(self.pid).exists())
        self.assertEqual(operations.desktop.claim('owned-renderer'), [])
        self.case_facts['actual_backend_completion_events'] = actual_events
        completed = [event for event in actual_events if event['invocation_id'] == waiting['steps'][0]['result']['invocation_id']]
        self.assertEqual(len(completed), 1, actual_events)
        self.assertEqual(completed[0]['state'], 'completed')
        self.assertEqual(completed[0]['operation_id'], 'projects.delete')
        self.assertEqual(completed[0]['result'], {'deleted': True, 'project_id': self.pid})

    def test_cancelled_deferred_backend_delete_never_runs_after_unlock(self):
        from genesis.operations.projects import APP_AGENT_PROJECT_ID
        workflows, operations = self.workflows(), self.operations()
        context = self.context('cancel-deferred-delete')
        plan = {'steps': [
            {'id': 'delete', 'operation': 'projects.delete', 'project_id': self.pid, 'arguments': {}, 'depends_on': []},
            {'id': 'list', 'operation': 'projects.list', 'arguments': {}, 'depends_on': ['delete']},
        ]}
        lock = self.app.state.prompts.lock
        self.assertTrue(lock.acquire(blocking=False))
        try:
            flow = workflows.submit(APP_AGENT_PROJECT_ID, plan, request_id='cancel-deferred-backend',
                authorization={**context['authorization'], 'operations': ['projects.delete', 'projects.list']},
                ui_context=context['ui_context'])
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                waiting = workflows.get(APP_AGENT_PROJECT_ID, flow['id'])
                if waiting['steps'][0].get('result'):
                    break
                time.sleep(.01)
            self.assertTrue(waiting['steps'][0].get('result'), waiting)
            self.assertEqual(operations.desktop.claim('renderer-before-cancel'), [])
            workflows.cancel(APP_AGENT_PROJECT_ID, flow['id'])
        finally:
            lock.release()
            operations.flush_deferred()
        receipt = operations.get_receipt(self.pid, waiting['steps'][0]['result']['invocation_id'])
        self.assertEqual(receipt['state'], 'cancelled', receipt)
        self.assertTrue(self.app.state.projects.directory(self.pid).exists())
        done = workflows.get(APP_AGENT_PROJECT_ID, flow['id'])
        self.case_facts['cancelled_deferred_workflow'] = done
        self.assertEqual(done['state'], 'cancelled')
        self.assertNotEqual(done['steps'][1]['state'], 'completed')
        self.assertEqual(operations.desktop.claim('renderer-after-cancel'), [])

    def test_new_process_does_not_replay_an_unconfirmed_deferred_backend_delete(self):
        operations = self.operations()
        context = self.context('restart-deferred-delete')
        context['authorization'] = {**context['authorization'], 'operations': ['projects.delete']}
        lock = self.app.state.prompts.lock
        self.assertTrue(lock.acquire(blocking=False))
        try:
            receipt = operations.execute(self.pid, 'projects.delete', {}, context=context)
            self.assertEqual(receipt['state'], 'waiting_user', receipt)
            self.assertEqual(operations.desktop.claim('old-renderer'), [])
            (self.root / 'DEFERRED_INPUT.json').write_text(json.dumps({
                'project_id': self.pid, 'invocation_id': receipt['invocation_id']}), encoding='utf-8')
            child = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/agent-capability-orchestration/worker4_deferred_probe.py'), str(self.root)],
                cwd=ROOT, capture_output=True, text=True, encoding='utf-8', timeout=20,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            self.assertEqual(child.returncode, 0, (child.stdout or '') + (child.stderr or ''))
            recovered = json.loads((self.root / 'DEFERRED_RECOVERED.json').read_text('utf-8'))
            self.case_facts['deferred_fresh_process'] = recovered
            self.assertEqual(recovered['receipt']['state'], 'interrupted', recovered)
            self.assertTrue(recovered['project_unchanged'])
            self.assertEqual(recovered['gui_claim'], [])
            self.assertTrue(self.app.state.projects.directory(self.pid).exists())
        finally:
            # This original process is the simulated dead owner. Never flush it.
            operations.deferred.clear()
            lock.release()

    def _paused_resume_fixture(self, steps, request_id):
        from genesis.workflows.contracts import validate_plan
        context = self.context(request_id)
        authorization = {**context['authorization'], 'operations': [step['operation'] for step in steps]}
        old_ui = {**context['ui_context'], 'revision': 9}
        value, _ = self.workflows().store.create(self.pid, validate_plan({'steps': steps}),
            request_id=request_id, authorization=authorization, ui_context=old_ui)
        value['state'] = 'interrupted'
        self.workflows().store.save(value)
        return value

    def _resume_ui(self, revision=11, project_id=None):
        return {'revision': revision, 'project_id': project_id or self.pid, 'tab': 'video', 'selection': {}}

    def _deliver_resume_command(self, flow, ui_context, expected_effects):
        rows = self.operations().desktop.claim('worker4-resume-screen')
        command_id = next(step['desktop_command_id'] for step in flow['steps'] if step['state'] == 'awaiting_desktop')
        command = next(row for row in rows if row['command_id'] == command_id)
        response = self.get('/desktop-commands/' + command_id, params={'consumer_id': 'worker4-resume-screen'})
        self.assertEqual(response.status_code, 200, response.text)
        consumer = subprocess.run(['node', str(ROOT / 'scripts/agent-capability-orchestration/worker4_status_consumer.mjs')],
            input=json.dumps({'deliveries': [command], 'status': response.json(), 'consumer_id': 'worker4-resume-screen',
                              'ui_context': ui_context}), cwd=ROOT, text=True, encoding='utf-8', capture_output=True,
            timeout=10, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertEqual(consumer.returncode, 0, consumer.stdout + consumer.stderr)
        facts = json.loads(consumer.stdout)
        self.case_facts.setdefault('resume_dispatches', []).append({'command': command, 'facts': facts})
        self.assertEqual(facts['effects'], expected_effects, facts)
        for receipt in facts['receipts']:
            ack = self.post('/desktop-commands/' + receipt['id'] + '/receipt',
                {key: value for key, value in receipt.items() if key != 'id'})
            self.assertEqual(ack.status_code, 200, ack.text)
        return command

    def test_explicit_host_resume_refreshes_followup_without_repeating_saved_video(self):
        self.install_media_fixture()
        source, original = self.seed_video()
        before_hash = sha(original)
        steps = continuation_plan(source.id, ['[CAMERA] Preserve the requested motion.'], duration=1)['steps']
        steps.append({'id': 'scroll', 'operation': 'ui.chat_scroll', 'arguments': {'target': 'bottom'}, 'depends_on': ['s1']})
        paused = self._paused_resume_fixture(steps, 'explicit-host-resume')
        response = self.post(f'/projects/{self.pid}/workflows/{paused["id"]}/resume', {})
        self.assertEqual(response.status_code, 200, response.text)
        waiting = self.wait_workflow(paused['id'], states=('awaiting_desktop', 'failed'), timeout=20)
        self.assertEqual(waiting['state'], 'awaiting_desktop', waiting)
        completed_step = deepcopy(waiting['steps'][0])
        old_command = self._deliver_resume_command(waiting, self._resume_ui(), expected_effects=0)
        failed = self.wait_workflow(paused['id'])
        self.assertEqual(failed['state'], 'failed', failed)
        self.assertEqual(old_command['expected_ui_revision'], 9)
        immutable_old_command = self.operations().desktop.get(old_command['command_id'])
        before = self.workflows().store.get(self.pid, paused['id'])
        response = self.post(f'/projects/{self.pid}/workflows/{paused["id"]}/resume', {'ui_context': self._resume_ui()})
        self.assertEqual(response.status_code, 200, response.text)
        resumed = self.wait_workflow(paused['id'], states=('awaiting_desktop', 'failed'), timeout=10)
        self.assertEqual(resumed['state'], 'awaiting_desktop', resumed)
        new_command = self._deliver_resume_command(resumed, self._resume_ui(), expected_effects=1)
        self.assertEqual(new_command['expected_ui_revision'], 11)
        self.assertNotEqual(new_command['command_id'], old_command['command_id'])
        done = self.wait_workflow(paused['id'])
        self.assertEqual(done['state'], 'completed', done)
        self.assertEqual(done['steps'][0], completed_step, 'A completed job/output must not be resubmitted on UI resume')
        self.assertEqual(self.operations().desktop.get(old_command['command_id']), immutable_old_command)
        after = self.workflows().store.get(self.pid, paused['id'])
        self.assertEqual(after['_authorization'], before['_authorization'])
        self.assertEqual(after['steps'][0]['target_project_id'], self.pid)
        self.assertEqual(len(self.generated_requests), 1)
        self.assertEqual(len(self.app.state.projects.get(self.pid).results), 2)
        self.assertEqual(sha(original), before_hash)
        response = self.post(f'/projects/{self.pid}/workflows/{paused["id"]}/resume', {'ui_context': self._resume_ui(22)})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.workflows().store.get(self.pid, paused['id']), after, 'Completed workflows are immutable on resume')

    def test_resume_route_prioritizes_trusted_request_state_over_http_body_context(self):
        paused = self._paused_resume_fixture([{'id': 'scroll', 'operation': 'ui.chat_scroll',
            'arguments': {'target': 'bottom'}, 'depends_on': []}], 'trusted-host-priority')
        @self.app.middleware('http')
        async def trusted_host_context(request, call_next):
            if request.url.path.endswith('/resume'):
                request.state.operation_ui_context = self._resume_ui(11)
            return await call_next(request)
        response = self.post(f'/projects/{self.pid}/workflows/{paused["id"]}/resume', {'ui_context': self._resume_ui(99)})
        self.assertEqual(response.status_code, 200, response.text)
        waiting = self.wait_workflow(paused['id'], states=('awaiting_desktop', 'failed'))
        command = self._deliver_resume_command(waiting, self._resume_ui(), expected_effects=1)
        self.assertEqual(command['expected_ui_revision'], 11)
        self.assertEqual(self.wait_workflow(paused['id'])['state'], 'completed')

    def test_generic_agent_resume_uses_host_context_and_rejects_model_context_fields(self):
        paused = self._paused_resume_fixture([{'id': 'scroll', 'operation': 'ui.chat_scroll',
            'arguments': {'target': 'bottom'}, 'depends_on': []}], 'generic-host-resume')
        spec = next(row for row in self.operations().describe()
                    if row.get('api', {}).get('path') == '/projects/{project_id}/workflows/{workflow_id}/resume')
        self.assertNotIn('"ui_context"', json.dumps(spec['input_schema']))
        for index, arguments in enumerate((
            {'workflow_id': paused['id'], 'ui_context': self._resume_ui(99)},
            {'path': {'workflow_id': paused['id']}, 'body': {'ui_context': self._resume_ui(99)}},
        )):
            self.install_scripted_agent([
                {'actions': [action('execute_operation', {'operation_id': spec['operation_id'],
                    'arguments': arguments, 'invocation_id': 'spoof-' + str(index)})]},
                {'reply': '요청 범위를 확인했습니다.'}], operations=[spec['operation_id']], semantic_scope=True)
            response = self.post(f'/projects/{self.pid}/chat', {'request_id': 'model-spoof-' + str(index),
                'message': '남은 작업을 재개해 줘.', 'ui_context': self._resume_ui()})
            self.assertEqual(response.status_code, 200, response.text)
            attempts = [row for row in response.json()['conversation']['messages']
                        if row.get('action') == 'execute_operation' and row.get('turn_id') == 'model-spoof-' + str(index)]
            self.assertTrue(attempts, response.text)
            self.assertFalse(attempts[-1]['ok'], response.text)
            self.assertEqual(self.workflows().get(self.pid, paused['id'])['state'], 'interrupted')
            self.assertEqual(self.operations().desktop.claim('no-spoofed-command'), [])
        self.install_scripted_agent([
            {'actions': [action('execute_operation', {'operation_id': spec['operation_id'],
                'arguments': {'workflow_id': paused['id']}, 'invocation_id': 'real-host-resume'})]},
            {'reply': '남은 작업을 재개했습니다.'}], operations=[spec['operation_id']], semantic_scope=True)
        response = self.post(f'/projects/{self.pid}/chat', {'request_id': 'generic-host-context',
            'message': '남은 작업을 재개해 줘.', 'ui_context': self._resume_ui()})
        self.assertEqual(response.status_code, 200, response.text)
        waiting = self.wait_workflow(paused['id'], states=('awaiting_desktop', 'failed'))
        command = self._deliver_resume_command(waiting, self._resume_ui(), expected_effects=1)
        self.assertEqual(command['expected_ui_revision'], 11)
        self.assertEqual(self.wait_workflow(paused['id'])['state'], 'completed')

    def _assert_resume_preserves_existing_command(self, claimed):
        paused = self._paused_resume_fixture([
            {'id': 'one', 'operation': 'ui.chat_scroll', 'arguments': {'target': 'bottom'}, 'depends_on': []},
            {'id': 'two', 'operation': 'ui.chat_scroll', 'arguments': {'target': 'bottom'}, 'depends_on': ['one']},
        ], 'existing-command-' + str(claimed).lower())
        self.assertEqual(self.post(f'/projects/{self.pid}/workflows/{paused["id"]}/resume', {}).status_code, 200)
        waiting = self.wait_workflow(paused['id'], states=('awaiting_desktop', 'failed'))
        command_id = waiting['steps'][0]['desktop_command_id']
        if claimed:
            self.operations().desktop.claim('worker4-resume-screen')
        command_before = self.operations().desktop.get(command_id)
        stored_before = self.workflows().store.get(self.pid, paused['id'])
        response = self.post(f'/projects/{self.pid}/workflows/{paused["id"]}/resume', {'ui_context': self._resume_ui()})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.operations().desktop.get(command_id), command_before)
        stored_after = self.workflows().store.get(self.pid, paused['id'])
        self.assertEqual(stored_after['steps'], stored_before['steps'])
        self.assertEqual(stored_after['_authorization'], stored_before['_authorization'])
        self.assertEqual(stored_after['_ui_context']['revision'], 11)
        if claimed:
            self._deliver_resume_command(waiting, self._resume_ui(), expected_effects=0)
            self.assertEqual(self.wait_workflow(paused['id'])['state'], 'failed')
        else:
            self.assertEqual(self.post(f'/projects/{self.pid}/workflows/{paused["id"]}/cancel', {}).status_code, 200)

    def test_resume_does_not_rewrite_an_existing_pending_desktop_command(self):
        self._assert_resume_preserves_existing_command(claimed=False)

    def test_resume_does_not_rewrite_claimed_command_or_bypass_manual_ui_change(self):
        self._assert_resume_preserves_existing_command(claimed=True)

    def test_resume_context_cannot_replay_an_unknown_effect_or_change_its_authority(self):
        counter = self.root / 'unknown-owned-effect.txt'
        @self.app.post('/worker4-unknown-owned-effect')
        def actual_unknown_effect():
            value = int(counter.read_text('utf-8')) + 1 if counter.exists() else 1
            counter.write_text(str(value), encoding='utf-8')
            return {'count': value}
        spec = next(row for row in self.operations().describe()
                    if row.get('api', {}).get('path') == '/worker4-unknown-owned-effect')
        paused = self._paused_resume_fixture([{'id': 'unknown', 'operation': spec['operation_id'],
            'arguments': {}, 'depends_on': []}], 'unknown-resume-context')
        self.assertEqual(self.post('/worker4-unknown-owned-effect', {}).json(), {'count': 1})
        paused['steps'][0].update(state='interrupted', attempt=1, effect_key='unconfirmed-effect',
            invocation_id='unconfirmed-invocation', reconciliation_required=True)
        self.workflows().store.save(paused)
        before = deepcopy(paused)
        response = self.post(f'/projects/{self.pid}/workflows/{paused["id"]}/resume', {'ui_context': self._resume_ui()})
        self.assertEqual(response.status_code, 200, response.text)
        after = self.workflows().store.get(self.pid, paused['id'])
        self.assertEqual(after['state'], 'interrupted')
        self.assertEqual(after['steps'], before['steps'])
        self.assertEqual(after['_authorization'], before['_authorization'])
        self.assertEqual(counter.read_text('utf-8'), '1')
        self.assertEqual(self.operations().desktop.claim('unknown-effect-screen'), [])
        self.assertIsNone(self.app.state.jobs.active_id)

    def test_resume_ui_context_cannot_retarget_or_authorize_another_project(self):
        other = self.app.state.projects.create('재개 대상이 아닌 프로젝트')
        unchanged = other.model_dump(mode='json')
        paused = self._paused_resume_fixture([{'id': 'scroll', 'operation': 'ui.chat_scroll',
            'arguments': {'target': 'bottom'}, 'depends_on': []}], 'resume-target-preservation')
        response = self.post(f'/projects/{self.pid}/workflows/{paused["id"]}/resume',
                             {'ui_context': self._resume_ui(project_id=other.id)})
        self.assertEqual(response.status_code, 200, response.text)
        waiting = self.wait_workflow(paused['id'], states=('awaiting_desktop', 'failed'))
        command = self._deliver_resume_command(waiting, self._resume_ui(project_id=other.id), expected_effects=0)
        self.assertEqual(command['project_id'], self.pid)
        failed = self.wait_workflow(paused['id'])
        self.assertEqual(failed['state'], 'failed')
        stored = self.workflows().store.get(self.pid, paused['id'])
        self.assertEqual(stored['_authorization'], paused['_authorization'])
        self.assertEqual(stored['steps'][0]['target_project_id'], self.pid)
        self.assertEqual(self.app.state.projects.get(other.id).model_dump(mode='json'), unchanged)
