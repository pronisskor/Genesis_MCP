import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from genesis.contracts.requests import GeneratedArtifact
from genesis.storage.projects import ProjectStore
from genesis.storage.results import ResultStore


class ResultTests(unittest.TestCase):
    def test_new_results_share_project_sequence_and_saved_human_name(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            projects = ProjectStore(root / 'app')
            project = projects.create('여행')
            image, video = root / 'source.png', root / 'source.mp4'
            image.write_bytes(b'validated image'); video.write_bytes(b'validated video')
            artifacts = [
                GeneratedArtifact(path=image, media_type='image/png'),
                GeneratedArtifact(path=video, media_type='video/mp4'),
                GeneratedArtifact(path=image, media_type='image/png', metadata={'operation':'image'}),
                GeneratedArtifact(path=video, media_type='video/mp4', metadata={'operation':'interpolate'}),
                GeneratedArtifact(path=video, media_type='video/mp4', metadata={'operation':'video'}),
            ]
            records = ResultStore(projects).publish(project.id, 'mixed', artifacts, output_directory=str(root / 'external'))
            kinds = ['Img', 'Vid', 'ImgUp', 'Interp', 'VidUp']
            for sequence, (record, kind) in enumerate(zip(records, kinds), 1):
                name = Path(record.path).name
                self.assertRegex(name, rf'^Genesis_{kind}_{sequence:03d}\.(png|mp4)$')
                self.assertEqual(record.metadata['result_name'], name)
                self.assertEqual(record.metadata['result_sequence'], sequence)
                self.assertEqual(Path(record.metadata['export_path']).name, name)
                self.assertEqual(Path(record.metadata['export_path']).read_bytes(), Path(record.path).read_bytes())
            reopened = ResultStore(ProjectStore(root / 'app')).publish(project.id, 'next', [artifacts[0]])[0]
            self.assertEqual(reopened.metadata['result_sequence'], 6)

    def test_failed_and_removed_results_do_not_reuse_sequence(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp); projects = ProjectStore(root / 'app'); project = projects.create('test')
            source = root / 'source.png'; source.write_bytes(b'validated image')
            artifact = GeneratedArtifact(path=source, media_type='image/png')
            results = ResultStore(projects)
            with self.assertRaises(FileNotFoundError):
                results.publish(project.id, 'bad', [artifact, GeneratedArtifact(path=root / 'missing.png', media_type='image/png')])
            self.assertEqual(projects.get(project.id).results, [])
            first = results.publish(project.id, 'good', [artifact])[0]
            self.assertEqual(first.metadata['result_sequence'], 2)
            results.remove_job_results(project.id, 'good')
            next_result = ResultStore(ProjectStore(root / 'app')).publish(project.id, 'again', [artifact])[0]
            self.assertEqual(next_result.metadata['result_sequence'], 3)

    def test_legacy_and_cut_results_are_not_renamed_or_counted(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp); projects = ProjectStore(root / 'app'); project = projects.create('test')
            source = root / 'source.mp4'; source.write_bytes(b'validated video')
            results = ResultStore(projects)
            cut = results.publish(project.id, 'cut', [GeneratedArtifact(path=source, media_type='video/mp4', metadata={'kind':'cut'})])[0]
            self.assertRegex(Path(cut.path).name, r'^Genesis_[0-9a-f]{32}\.mp4$')
            self.assertNotIn('result_sequence', cut.metadata)
            before = cut.model_dump()
            record = results.publish(project.id, 'new', [GeneratedArtifact(path=source, media_type='video/mp4')])[0]
            self.assertEqual(record.metadata['result_sequence'], 1)
            self.assertEqual(projects.get(project.id).results[0].model_dump(), before)

    def test_resave_is_same_name_idempotent_and_never_overwrites(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp); projects = ProjectStore(root / 'app'); project = projects.create('test')
            source = root / 'source.png'; source.write_bytes(b'validated image')
            results = ResultStore(projects)
            record = results.publish(project.id, 'good', [GeneratedArtifact(path=source, media_type='image/png')])[0]
            external = root / 'external'
            one = results.save_results(project.id, [record.id], str(external))
            two = results.save_results(project.id, [record.id], str(external))
            self.assertEqual(one, two)
            saved = Path(one[0]['export_path'])
            self.assertEqual(saved.name, Path(record.path).name)
            self.assertEqual(len(list(external.iterdir())), 1)
            saved.write_bytes(b'user replacement')
            with self.assertRaises(FileExistsError):
                results.save_results(project.id, [record.id], str(external))
            self.assertEqual(saved.read_bytes(), b'user replacement')

    def test_batch_resave_failure_preserves_preexisting_identical_copy(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp); projects = ProjectStore(root / 'app'); project = projects.create('test')
            source = root / 'source.png'; source.write_bytes(b'validated image')
            results = ResultStore(projects)
            artifact = GeneratedArtifact(path=source, media_type='image/png')
            first, second = results.publish(project.id, 'two', [artifact, artifact])
            external = root / 'external'
            results.save_results(project.id, [first.id], str(external))
            identical = external / Path(first.path).name
            other = external / Path(second.path).name; other.write_bytes(b'user original')
            with self.assertRaises(FileExistsError):
                results.save_results(project.id, [first.id, second.id], str(external))
            self.assertEqual(identical.read_bytes(), source.read_bytes())
            self.assertEqual(other.read_bytes(), b'user original')

    def test_publish_records_verified_copy_and_preserves_source(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            projects = ProjectStore(root / "app")
            project = projects.create("test")
            source = root / "video.mp4"
            source.write_bytes(b"validated by video service")
            results = ResultStore(projects)
            records = results.publish(project.id, "job1", [GeneratedArtifact(path=source, media_type="video/mp4", metadata={"seed": 188})])
            self.assertEqual(len(records), 1)
            self.assertEqual(Path(records[0].path).read_bytes(), source.read_bytes())
            self.assertEqual(ProjectStore(root / "app").get(project.id).results[0].metadata["seed"], 188)

    def test_partial_publication_is_rolled_back(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            projects = ProjectStore(root / "app")
            project = projects.create("test")
            source = root / "video.mp4"
            source.write_bytes(b"validated video")
            results = ResultStore(projects)
            with self.assertRaises(FileNotFoundError):
                results.publish(project.id, "job1", [GeneratedArtifact(path=source, media_type="video/mp4"), GeneratedArtifact(path=root / "absent.mp4", media_type="video/mp4")])
            self.assertEqual(projects.get(project.id).results, [])
            self.assertEqual(list((projects.directory(project.id) / "results").glob("*")), [])
