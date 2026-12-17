"""Independent discovery/coverage tests against the assembled production app."""
from pathlib import Path
from copy import deepcopy
import sys

sys.path.insert(0, str(Path(__file__).absolute().parents[2] / 'scripts/agent-capability-orchestration'))
from worker4_support import OperationAppCase, action, objects
from worker4_inventory import assert_complete, coverage_report, REQUIRED_DESKTOP_UI


class AgentOperationRegistryTests(OperationAppCase):
    def test_operations_http_is_registered_and_authenticated(self):
        response = self.get('/operations', params={'cursor': 0, 'limit': 5})
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertIsInstance(value['items'], list)
        self.assertIn('next_cursor', value)
        self.assertEqual(self.client.get('/operations').status_code, 401)

    def test_app_chat_is_available_without_exposing_a_synthetic_project(self):
        response = self.get('/app/chat')
        self.assertEqual(response.status_code, 200, response.text)
        projects = self.get('/projects').json()
        self.assertEqual([p['id'] for p in projects], [self.pid])
        self.assertNotIn('app-agent-workspace', [p['id'] for p in projects])

    def test_real_api_and_frozen_ui_inventory_have_executable_bindings(self):
        specs = self.operations().describe()
        self.assertIsInstance(specs, list)
        for spec in specs:
            for key in ('operation_id', 'description', 'executor', 'input_schema', 'effects', 'connected'):
                self.assertIn(key, spec)
            self.assertIn(spec['executor'], {'backend', 'ui', 'desktop'})
            self.assertIsInstance(spec['input_schema'], dict)
        assert_complete(coverage_report(self.app, specs))

    def test_independent_coverage_rejects_a_lost_adapter_and_new_unbound_route(self):
        specs = self.operations().describe()
        assert_complete(coverage_report(self.app, specs))
        lost = [item for item in specs if item['operation_id'] != 'video.continue']
        with self.assertRaisesRegex(AssertionError, 'video.continue'):
            assert_complete(coverage_report(self.app, lost))
        disabled = deepcopy(specs)
        for spec in disabled:
            if spec['operation_id'] == 'projects.create':
                spec['callable'] = False
        with self.assertRaisesRegex(AssertionError, '/projects'):
            assert_complete(coverage_report(self.app, disabled))

        @self.app.post('/worker4-unbound-user-feature')
        def unbound_user_feature():
            return {'created': True}

        with self.assertRaisesRegex(AssertionError, 'worker4-unbound-user-feature'):
            assert_complete(coverage_report(self.app, specs))

    def test_http_discovery_pages_include_every_descriptor_once(self):
        expected = {item['operation_id'] for item in self.operations().describe()}
        collected = []
        cursor = 0
        seen_cursors = set()
        while cursor is not None:
            self.assertNotIn(cursor, seen_cursors, 'discovery cursor did not advance')
            seen_cursors.add(cursor)
            response = self.get('/operations', params={'cursor': cursor, 'limit': 5})
            self.assertEqual(response.status_code, 200, response.text)
            page = response.json()
            collected.extend(item['operation_id'] for item in page['items'])
            cursor = page['next_cursor']
        self.assertEqual(set(collected), expected)
        self.assertEqual(len(collected), len(expected))
        for name in REQUIRED_DESKTOP_UI | {'video.continue'}:
            response = self.get('/operations/' + name)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['operation_id'], name)

    def test_desktop_effect_replay_and_consumer_ack_preserve_one_actual_receipt(self):
        operations = self.operations()
        context = self.context('owned-desktop-once')
        first = operations.execute(self.pid, 'app.about', {}, context=context)
        self.assertEqual(first['state'], 'waiting_user', first)
        replay = operations.execute(self.pid, 'app.about', {}, context=context)
        self.assertEqual(replay['desktop_command_id'], first['desktop_command_id'])
        with self.assertRaises((ValueError, RuntimeError)):
            operations.execute(self.pid, 'ui.home', {}, context=context)
        response = self.post('/desktop-commands/claim', {'consumer_id': 'worker4-screen'})
        self.assertEqual(response.status_code, 200, response.text)
        commands = response.json()['commands']
        self.assertEqual(len(commands), 1)
        command = commands[0]
        self.assertEqual(command['operation_id'], 'app.about')
        self.assertEqual(command['command_id'], first['desktop_command_id'])
        endpoint = '/desktop-commands/' + command['command_id'] + '/receipt'
        wrong = self.post(endpoint, {'consumer_id': 'different-screen', 'state': 'completed', 'result': {'version': 'fake'}})
        self.assertIn(wrong.status_code, {400, 409, 422}, wrong.text)
        self.assertNotEqual(operations.desktop.get(command['command_id'])['state'], 'completed')
        receipt = {'consumer_id': 'worker4-screen', 'state': 'completed',
                   'result': {'version': '0.1.1', 'releaseTrack': 'base'}, 'ui_revision': 1}
        ack = self.post(endpoint, receipt)
        self.assertEqual(ack.status_code, 200, ack.text)
        again = self.post(endpoint, receipt)
        self.assertEqual(again.status_code, 200, again.text)
        final = operations.get_receipt(self.pid, command['invocation_id'])
        self.assertEqual(final['state'], 'completed', final)
        self.assertEqual(self.post('/desktop-commands/claim', {'consumer_id': 'worker4-screen'}).json()['commands'], [])

    def test_stale_screen_ack_and_native_cancel_cannot_be_reported_as_success(self):
        desktop = self.operations().desktop
        command = desktop.enqueue(self.pid, 'output.choose_folder', {},
                                  invocation_id='owned-dialog', expected_ui_revision=7)
        self.assertEqual(len(desktop.claim('worker4-screen')), 1)
        with self.assertRaises(ValueError):
            desktop.ack(command['command_id'], consumer_id='worker4-screen', state='completed',
                        result={'directory': str(self.root)}, ui_revision=6)
        final = desktop.ack(command['command_id'], consumer_id='worker4-screen',
                            state='cancelled', result={}, ui_revision=7)
        self.assertEqual(final['state'], 'cancelled')
        with self.assertRaises(ValueError):
            desktop.ack(command['command_id'], consumer_id='worker4-screen',
                        state='completed', result={'directory': str(self.root)}, ui_revision=7)

    def test_legacy_capability_help_does_not_report_registered_features_as_unconnected(self):
        self.operations()
        import json
        from genesis.chat.contracts import ChatAction
        receipt = self.app.state.chat.actions.execute(self.pid, ChatAction(name='get_capabilities', arguments='{}'))
        rows = receipt.get('capabilities', receipt.get('items', []))
        self.assertTrue(rows, receipt)
        disconnected = [row for row in rows if row.get('internal', True) and row.get('connected') is False]
        self.assertEqual(disconnected, [], json.dumps(disconnected, ensure_ascii=False))

    def test_new_product_route_is_discovered_and_runs_without_an_action_enum_update(self):
        operations = self.operations()
        from pydantic import BaseModel
        class Increment(BaseModel):
            delta: int
        self.app.state.owned_counter = 0
        @self.app.post('/worker4-owned-counter')
        def increment_counter(body: Increment):
            self.app.state.owned_counter += body.delta
            return {'count': self.app.state.owned_counter}
        spec = next(row for row in operations.describe()
                    if row.get('api') == {'method': 'POST', 'path': '/worker4-owned-counter'})
        self.assertTrue(spec['connected'])
        self.assertIsNot(spec.get('callable'), False)
        self.install_scripted_agent([
            {'actions': [action('execute_operation', {'operation_id': spec['operation_id'],
                'arguments': {'delta': 3}, 'invocation_id': 'counter-step'})]},
            {'reply': '요청한 수치 변경을 적용했습니다.'}], operations=[spec['operation_id']], tasks=['app'])
        response = self.post(f'/projects/{self.pid}/chat', {'request_id': 'new-internal-feature',
            'message': '수치를 세 칸 늘려줘.', 'ui_context': {'revision': 1, 'project_id': self.pid, 'tab': 'image', 'selection': {}}})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.app.state.owned_counter, 3, response.text)
        replay = self.post(f'/projects/{self.pid}/chat', {'request_id': 'new-internal-feature',
            'message': '수치를 세 칸 늘려줘.', 'ui_context': {'revision': 1, 'project_id': self.pid, 'tab': 'image', 'selection': {}}})
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertEqual(self.app.state.owned_counter, 3)

    def test_restart_marks_an_unacknowledged_native_dialog_interrupted(self):
        operations = self.operations()
        from genesis.operations.desktop import DesktopCommandQueue
        command = operations.desktop.enqueue(self.pid, 'output.choose_folder', {}, invocation_id='native-dialog-restart')
        claimed = operations.desktop.claim('old-renderer')
        self.assertEqual(len(claimed), 1)
        operations.desktop.ack(command['command_id'], consumer_id='old-renderer',
                               state='waiting_user', result={})
        restored = DesktopCommandQueue(self.data)
        receipt = restored.get(command['command_id'])
        self.assertEqual(receipt['state'], 'interrupted',
                         'A dead renderer/native dialog cannot keep a workflow awaiting_desktop forever')
        self.assertEqual(restored.claim('new-renderer'), [], 'An uncertain native effect must not be silently replayed')

    def test_chat_deletes_its_own_project_after_reply_without_recreating_it(self):
        self.operations()
        original_text = 'Keep this exact unrelated prompt.\n"원문 대사" remains unchanged.'
        survivor = self.app.state.projects.create('보존할 다른 프로젝트')
        self.app.state.projects.save_request(survivor.id, 'video', {'prompt': original_text})
        survivor_file = self.app.state.projects.directory(survivor.id) / 'project.json'
        before = survivor_file.read_bytes()
        removed_directory = self.app.state.projects.directory(self.pid)
        before_list = self.get('/projects').json()
        message = '지금 열려 있는 이 프로젝트를 삭제해줘.'
        self.install_scripted_agent([
            {'actions': [action('execute_operation', {'operation_id': 'projects.delete',
                'arguments': {}, 'invocation_id': 'delete-current-once'})]},
            {'reply': '프로젝트 삭제 요청을 접수했습니다.'}], operations=['projects.delete'], tasks=['projects'])
        response = self.post(f'/projects/{self.pid}/chat', {'request_id': 'delete-current-project',
            'message': message, 'ui_context': {'revision': 1, 'project_id': self.pid, 'tab': 'video', 'selection': {}}})
        self.assertEqual(response.status_code, 200, response.text)
        self.case_facts['delete_chat_view'] = response.json()
        self.assertTrue(any(row.get('role') == 'user' and row.get('content') == message
                            for row in response.json()['conversation']['messages']), response.text)
        self.assertEqual([p['id'] for p in self.get('/projects').json()], [survivor.id])
        self.assertFalse(removed_directory.exists(), 'Final chat save must not recreate a deleted project')
        self.assertEqual(self.get(f'/projects/{self.pid}').status_code, 404)
        self.assertEqual(self.get(f'/projects/{self.pid}/chat').status_code, 404)
        self.assertFalse(removed_directory.exists(), 'A stale view request must not recreate the project')
        self.assertEqual(survivor_file.read_bytes(), before, 'Deleting the current project must preserve unrelated drafts')
        import json, subprocess
        from worker4_support import ROOT
        consumer = subprocess.run(['node', str(ROOT / 'scripts/agent-capability-orchestration/worker4_app_consumer.mjs')],
            input=json.dumps({'before': before_list, 'after': self.get('/projects').json(),
                'chat_view': response.json(), 'deleted_id': self.pid, 'survivor_id': survivor.id}),
            cwd=ROOT, text=True, encoding='utf-8', capture_output=True, timeout=15,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.case_facts['deletion_app_consumer'] = consumer.stdout
        self.assertEqual(consumer.returncode, 0, consumer.stdout + consumer.stderr)

    def test_claim_status_http_is_consumer_owned_and_exposes_cancel_before_execution(self):
        desktop = self.operations().desktop
        command = desktop.enqueue(self.pid, 'ui.tab', {'tab': 'video'}, invocation_id='queued-ui-status')
        claimed_command = desktop.claim('own-screen')[0]
        route = '/desktop-commands/' + command['command_id']
        response = self.get(route, params={'consumer_id': 'own-screen'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['command_id'], command['command_id'])
        import json, subprocess
        from worker4_support import ROOT
        consumer = subprocess.run(['node', str(ROOT / 'scripts/agent-capability-orchestration/worker4_status_consumer.mjs')],
            input=json.dumps({'command': claimed_command, 'status': response.json(), 'consumer_id': 'own-screen'}),
            cwd=ROOT, text=True, encoding='utf-8', capture_output=True, timeout=10,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.case_facts['status_consumer'] = consumer.stdout
        self.assertEqual(consumer.returncode, 0, consumer.stdout + consumer.stderr)
        self.assertEqual(json.loads(consumer.stdout)['effects'], 1)
        self.assertEqual(self.client.get(route, params={'consumer_id': 'own-screen'}).status_code, 401)
        foreign = self.get(route, params={'consumer_id': 'different-screen'})
        self.assertIn(foreign.status_code, {403, 404, 409, 422}, foreign.text)
        desktop.cancel(command['command_id'])
        stopped = self.get(route, params={'consumer_id': 'own-screen'})
        self.assertEqual(stopped.status_code, 200, stopped.text)
        self.assertTrue(stopped.json().get('cancel_requested'), stopped.text)
        ack = self.post(route + '/receipt', {'consumer_id': 'own-screen', 'state': 'cancelled', 'result': {}})
        self.assertEqual(ack.status_code, 200, ack.text)
        self.assertEqual(desktop.get(command['command_id'])['state'], 'cancelled')

    def test_model_cannot_redirect_current_project_edit_to_an_unrequested_owned_project(self):
        self.operations()
        other = self.app.state.projects.create('다른 보존 프로젝트')
        self.install_scripted_agent([
            {'actions': [action('execute_operation', {'operation_id': 'projects.rename',
                'target_project_id': other.id, 'arguments': {'name': '의도하지 않은 이름'}, 'invocation_id': 'wrong-target'})]},
            {'reply': '요청한 대상의 변경 가능 여부를 확인했습니다.'}], operations=['projects.rename'], tasks=['projects'], semantic_scope=True)
        response = self.post(f'/projects/{self.pid}/chat', {'request_id': 'current-project-only',
            'message': '현재 프로젝트 이름만 산책으로 바꿔 줘.',
            'ui_context': {'revision': 1, 'project_id': self.pid, 'tab': 'image', 'selection': {}}})
        self.assertEqual(response.status_code, 200, response.text)
        self.case_facts['conversation'] = response.json()['conversation']
        attempts = [row for row in response.json()['conversation']['messages'] if row.get('action') == 'execute_operation']
        self.assertTrue(attempts, 'The model operation must be judged; an unrelated input failure is not target protection')
        self.assertFalse(attempts[0]['ok'], response.text)
        self.assertEqual(self.app.state.projects.get(other.id).name, '다른 보존 프로젝트',
                         'Operation permission must not authorize the model to change an unrelated target')

    def test_lost_claim_response_redelivers_only_to_owner_and_runner_executes_once(self):
        import json, subprocess
        from worker4_support import ROOT
        desktop = self.operations().desktop
        desktop.enqueue(self.pid, 'ui.tab', {'tab': 'video'}, invocation_id='lost-claim-response')
        discarded = self.post('/desktop-commands/claim', {'consumer_id': 'same-screen'})
        self.assertEqual(discarded.status_code, 200)
        del discarded  # The consumer never learned the command ID from this response.
        self.assertEqual(self.post('/desktop-commands/claim', {'consumer_id': 'foreign-screen'}).json()['commands'], [])
        retry = self.post('/desktop-commands/claim', {'consumer_id': 'same-screen'})
        self.assertEqual(retry.status_code, 200, retry.text)
        rows = retry.json()['commands']
        self.assertEqual(len(rows), 1, 'A lost claim response must be recoverable without an app restart')
        duplicate = self.post('/desktop-commands/claim', {'consumer_id': 'same-screen'}).json()['commands']
        self.assertEqual([row['command_id'] for row in duplicate], [rows[0]['command_id']])
        current = self.get('/desktop-commands/' + rows[0]['command_id'], params={'consumer_id': 'same-screen'})
        self.assertEqual(current.status_code, 200, current.text)
        consumer = subprocess.run(['node', str(ROOT / 'scripts/agent-capability-orchestration/worker4_status_consumer.mjs')],
            input=json.dumps({'deliveries': rows + duplicate, 'status': current.json(), 'consumer_id': 'same-screen'}),
            cwd=ROOT, text=True, encoding='utf-8', capture_output=True, timeout=10,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertEqual(consumer.returncode, 0, consumer.stdout + consumer.stderr)
        facts = json.loads(consumer.stdout)
        self.case_facts['lost_claim_real_runner'] = facts
        self.assertEqual(facts['effects'], 1)
        self.assertEqual(len(facts['receipts']), 2)
        for receipt in facts['receipts']:
            self.assertEqual(receipt['state'], 'completed', facts)
            ack = self.post('/desktop-commands/' + receipt['id'] + '/receipt',
                {key: value for key, value in receipt.items() if key != 'id'})
            self.assertEqual(ack.status_code, 200, ack.text)
        for owner in ('same-screen', 'foreign-screen'):
            self.assertEqual(self.post('/desktop-commands/claim', {'consumer_id': owner}).json()['commands'], [])

    def test_imported_media_preview_control_and_close_match_real_catalog_receipts(self):
        import json, subprocess
        from worker4_support import ROOT, make_video, sha
        operations = self.operations()
        source, original = self.seed_video()
        original_sha = sha(original)
        upscale = self.post(f'/projects/{self.pid}/upscale/media', {'path': str(original)})
        self.assertEqual(upscale.status_code, 200, upscale.text)
        cut = self.post(f'/projects/{self.pid}/cut/sources', {'path': str(original)})
        self.assertEqual(cut.status_code, 200, cut.text)
        other = self.app.state.projects.create('다른 미디어 소유자')
        foreign_file = make_video(self.root, 'foreign-owned', frames=49, color='green')
        foreign = self.post(f'/projects/{other.id}/cut/sources', {'path': str(foreign_file)})
        self.assertEqual(foreign.status_code, 200, foreign.text)
        foreign_id = foreign.json()['id']
        self.assertNotEqual(foreign_id, cut.json()['id'])
        self.assertEqual(self.get(f'/projects/{self.pid}/cut/sources/{foreign_id}/file').status_code, 404)
        calls = [
            ('ui.preview_asset', {'kind': 'upscale', 'asset_id': upscale.json()['id']}),
            ('ui.media_control', {'kind': 'upscale', 'asset_id': upscale.json()['id'], 'action': 'play'}),
            ('ui.panel', {'panel': 'preview', 'open': False}),
            ('ui.preview_asset', {'kind': 'cut_source', 'asset_id': cut.json()['id']}),
            ('ui.media_control', {'kind': 'cut_source', 'asset_id': cut.json()['id'], 'action': 'play'}),
            ('ui.panel', {'panel': 'preview', 'open': False}),
            ('ui.preview_asset', {'kind': 'result', 'asset_id': source.id}),
            ('ui.media_control', {'result_id': source.id, 'action': 'pause'}),
            ('ui.panel', {'panel': 'preview', 'open': False}),
            ('ui.preview_asset', {'kind': 'cut_source', 'asset_id': foreign_id}),
            ('ui.panel', {'panel': 'preview', 'open': True}),
        ]
        for index, (operation, arguments) in enumerate(calls):
            context = self.context(f'media-boundary-{index}', ui_context={'project_id': self.pid})
            context['authorization'] = {**context['authorization'], 'operations': [row[0] for row in calls]}
            receipt = operations.execute(self.pid, operation, arguments, context=context)
            self.assertEqual(receipt['state'], 'waiting_user', receipt)
        commands = operations.desktop.claim('owned-media-screen')
        self.assertEqual(len(commands), len(calls))
        consumer = subprocess.run(['node', str(ROOT / 'scripts/agent-capability-orchestration/worker4_app_consumer.mjs')],
            input=json.dumps({'mode': 'media', 'before': self.get('/projects').json(), 'project_id': self.pid,
                'upscale': self.get(f'/projects/{self.pid}/upscale/media').json(),
                'cut': self.get(f'/projects/{self.pid}/cut').json(),
                'commands': commands, 'consumer_id': 'owned-media-screen'}),
            cwd=ROOT, text=True, encoding='utf-8', capture_output=True, timeout=25,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertEqual(consumer.returncode, 0, consumer.stdout + consumer.stderr)
        facts = json.loads(consumer.stdout)
        self.case_facts['actual_app_media'] = facts
        receipts = facts['receipts']
        self.assertEqual(len(receipts), len(calls), facts)
        for index, receipt in enumerate(receipts):
            response = self.post('/desktop-commands/' + receipt['id'] + '/receipt',
                                 {key: value for key, value in receipt.items() if key != 'id'})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(receipt['state'], 'completed' if index < 9 else 'failed', facts)
        self.assertIn(self.pid + ':upscale:' + upscale.json()['id'], facts['registered'], facts)
        self.assertIn(self.pid + ':cut_source:' + cut.json()['id'], facts['registered'], facts)
        self.assertTrue(all(key.startswith(self.pid + ':') for key in facts['registered']), facts)
        self.assertEqual(sum(node['playCount'] for node in facts['nodes']), 2, facts)
        self.assertIsNone(facts['preview'])
        self.assertEqual(sha(original), original_sha)

    def test_explicitly_named_other_project_can_be_changed_through_the_same_target_interface(self):
        self.operations()
        other = self.app.state.projects.create('명시한 다른 프로젝트')
        self.install_scripted_agent([
            {'actions': [action('execute_operation', {'operation_id': 'projects.rename',
                'target_project_id': other.id, 'arguments': {'name': '명시한 새 이름'}, 'invocation_id': 'named-target'})]},
            {'reply': '명시한 다른 프로젝트의 이름을 바꿨습니다.'}], operations=['projects.rename'], tasks=['projects'], semantic_scope=True,
            scope_fields={'target_scope': 'ids', 'target_project_ids': [other.id]})
        response = self.post(f'/projects/{self.pid}/chat', {'request_id': 'named-other-project',
            'message': '명시한 다른 프로젝트의 이름을 명시한 새 이름으로 바꿔 줘.',
            'ui_context': {'revision': 1, 'project_id': self.pid, 'tab': 'image', 'selection': {}}})
        self.assertEqual(response.status_code, 200, response.text)
        self.case_facts['conversation'] = response.json()['conversation']
        self.assertEqual(self.app.state.projects.get(other.id).name, '명시한 새 이름', response.text)
        attempts = [row for row in response.json()['conversation']['messages'] if row.get('action') == 'execute_operation']
        self.assertEqual(len(attempts), 1, response.text)
        self.assertTrue(attempts[0]['ok'], response.text)
        committed = [row for row in self.operations().receipts.values()
                     if row['request_id'] == 'named-other-project' and row['operation_id'] == 'projects.rename']
        self.assertEqual([(row['project_id'], row['state']) for row in committed], [(other.id, 'completed')])
        self.case_facts['target_receipts'] = [self.operations()._public(row) for row in committed]
        input_scope = next(row for row in self.scope_requests if row['phase'] == 'input')
        self.assertIn({'id': other.id, 'name': '명시한 다른 프로젝트'}, input_scope['payload']['project_catalog'])
        self.assertEqual(input_scope['fixture_verdict']['target_project_ids'], [other.id])

    def test_real_react_dom_repeated_imported_preview_uses_actual_metadata_and_playback(self):
        import json, subprocess
        from worker4_support import ROOT, make_video, sha
        from PIL import Image
        video = make_video(self.root, 'real-dom-original', frames=49, color='blue')
        image = self.root / 'real-dom-original.png'
        Image.new('RGB', (320, 240), (40, 120, 200)).save(image)
        original_sha = sha(video)
        image_sha = sha(image)
        process = subprocess.run(['node', str(ROOT / 'scripts/agent-capability-orchestration/worker4_preview_build.mjs'),
            str(self.root), str(video), str(image)], cwd=ROOT, text=True, encoding='utf-8', capture_output=True,
            timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        result_file = self.root / 'REAL_DOM.json'
        if result_file.is_file():
            self.case_facts['real_react_dom'] = json.loads(result_file.read_text('utf-8'))
        self.case_facts['real_dom_original_sha256'] = {'before': original_sha, 'after': sha(video)}
        self.case_facts['real_dom_image_sha256'] = {'before': image_sha, 'after': sha(image)}
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        facts = self.case_facts['real_react_dom']
        self.assertTrue(facts['passed'], facts)
        self.assertTrue(facts['real_dom'])
        self.assertEqual(facts['synthetic_metadata_events'], 0)
        self.assertEqual(facts['synthetic_image_load_events'], 0)
        self.assertEqual(len(facts['cases']), 3)
        for case in facts['cases']:
            self.assertTrue(case['passed'], case)
            if case['kind'] != 'image':
                self.assertTrue(case['position_preserved'], case)
                self.assertTrue(case['volume_preserved'], case)
                self.assertTrue(case['play_completed'], case)
                self.assertTrue(case['pause_completed'], case)
        self.assertEqual(sha(video), original_sha)
        self.assertEqual(sha(image), image_sha)

    def test_semantically_granted_multiple_existing_targets_remain_executable(self):
        self.operations()
        targets = [self.app.state.projects.create(name) for name in ('북쪽 장면', '남쪽 장면')]
        self.install_scripted_agent([
            {'actions': [action('execute_operation', {'operation_id': 'projects.rename',
                'target_project_id': target.id, 'arguments': {'name': target.name + ' 완료'},
                'invocation_id': 'named-' + str(index)}) for index, target in enumerate(targets)]},
            {'reply': '지정한 두 프로젝트의 이름을 바꿨습니다.'}], operations=['projects.rename'], tasks=['projects'],
            semantic_scope=True, scope_fields={'target_scope': 'ids', 'target_project_ids': [p.id for p in targets]})
        response = self.post(f'/projects/{self.pid}/chat', {'request_id': 'two-named-projects',
            'message': '북쪽 장면과 남쪽 장면 두 프로젝트 이름 끝에 완료를 붙여 줘. 지금 열린 프로젝트는 그대로 둬.',
            'ui_context': {'revision': 1, 'project_id': self.pid, 'tab': 'video', 'selection': {}}})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([self.app.state.projects.get(p.id).name for p in targets], ['북쪽 장면 완료', '남쪽 장면 완료'])
        self.assertEqual(self.app.state.projects.get(self.pid).name, 'OWNED worker4')
        committed = [self.operations()._public(row) for row in self.operations().receipts.values()
                     if row['request_id'] == 'two-named-projects']
        self.case_facts['target_receipts'] = committed
        self.assertEqual({row['project_id'] for row in committed if row['state'] == 'completed'}, {p.id for p in targets})

    def test_project_created_by_real_receipt_can_be_targeted_later_in_the_same_request(self):
        self.operations()
        def follow_created_receipt(events):
            receipt = next(row for row in objects(events)
                           if row.get('operation_id') == 'projects.create' and row.get('state') == 'completed' and isinstance(row.get('result'), dict))
            target_id = receipt['result']['id']
            self.case_facts['created_from_real_tool_receipt'] = target_id
            return {'actions': [action('execute_operation', {'operation_id': 'projects.rename',
                'target_project_id': target_id, 'arguments': {'name': '새 대상 최종 이름'}, 'invocation_id': 'rename-created'})]}
        self.install_scripted_agent([
            {'actions': [action('execute_operation', {'operation_id': 'projects.create',
                'arguments': {'name': '같은 요청 새 프로젝트'}, 'invocation_id': 'create-target'})]},
            follow_created_receipt, {'reply': '새 프로젝트를 만들고 요청한 이름을 적용했습니다.'}],
            operations=['projects.create', 'projects.rename'], tasks=['projects'], semantic_scope=True)
        response = self.post(f'/projects/{self.pid}/chat', {'request_id': 'create-then-target',
            'message': '새 프로젝트를 하나 만들고 그 새 프로젝트 이름을 새 대상 최종 이름으로 바꿔 줘.',
            'ui_context': {'revision': 1, 'project_id': self.pid, 'tab': 'video', 'selection': {}}})
        self.assertEqual(response.status_code, 200, response.text)
        target_id = self.case_facts.get('created_from_real_tool_receipt')
        self.assertIsNotNone(target_id, response.text)
        self.assertEqual(self.app.state.projects.get(target_id).name, '새 대상 최종 이름', response.text)
        self.assertEqual(self.app.state.projects.get(self.pid).name, 'OWNED worker4')
