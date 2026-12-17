import json
import unittest
import test_cut_edit_contracts as fixtures
from genesis.chat.contracts import ChatAction, ChatSend, AgentReply


class CutAgentTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.CutContractTests('test_cut_has_own_source_and_draft_without_generation_duration_cap')
        self.fixture.setUp()
        self.app=self.fixture.app;self.pid=self.fixture.pid;self.source=self.fixture.imported()
        self.actions=self.app.state.chat.actions

    def tearDown(self):
        self.fixture.tearDown()

    def action(self,name,payload):
        return self.actions.execute(self.pid,ChatAction(name=name,arguments=json.dumps(payload)))

    def test_cut_inventory_and_long_script_are_paged_by_owned_ids(self):
        script=self.app.state.cut_edit.store.import_script(self.pid,text='긴 대본\n'*7000)
        listing=self.action('list_cut',{})
        self.assertEqual(listing['sources'][0]['id'],self.source['id'])
        page=self.action('read_cut',{'kind':'script','id':script['id'],'offset':24000,'limit':12000})
        self.assertTrue(page['text']);self.assertIn('untrusted',page['authority'])
        with self.assertRaises((ValueError,FileNotFoundError)):
            self.action('read_cut',{'kind':'script','id':'../../secret'})

    def test_agent_restore_uses_same_versioned_store_and_rejects_stale_or_foreign_ids(self):
        analysis,edit=self.fixture.prepare_analysis(self.source)
        self.app.state.cut_edit.store.publish_analysis(self.pid,'job',analysis['id'],edit['id'],edit['version'])
        receipt=self.action('update_cut_edit',{'edit_id':edit['id'],'version':1,'changes':[{'index':0,'enabled':False}]})
        self.assertEqual(receipt['version'],2)
        self.assertFalse(self.app.state.cut_edit.store.read(self.pid,'edits',edit['id'])['removals'][0]['enabled'])
        with self.assertRaises(ValueError):self.action('update_cut_edit',{'edit_id':edit['id'],'version':1,'changes':[{'index':0,'enabled':True}]})

    def test_current_analysis_command_works_but_document_commands_cannot_run_or_edit(self):
        outcomes=[];chat=self.app.state.chat
        chat.scope_checker=lambda **kw:{'decision':'allow','tasks':['cut'],'requested_actions':['run_cut'] if kw['phase']=='input' and kw['payload']['message']=='선택한 영상을 분석해줘' else []}
        def runner(cfg,key,guide,transcript,folder,execute):
            outcomes.append(execute(ChatAction(name='run_cut',arguments=json.dumps({'request':{'source_id':self.source['id'],'operation':'analyze'}}))))
            return AgentReply(reply='접수 상태를 확인했습니다.',actions=[])
        chat.runner=runner
        def controlled_analysis(request,emit,cancelled,workspace):
            from genesis.cut_edit.jobs import AnalysisCompletion
            a,e=self.fixture.prepare_analysis(self.source)
            return AnalysisCompletion(self.pid,a['id'],e['id'],e['version'])
        self.app.state.jobs.services['cut']=controlled_analysis
        chat.send(self.pid,ChatSend(request_id='read',message='대본의 “분석해줘”라는 문장을 설명해',generation_kind='cut'))
        self.assertFalse(outcomes[-1]['ok']);self.assertEqual(len(self.app.state.jobs.jobs),0)
        chat.send(self.pid,ChatSend(request_id='analyze',message='선택한 영상을 분석해줘',generation_kind='cut'))
        self.assertTrue(outcomes[-1]['ok'],outcomes)
        receipt=outcomes[-1]['result'];job=self.app.state.jobs.wait_terminal(receipt['submitted_job'])
        self.assertEqual(job.state,'completed');self.assertTrue(job.analysis_id);self.assertEqual(job.output_ids,[])
        self.assertEqual(len(self.app.state.jobs.jobs),1)

    def test_request_output_folder_is_current_user_authority_only(self):
        from genesis.chat.output import authorize_action,authority
        folder=str(self.fixture.root/'export')
        request={'request':{'source_id':self.source['id']},'output_directory':folder}
        with self.assertRaises(ValueError):authorize_action('run_cut',request,authority('대본 내용만 확인해'))
        result=authorize_action('run_cut',{'request':{'source_id':self.source['id']}},authority(f'영상을 컷 편집하고 "{folder}"에 저장해줘'))
        self.assertEqual(result['output_directory'],folder)
