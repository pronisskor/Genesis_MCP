import json,tempfile,unittest
from pathlib import Path
from genesis.storage.projects import ProjectStore,atomic_json
from genesis.storage.queue import QueueStore


class ImageRetirementStorageTests(unittest.TestCase):
    def test_mixed_queue_keeps_h3_and_z_and_archives_retired_inputs_exactly(self):
        with tempfile.TemporaryDirectory() as folder:
            projects=ProjectStore(Path(folder));pid=projects.create('keep').id
            path=projects.directory(pid)/'queue.json'
            h3={'id':'video','kind':'video','request':{'project_id':pid,'prompt':'안녕하세요','model_id':'minimax-h3'}}
            z={'id':'image','kind':'image','request':{'project_id':pid,'prompt':'garden','qwen':None}}
            retired={'id':'old','kind':'image','request':{'project_id':pid,'prompt':'원문','model_id':'qwen-image-2.1','qwen':{}}}
            atomic_json(path,{'project_id':pid,'items':[h3,retired,z]});original=path.read_bytes()
            value=QueueStore(projects).get(pid)
            self.assertEqual([item.id for item in value.items],['video','image'])
            self.assertEqual(value.items[0].request.prompt,'안녕하세요')
            backups=list(path.parent.glob('queue-retired-image-*.json'))
            self.assertEqual(len(backups),1);self.assertEqual(backups[0].read_bytes(),original)
            saved=path.read_bytes();QueueStore(projects).get(pid)
            self.assertEqual(path.read_bytes(),saved)

    def test_project_drafts_migrate_before_material_validation_and_keep_original(self):
        from genesis.contracts.queue import QueueEntryInput
        for identity in ('z-image-turbo','qwen-image-2.1'):
            with self.subTest(identity=identity),tempfile.TemporaryDirectory() as folder:
                projects=ProjectStore(Path(folder));project=projects.create('draft')
                raw={'model_id':identity,'prompt':'남겨둘 문장','qwen':None,'width':4096 if identity.startswith('qwen') else 512}
                project.requests['image']=raw
                project.requests['model_drafts']={'image':{identity:raw},'video':{'minimax-h3':{'prompt':'keep'}}}
                projects.save(project);path=projects.directory(project.id)/'project.json';original=path.read_bytes()
                value=projects.get(project.id)
                QueueEntryInput(kind='image',request={**value.requests['image'],'project_id':project.id})
                self.assertEqual(value.requests['image']['prompt'],'남겨둘 문장')
                self.assertNotIn('qwen',value.requests['image'])
                self.assertEqual(value.requests['model_drafts']['video'],{'minimax-h3':{'prompt':'keep'}})
                self.assertEqual(next(path.parent.glob('project-retired-image-*.json')).read_bytes(),original)
                saved=path.read_bytes();projects.get(project.id);self.assertEqual(path.read_bytes(),saved)

    def test_invalid_remaining_queue_never_overwrites_the_original(self):
        with tempfile.TemporaryDirectory() as folder:
            projects=ProjectStore(Path(folder));pid=projects.create('keep').id
            path=projects.directory(pid)/'queue.json'
            atomic_json(path,{'project_id':pid,'items':[{'id':'bad','kind':'video','request':{'project_id':pid,'prompt':''}}]})
            original=path.read_bytes()
            with self.assertRaises(ValueError):QueueStore(projects).get(pid)
            self.assertEqual(path.read_bytes(),original)
