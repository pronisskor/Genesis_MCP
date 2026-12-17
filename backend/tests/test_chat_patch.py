import json
from pathlib import Path
import tempfile
import unittest
from PIL import Image
from genesis.chat.actions import AppActions
from genesis.chat.contracts import ChatAction
from genesis.storage.projects import ProjectStore
from genesis.storage.queue import QueueStore
from genesis.jobs.manager import JobManager
from genesis.jobs.queue import QueueManager

class ChatPatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.projects=ProjectStore(self.root);self.pid=self.projects.create('patch').id
        self.jobs=JobManager(self.root/'jobs',{'image':lambda *args:[],'video':lambda *args:[]},lambda *args:[])
        self.queue=QueueManager(QueueStore(self.projects),self.jobs);self.actions=AppActions(self.projects,self.queue,self.jobs)
    def tearDown(self):self.queue.shutdown();self.jobs.shutdown();self.tmp.cleanup()
    def call(self,name,payload):return self.actions.execute(self.pid,ChatAction(name=name,arguments=json.dumps(payload)))
    def test_draft_nested_resolution_changes_only_requested_fields(self):
        self.call('set_draft',{'kind':'video','request':{'prompt':'scene','seed':41,'duration_seconds':8,'resolution':{'ratio':'9:16','target_mp':.3}}})
        before=self.projects.get(self.pid).requests['video']['resolution'].copy()
        self.call('set_draft',{'kind':'video','request':{'resolution':{'preset':'1080p'}}})
        value=self.projects.get(self.pid).requests['video'];self.assertEqual(value['resolution'],{**before,'preset':'1080p'})
        self.assertEqual((value['resolution']['ratio'],value['resolution']['target_mp'],value['resolution']['ratio_basis']),('9:16',.3,'video'))
        self.assertEqual((value['seed'],value['duration_seconds']),(41,8))
        self.call('set_draft',{'kind':'video','request':{'resolution':{'target_mp':None}}});self.assertIsNone(self.projects.get(self.pid).requests['video']['resolution']['target_mp'])
    def test_queue_prompt_edit_preserves_item_settings_instead_of_main_draft(self):
        self.call('set_draft',{'kind':'image','request':{'prompt':'main','width':768,'height':768}})
        item=self.call('add_item',{'kind':'image','request':{'prompt':'queue','width':512,'height':256,'seed':23}})['added_id']
        self.call('update_item',{'id':item,'entry':{'kind':'image','request':{'prompt':'new'}}})
        value=self.queue.get(self.pid).items[0].request;self.assertEqual((value.width,value.height,value.seed,value.prompt),(512,256,23,'new'))
        self.assertEqual(self.projects.get(self.pid).requests['image']['prompt'],'main')
    def test_video_queue_partial_edit_preserves_photos_and_explicit_kind_change(self):
        path=self.root/'original.png';Image.new('RGB',(16,16)).save(path);saved=self.projects.import_input(self.pid,path)
        item=self.call('add_item',{'kind':'video','request':{'prompt':'photo scene','duration_seconds':8,'start_image_path':'input:0','end_image_path':'input:0','resolution':{'ratio':'9:16','target_mp':.3}}})['added_id']
        self.call('update_item',{'id':item,'entry':{'kind':'video','request':{'resolution':{'ratio':'3:4'}}}})
        value=self.queue.get(self.pid).items[0].request;self.assertEqual((value.start_image_path,value.end_image_path,value.duration_seconds),(saved,saved,8));self.assertEqual(value.resolution.target_mp,.3)
        self.call('update_item',{'id':item,'entry':{'kind':'image','request':{'prompt':'new image','width':256,'height':256}}})
        self.assertEqual(self.queue.get(self.pid).items[0].kind,'image');self.assertTrue(path.exists())
