"""Current composer photos are owned input snapshots, never imported again."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image
from genesis.chat import photos
from genesis.storage.projects import ProjectStore


class ComposerPhotoTests(unittest.TestCase):
    def setUp(self):
        self.composer = getattr(photos, 'composer_photos', None)
        self.assertTrue(callable(self.composer), 'composer photo resolution is not implemented')
        self.temp = TemporaryDirectory(prefix='composer-photos-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.projects = ProjectStore(self.root)
        self.project = self.projects.create('current composer')
        self.inputs = []
        for index, color in enumerate(('red', 'blue', 'green')):
            source = self.root / f'source-{index}.png'
            Image.new('RGB', (20, 12), color).save(source)
            self.inputs.append(self.projects.import_input(self.project.id, source))

    def draft(self, value):
        self.projects.save_request(self.project.id, 'video', value)

    def test_start_and_end_are_real_owned_pixels_and_leave_project_unchanged(self):
        self.draft({'start_image_path': self.inputs[1], 'end_image_path': self.inputs[0]})
        manifest = self.projects.directory(self.project.id) / 'project.json'
        before = {Path(p): hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in self.inputs}
        original_manifest = manifest.read_bytes()
        resolved = self.composer(self.projects, self.project.id, 'video')
        self.assertEqual([(p.reference, p.role) for p, _ in resolved], [('input:1', 'start'), ('input:0', 'end')])
        self.assertEqual([Image.open(path).getpixel((0, 0)) for _, path in resolved], [(0, 0, 255), (255, 0, 0)])
        self.assertEqual(manifest.read_bytes(), original_manifest)
        self.assertEqual({p: hashlib.sha256(p.read_bytes()).hexdigest() for p in before}, before)

    def test_reference_mode_uses_selected_references_in_order_without_stale_start(self):
        self.draft({'model_id': 'minimax-hailuo-2.3', 'start_image_path': self.inputs[0],
                    'reference_image_paths': [self.inputs[2], self.inputs[1]]})
        resolved = self.composer(self.projects, self.project.id, 'video')
        self.assertEqual([(p.reference, p.role) for p, _ in resolved], [('input:2', 'reference'), ('input:1', 'reference')])

    def test_no_selection_and_nonvideo_composer_do_not_inherit_video_photo(self):
        self.assertEqual(self.composer(self.projects, self.project.id, 'video'), [])
        self.draft({'start_image_path': self.inputs[0]})
        for kind in ('image', 'upscale', 'cut', None):
            with self.subTest(kind=kind):
                self.assertEqual(self.composer(self.projects, self.project.id, kind), [])

    def test_unknown_external_and_other_project_paths_are_rejected_without_import(self):
        other = self.projects.create('other project')
        other_path = self.projects.import_input(other.id, self.root / 'source-0.png')
        for path in (str(self.root / 'source-0.png'), other_path):
            with self.subTest(path=Path(path).name):
                self.draft({'start_image_path': path})
                manifest = self.projects.directory(self.project.id) / 'project.json'
                before = manifest.read_bytes()
                with self.assertRaises(ValueError):
                    self.composer(self.projects, self.project.id, 'video')
                self.assertEqual(manifest.read_bytes(), before)
                self.assertEqual(len(self.projects.get(self.project.id).inputs), 3)

    def test_forged_input_membership_does_not_bypass_owned_directory_check(self):
        project = self.projects.get(self.project.id)
        project.inputs[0] = str(self.root / 'source-0.png')
        project.requests['video'] = {'start_image_path': project.inputs[0]}
        self.projects.save(project)
        with self.assertRaises(ValueError):
            self.composer(self.projects, self.project.id, 'video')

    def test_corrupt_selected_photo_is_rejected_before_staging(self):
        self.draft({'start_image_path': self.inputs[0]})
        Path(self.inputs[0]).write_bytes(b'not an image')
        with self.assertRaises(ValueError):
            self.composer(self.projects, self.project.id, 'video')


if __name__ == '__main__':
    unittest.main()
