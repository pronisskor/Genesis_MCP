"""Exercise the actual app without any embedded provider or chat transport."""
import importlib.abc
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path


class NoEmbeddedProvider(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(('genesis.prompts', 'genesis.chat.service', 'genesis.api.routes_chat', 'genesis.amer_bridge')):
            raise AssertionError('Removed embedded provider was imported: ' + fullname)
        return None


class AgentRemovalTests(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from genesis.api.app import create_app
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        guard = NoEmbeddedProvider()
        sys.meta_path.insert(0, guard)
        try:
            self.app = create_app(self.root, 'neutral-app-fixture')
        finally:
            sys.meta_path.remove(guard)
        self.client = TestClient(self.app, headers={'X-Genesis-Token': 'neutral-app-fixture'})

    def tearDown(self):
        self.client.close()
        self.app.state.workflows.shutdown()
        self.app.state.music.shutdown()
        self.app.state.tts.shutdown()
        self.app.state.queue.shutdown()
        self.app.state.jobs.shutdown()
        self.temp.cleanup()

    def test_actual_app_has_one_manager_and_no_chat_or_provider(self):
        app = self.app
        self.assertFalse(hasattr(app.state, 'chat'))
        self.assertFalse(hasattr(app.state, 'prompts'))
        self.assertEqual(type(app.state.jobs).__name__, 'CacheAwareJobs')
        self.assertIs(app.state.queue.jobs, app.state.jobs)
        self.assertIs(app.state.tts.jobs, app.state.jobs)
        self.assertIs(app.state.music.jobs, app.state.jobs)
        paths = {getattr(route, 'path', '') for route in app.routes}
        self.assertFalse(any('/chat' in path or path.startswith('/prompt/') for path in paths))
        for path in ['/app/chat', '/prompt/connection', '/prompt/connection/login']:
            self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get('/health').status_code, 200)

    def test_fresh_process_starts_with_provider_imports_blocked(self):
        import json
        backend = Path(__file__).resolve().parents[1]
        code = '''import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1]);sys.path.insert(0,str(Path(sys.argv[1])/'tests'))
from test_mcp_agent_removal import NoEmbeddedProvider
sys.meta_path.insert(0,NoEmbeddedProvider())
from genesis.api.app import create_app
app=create_app(Path(sys.argv[2]),'fresh-neutral-fixture')
assert not hasattr(app.state,'chat') and not hasattr(app.state,'prompts')
assert type(app.state.jobs).__name__=='CacheAwareJobs'
print(json.dumps({'fresh_process':True,'embedded_provider_loaded':False}),flush=True)
app.state.workflows.shutdown();app.state.music.shutdown();app.state.tts.shutdown();app.state.queue.shutdown();app.state.jobs.shutdown()
'''
        child = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c', code, str(backend), str(self.root / 'fresh')],
                               capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(child.returncode, 0, child.stdout + child.stderr)
        self.assertEqual(json.loads(child.stdout.splitlines()[-1]), {'fresh_process': True, 'embedded_provider_loaded': False})

    def test_material_import_survives_provider_removal(self):
        project = self.client.post('/projects', json={'name': '자료 가져오기'}).json()
        document = self.root / 'user-script.txt'
        document.write_text('A complete user-authored scene.\nKeep these exact words.', encoding='utf-8')
        imported = self.client.post(f"/projects/{project['id']}/materials", json={'paths': [str(document)]})
        self.assertEqual(imported.status_code, 200, imported.text)
        self.assertEqual(len(imported.json()), 1)
        listed = self.client.get(f"/projects/{project['id']}/materials")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(imported.json()[0]['id'], listed.json()[0]['id'])

    def test_deleting_b_preserves_a_saved_results(self):
        from PIL import Image
        from genesis.contracts.requests import ImageRequest, GeneratedArtifact
        projects = self.app.state.projects
        a, b = projects.create('A 원본'), projects.create('B 별도')
        def cpu_fixture(request, emit, cancelled, workspace):
            workspace.mkdir(parents=True, exist_ok=True)
            file = workspace / 'cpu-only.png'
            Image.new('RGB', (256, 256), 'blue').save(file)
            return [GeneratedArtifact(path=file, media_type='image/png', metadata={'fixture_only': True})]
        jobs = self.app.state.jobs
        jobs.services['image'] = cpu_fixture
        self.app.state.workflows.start()
        for project in [a, b]:
            job = jobs.submit('image', project.id, ImageRequest(project_id=project.id, prompt='CPU fixture', width=256, height=256))
            self.assertEqual(jobs.wait_terminal(job.id).state, 'completed')
        saved_a = projects.get(a.id)
        ids = [row.id for row in saved_a.results]
        files = [Path(row.path) for row in saved_a.results]
        deleted = self.client.delete('/projects/' + b.id)
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual([row.id for row in projects.get(a.id).results], ids)
        self.assertTrue(all(file.is_file() for file in files))
        self.assertEqual(self.client.get('/projects/' + b.id).status_code, 404)

    def test_old_automatic_prompt_actions_are_unavailable(self):
        specs = {row['operation_id'] for row in self.app.state.operations.describe()}
        self.assertTrue({'media.prepare', 'image.generate', 'video.generate', 'video.continue'} <= specs)
        self.assertFalse({'prompts.write', 'prompts.write_for_media', 'generation.from_instruction',
                          'agent.configure', 'agent.login', 'agent.setup', 'ui.chat_scroll'} & specs)
        self.assertFalse((Path(__file__).parents[1] / 'genesis/chat/service.py').exists())
