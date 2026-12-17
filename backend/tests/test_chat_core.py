import json
from pathlib import Path
import tempfile
import threading
import unittest
from genesis.chat.actions import AppActions
from genesis.chat.contracts import ChatAction, ChatSend
from genesis.chat.store import ConversationStore
from genesis.storage.projects import ProjectStore
from genesis.storage.queue import QueueStore
from genesis.jobs.manager import JobManager, BusyError
from genesis.jobs.queue import QueueManager


class ChatCoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.projects=ProjectStore(self.root);self.pid=self.projects.create('chat').id
        self.jobs=JobManager(self.root/'temp',{'image':lambda *args:[],'video':lambda *args:[]},lambda *args:[])
        self.queue=QueueManager(QueueStore(self.projects),self.jobs)
        self.actions=AppActions(self.projects,self.queue,self.jobs)

    def tearDown(self):
        self.queue.shutdown();self.jobs.shutdown();self.tmp.cleanup()

    def call(self,name,payload):
        return self.actions.execute(self.pid,ChatAction(name=name,arguments=json.dumps(payload)))

    def test_conversation_restore_isolation_and_interrupted_no_replay(self):
        store=ConversationStore(self.projects);value=store.get(self.pid);value.state='running';value.active_turn='req1'
        store.append(value,'user','red cup');store.append(value,'action','saved',action='add_item',ok=True)
        restored=ConversationStore(self.projects).get(self.pid)
        self.assertEqual(restored.state,'interrupted');self.assertIn('req1',restored.completed_turns)
        self.assertEqual([m.role for m in restored.messages],['user','action','error'])
        other=self.projects.create('other').id;self.assertEqual(store.get(other).messages,[])

    def test_mixed_drafts_add_edit_sort_remove_and_external_paths(self):
        self.call('set_draft',{'kind':'image','request':{'prompt':'red cup','width':512,'height':512}})
        a=self.call('add_item',{'kind':'image','request':{}})['added_id']
        b=self.call('add_item',{'kind':'video','request':{'prompt':'steam rises','duration_seconds':1}})['added_id']
        self.call('reorder_items',{'ids':[b,a]})
        self.call('update_item',{'id':a,'entry':{'kind':'image','request':{'prompt':'blue cup'}}})
        self.assertEqual([i.kind for i in self.queue.get(self.pid).items],['video','image'])
        self.assertEqual(self.queue.get(self.pid).items[-1].request.prompt,'blue cup')
        with self.assertRaises(ValueError):self.call('add_item',{'kind':'video','request':{'prompt':'x','start_image_path':'D:/outside.png'}})
        with self.assertRaises(ValueError):self.call('add_item',{'kind':'image','request':{'project_id':'other','prompt':'x'}})
        self.call('remove_item',{'id':b});self.assertEqual(len(self.queue.get(self.pid).items),1)

    def test_registered_photos_context_hides_absolute_path_and_busy(self):
        from PIL import Image
        path=self.root/'original.png';Image.new('RGB',(16,16)).save(path);saved=self.projects.import_input(self.pid,path)
        self.call('set_draft',{'kind':'video','request':{'prompt':'transition','start_image_path':'input:0','end_image_path':'input:0'}})
        self.assertEqual(self.projects.get(self.pid).requests['video']['start_image_path'],saved)
        context=json.dumps(self.call('get_state',{}));self.assertNotIn(str(self.root),context)
        self.jobs.reserve_sequence('other')
        with self.assertRaises(BusyError):self.call('generate',{'kind':'image','request':{'prompt':'x'}})
        self.jobs.release_sequence('other');self.assertTrue(path.is_file())

    def test_invalid_action_and_request_id_validation(self):
        with self.assertRaises(ValueError):ChatAction(name='shell',arguments='{}')
        with self.assertRaises(ValueError):ChatSend(request_id='../bad',message='x')
        with self.assertRaises(ValueError):self.call('start_queue',{'override':True})
