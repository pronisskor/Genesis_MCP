"""S scene identifiers must reach exact prompts and matching photos, without generation."""
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from PIL import Image
from scope_fixtures import create_app
from genesis.chat.contracts import ChatAction
from genesis.materials import partitions
from genesis.materials.parser import sections, image_number
from genesis.storage import references


def scene(identifier='S02', photo='S02.png', body=None):
    body = body or '[SHOT] Exact original.\r\n## S99 is literal prompt text.\r\nimage_path: painted words\r\n'
    return (f'## {identifier} — Original scene\r\n'
            f'- image_path: `C:\\original\\NewYork\\{photo}`\r\n'
            '- time_range: 00:08-00:16\r\n- duration_seconds: 8\r\n- comfy_ltx_seconds: 8\r\n'
            '**POSITIVE PROMPT**\r\n```text\r\n' + body + '```\r\n'
            '**NEGATIVE PROMPT**\r\n```text\r\n  blur, cuts\r\n```\r\n'
            '**📋 내용 요약**\r\n| 내용 | 원문 유지 |\r\n')


class SSceneParserTests(unittest.TestCase):
    def test_s_headings_and_image_path_preserve_every_prompt_character(self):
        body = '[SHOT] Exact original.\r\n## S99 is literal prompt text.\r\nimage_path: painted words\r\n'
        rows, issues = sections('# LTX Video prompts\r\n' + scene(body=body))
        self.assertEqual(issues, [])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['number'], '2')
        self.assertEqual(rows[0]['positive'], body)
        self.assertEqual(rows[0]['negative'], '  blur, cuts\r\n')
        self.assertEqual(rows[0]['images'], {'start': 'S02.png'})
        self.assertEqual(rows[0]['settings'], {'duration_seconds': 8.0})

    def test_photo_number_supports_s_prefix_without_guessing_arbitrary_names(self):
        for name, expected in [('S02.png', '2'), ('s002_end.png', '2'), ('02.png', '2'),
                               ('scene02.png', '2'), ('Sun02.png', None), ('x02.png', None)]:
            with self.subTest(name=name):
                self.assertEqual(image_number(name), expected)

    def test_s_and_numeric_duplicate_headings_are_reported(self):
        rows, issues = sections('# Video prompts\r\n' + scene() + scene('02'))
        self.assertEqual([r['number'] for r in rows], ['2', '2'])
        self.assertTrue(issues)


class SSceneMaterialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.app = create_app(self.root/'data', 'owned-s-number-test')
        self.projects = self.app.state.projects
        self.owner = self.projects.create('shared originals').id
        self.pid = self.projects.create('S numbered inputs').id
        for n, color in [(2, 'blue'), (3, 'red')]:
            photo = self.root/f'S{n:02d}.png'
            Image.new('RGB', (64, 48), color).save(photo)
            self.projects.import_input(self.owner, photo)
        rows = references.items(self.projects, self.owner, limit=60)['items']
        folder = references.save_folder(self.projects, self.owner, 'NewYork')
        references.organize(self.projects, self.owner,
                            {'folder_id': folder.id, 'reference_ids': [r['id'] for r in rows]})
        self.materials = self.app.state.chat.materials

    def tearDown(self):
        self.app.state.queue.shutdown()
        self.app.state.jobs.shutdown()
        self.tmp.cleanup()

    def upload(self, text):
        path = self.root/'prompts.md'
        path.write_bytes(('# LTX Video prompts\r\n' + text).encode('utf-8-sig'))
        pack = self.materials.import_files(self.pid, [str(path)])[0]
        return pack, pack['files'][0], path.read_bytes()

    def batch(self, pack, numbers):
        return self.app.state.chat.actions.execute(self.pid, ChatAction(
            name='add_material_items', arguments=json.dumps(
                {'material_ids': [pack['id']], 'numbers': numbers, 'kind': 'video'})))

    def test_section_lookup_accepts_s_and_numeric_forms(self):
        pack, doc, _ = self.upload(scene())
        for identifier in ['S02', 's002', '02', '2']:
            with self.subTest(identifier=identifier):
                row = self.materials.section(self.pid, pack['id'], doc['id'], identifier)
                self.assertEqual(row['number'], '2')
                self.assertEqual(row['images'], {'start': 'S02.png'})
                page = self.materials.read(self.pid, {'material_id': pack['id'],
                    'document_id': doc['id'], 'mode': 'section', 'number': identifier})
                self.assertIn('## S02', page['documents'][0]['text'])

    def test_shared_photos_batch_preserves_originals_order_existing_queue_and_draft(self):
        pack, doc, data = self.upload(scene() + scene('S03', 'S03.png', 'Third original.\r\n'))
        self.projects.save_request(self.pid, 'video', {'prompt': 'existing draft', 'seed': 777})
        draft_before = self.projects.get(self.pid).requests['video']
        self.app.state.chat.actions.execute(self.pid, ChatAction(
            name='add_item', arguments=json.dumps({'kind': 'video', 'request': {'prompt': 'previous'}})))
        before = self.app.state.queue.get(self.pid).items[0].model_dump()
        result = self.batch(pack, ['s003', 'S02'])
        self.assertEqual(len(result['added_ids']), 2)
        items = self.app.state.queue.get(self.pid).items
        self.assertEqual(items[0].model_dump(), before)
        self.assertEqual([i.title for i in items[1:]], ['S02 — Original scene', 'S03 — Original scene'])
        for item, name in zip(items[1:], ['S02.png', 'S03.png']):
            self.assertEqual(Path(item.request.start_image_path).read_bytes(), (self.root/name).read_bytes())
            self.assertEqual(item.request.negative_prompt, '  blur, cuts\r\n')
            self.assertEqual(item.request.seed, 777)
        self.assertIn('## S99 is literal', items[1].request.prompt)
        self.assertEqual(items[2].request.prompt, 'Third original.\r\n')
        self.assertEqual(self.projects.get(self.pid).requests['video'], draft_before)
        self.assertEqual((self.materials.root(self.pid)/pack['id']/doc['id']).read_bytes(), data)
        self.assertEqual(self.app.state.jobs.jobs, {})

    def test_attached_s_photo_can_match_without_explicit_path(self):
        image = io.BytesIO()
        Image.new('RGB', (64, 48), 'green').save(image, format='PNG')
        path = self.root/'numbered.zip'
        with ZipFile(path, 'w') as archive:
            archive.writestr('S02.png', image.getvalue())
            archive.writestr('prompts.md', '# Video prompts\n## S02\nPositive Prompt\nExact.\n')
        pack = self.materials.import_files(self.pid, [str(path)])[0]
        self.batch(pack, ['S02'])
        item = self.app.state.queue.get(self.pid).items[0]
        self.assertEqual(Path(item.request.start_image_path).read_bytes(), image.getvalue())

    def test_version_five_empty_index_recovers_on_read_without_reimport_or_original_changes(self):
        pack, doc, data = self.upload(scene())
        path = self.materials.root(self.pid)/pack['id']/'partitions'/doc['id']/'manifest.json'
        cached = json.loads(path.read_text('utf-8'))
        cached.update(schema_version=5, sections=[], sections_total=0)
        cached.pop('manifest_sha256', None)
        cached['manifest_sha256'] = hashlib.sha256(partitions.encoded(cached).encode()).hexdigest()
        path.write_text(json.dumps(cached), encoding='utf-8')
        metadata = self.materials.context(self.pid, [pack['id']])[0]['files'][0]
        self.assertEqual(metadata['sections_total'], 1)
        rebuilt_time = path.stat().st_mtime_ns
        self.materials.context(self.pid, [pack['id']])
        self.assertEqual(path.stat().st_mtime_ns, rebuilt_time)
        self.assertEqual((self.materials.root(self.pid)/pack['id']/doc['id']).read_bytes(), data)

    def test_missing_duplicate_wrong_photo_and_malformed_ids_do_not_partially_add(self):
        cases = [(scene(), ['S02', 'S04']), (scene()+scene('02'), ['S02']),
                 (scene(photo='S03.png'), ['S02']), (scene(), ['S02oops'])]
        for text, numbers in cases:
            with self.subTest(numbers=numbers, text=text[:32]):
                pack, _, _ = self.upload(text)
                inputs_before = list(self.projects.get(self.pid).inputs)
                with self.assertRaises(ValueError):
                    self.batch(pack, numbers)
                self.assertEqual(self.app.state.queue.get(self.pid).items, [])
                self.assertEqual(self.projects.get(self.pid).inputs, inputs_before)
                self.assertEqual(self.app.state.jobs.jobs, {})


if __name__ == '__main__':
    unittest.main()
