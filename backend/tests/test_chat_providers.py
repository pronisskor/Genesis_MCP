import copy
import json
from pathlib import Path
import tempfile
import unittest
from genesis.chat.provider import run, REPLY_SCHEMA
from genesis.prompts.contracts import ConnectionInput
from genesis.prompts.providers import ProviderError, cli_request, parse_cli, cli_failure


class ChatProviderTests(unittest.TestCase):
    def generation_steps(self,payloads,context,provider='codex',source_receipt=None):
        executed=[];steps=iter(payloads)
        def action():
            payload=next(steps,None)
            return {'name':payload.pop('_action','generate'),'arguments':json.dumps(payload)} if payload is not None else None
        def execute(value):
            executed.append(value)
            result={'submitted_job':f'job-{len(executed)}','kind':'video','state':'completed'}
            if source_receipt:result['material_source_identity']=source_receipt
            return {'ok':True,'result':result}
        def cli(*args,**kwargs):
            value=action()
            return json.dumps({'reply':'' if value else '완료','actions':[value] if value else []})
        def http(*args):
            value=action()
            return {'output':[{'type':'function_call','name':'genesis_action','call_id':f'call-{len(executed)}','arguments':json.dumps(value)}]} if value else {'output':[{'type':'message','content':[{'type':'output_text','text':'완료'}]}]}
        cfg=ConnectionInput(provider=provider,mode='agent' if provider=='codex' else 'api',model='fixture')
        reply=run(cfg,None if provider=='codex' else 'fixture','rules',[{'role':'context','content':context}],'.',execute,cli=cli,http=http)
        self.assertEqual(reply.reply,'완료')
        return executed

    def test_generation_number_title_and_empty_request_aliases_submit_once(self):
        context={'materials':[{'id':'m','files':[{'id':'d','kind':'document','sha256':'source-sha'}]}]}
        for provider in ['codex','openai']:
            with self.subTest(provider=provider):
                first={'kind':'video','title':'장면 02','material_source':{'material_id':'m','document_id':'d','number':'02'}}
                repeated={'kind':'video','title':'다른 제목','request':{},'material_source':{'material_id':'m','document_id':'d','number':'2','source_sha256':'source-sha'}}
                executed=self.generation_steps([first,repeated],context,provider)
                self.assertEqual(len(executed),1)

    def test_generation_unique_section_id_and_number_aliases_submit_once(self):
        context={'materials':[{'id':'m','files':[{'id':'d','kind':'document','sha256':'source-sha','sections_total':1,'sections':[{'number':'2','section_id':'scene-two'}]}]}]}
        payloads=[{'kind':'video','material_source':{'material_id':'m','document_id':'d',**source}} for source in [{'number':'02'},{'section_id':'scene-two'}]]
        self.assertEqual(len(self.generation_steps(payloads,context)),1)

    def test_incomplete_scene_index_does_not_guess_number_identity(self):
        context={'materials':[{'id':'m','files':[{'id':'d','kind':'document','sections_total':2,'sections':[{'number':'2','section_id':'scene-two-a'}]}]}]}
        payloads=[{'kind':'video','material_source':{'material_id':'m','document_id':'d',**source}} for source in [{'number':'2'},{'section_id':'scene-two-a'},{'section_id':'scene-two-b'}]]
        self.assertEqual(len(self.generation_steps(payloads,context)),3)

    def test_successful_number_receipt_resolves_section_alias_outside_index_preview(self):
        context={'materials':[{'id':'m','files':[{'id':'d','kind':'document','sha256':'source-sha','sections_total':44,'sections':[]}]}]}
        payloads=[{'kind':'video','material_source':{'material_id':'m','document_id':'d',**source}} for source in [{'number':'44'},{'section_id':'scene-forty-four'}]]
        receipt={'material_id':'m','document_id':'d','source_sha256':'source-sha','number':'44','section_id':'scene-forty-four'}
        self.assertEqual(len(self.generation_steps(payloads,context,source_receipt=receipt)),1)

    def test_generation_distinct_scenes_settings_and_operations_remain_distinct(self):
        context={'materials':[{'id':'m','files':[{'id':'d','kind':'document','sections':[{'number':'2','section_id':'scene-two'},{'number':'3','section_id':'scene-three'}]}]}]}
        source={'material_id':'m','document_id':'d','number':'2'}
        payloads=[{'kind':'video','material_source':source},
                  {'kind':'video','material_source':{**source,'number':'3'}},
                  {'kind':'video','material_source':source,'request':{'duration_seconds':12}},
                  {'_action':'set_draft','kind':'video','material_source':source}]
        executed=self.generation_steps(payloads,context)
        self.assertEqual(len(executed),4)
        self.assertEqual([value.name for value in executed],['generate','generate','generate','set_draft'])

    def test_partition_read_defaults_and_document_aliases_do_not_repeat_execution(self):
        for mode,first,last in [
            ('part',{'mode':'part'},{'mode':'part','part_index':0}),
            ('index',{'mode':'index'},{'mode':'index','offset':0,'limit':24}),
            ('section',{'mode':'section','number':'02'},{'mode':'section','number':'2'}),
        ]:
            with self.subTest(mode=mode):
                calls=[];executed=[]
                def cli(*args,**kwargs):
                    calls.append(True);payload={'material_id':'m',**(first if len(calls)==1 else {'document_id':'d',**last})}
                    return json.dumps({'reply':'','actions':[{'name':'read_material','arguments':json.dumps(payload)}]})
                with self.assertRaisesRegex(ProviderError,'반복'):
                    run(ConnectionInput(provider='codex'),None,'rules',[{'role':'context','content':{'materials':[{'id':'m','files':[{'id':'d','kind':'document'}]}]}}],'.',lambda a:executed.append(a) or {'ok':True},cli=cli)
                self.assertEqual(len(executed),1);self.assertEqual(len(calls),3)

    def test_failed_cli_is_classified_without_exposing_private_subprocess_text(self):
        for detail,expected in [(b'authentication required private-token fixture-user','계정 인증'),(b'unknown model private-token','선택한 모델'),(b'network error bearer private-token','네트워크'),(b'unknown option private-token','설치 버전'),(b'secret fixture-token unclassified','종료 코드 1')]:
            message=cli_failure('antigravity',1,detail)
            self.assertIn(expected,message);self.assertNotIn('private',message);self.assertNotIn('fixture',message);self.assertNotIn('bearer',message)

    def test_native_tool_roundtrips_keep_ids_and_native_content(self):
        action={'name':'get_state','arguments':'{}'}
        fixtures={
            'openai':({'output':[{'type':'reasoning','id':'reason','summary':[]},{'type':'function_call','name':'genesis_action','call_id':'call1','arguments':json.dumps(action)}]}, {'output':[{'type':'message','content':[{'type':'output_text','text':'완료'}]}]}),
            'claude':({'content':[{'type':'text','text':'확인합니다'},{'type':'tool_use','id':'call1','name':'genesis_action','input':action}]}, {'content':[{'type':'text','text':'완료'}]}),
            'gemini':({'candidates':[{'content':{'role':'model','parts':[{'functionCall':{'id':'call1','name':'genesis_action','args':action},'thoughtSignature':'native-signature'}]}}]}, {'candidates':[{'content':{'parts':[{'text':'완료'}]},'finishReason':'STOP'}]}),
        }
        for provider,(first,last) in fixtures.items():
            with self.subTest(provider=provider):
                requests=[];executions=[]
                def http(url,headers,body):
                    requests.append(copy.deepcopy(body));return first if len(requests)==1 else last
                def execute(a):executions.append(a);return {'ok':True,'result':{'queue':[]}}
                cfg=ConnectionInput(mode='api',provider=provider,model='test-model')
                self.assertEqual(run(cfg,'fixture-only','rules',[{'role':'user','content':'처음'}],'.',execute,http=http).reply,'완료')
                self.assertEqual(len(executions),1);self.assertEqual(requests[1]['model'] if provider!='gemini' else cfg.model,'test-model')
                if provider=='openai':
                    self.assertEqual(requests[1]['input'][1:3],first['output']);self.assertEqual(requests[1]['input'][-1]['call_id'],'call1')
                elif provider=='claude':
                    self.assertEqual(requests[1]['messages'][1]['content'],first['content']);self.assertEqual(requests[1]['messages'][2]['content'][0]['tool_use_id'],'call1')
                else:
                    self.assertEqual(requests[1]['contents'][1],first['candidates'][0]['content']);self.assertEqual(requests[1]['contents'][2]['parts'][0]['functionResponse']['id'],'call1')
                self.assertNotIn('fixture-only',json.dumps(requests))

    def test_bad_and_repeated_api_calls_do_not_execute_twice(self):
        responses=[{'output':[{'type':'function_call','name':'genesis_action','call_id':'bad','arguments':'malformed'},
            {'type':'function_call','name':'genesis_action','call_id':'one','arguments':json.dumps({'name':'add_item','arguments':'{"kind":"image","request":{"prompt":"x"}}'})},
            {'type':'function_call','name':'genesis_action','call_id':'two','arguments':json.dumps({'name':'add_item','arguments':'{"request":{"prompt":"x"},"kind":"image"}'})}]},
            {'output':[{'content':[{'type':'output_text','text':'확인'}]}]}]
        bodies=[];executions=[]
        def http(u,h,b):bodies.append(copy.deepcopy(b));return responses.pop(0)
        cfg=ConnectionInput(mode='api',provider='openai',model='test')
        run(cfg,'fixture','rules',[],'.',lambda a:executions.append(a) or {'ok':True},http=http)
        self.assertEqual(len(executions),1)
        self.assertFalse(json.loads(bodies[-1]['input'][-1]['output'])['ok'])

    def test_cli_replays_history_and_action_result_before_final_reply(self):
        responses=[json.dumps({'reply':'넣겠습니다','actions':[{'name':'add_item','arguments':'{"kind":"image","request":{"prompt":"red cup"}}'}]}),json.dumps({'reply':'추가했습니다','actions':[]})]
        seen=[]
        def cli(cfg,key,system,text,folder,*,schema):seen.append((text,schema));return responses.pop(0)
        reply=run(ConnectionInput(provider='codex'),None,'rules',[{'role':'user','content':'빨간 컵'}],'.',lambda a:{'ok':True,'result':{'added_id':'item1'}},cli=cli)
        self.assertEqual(reply.reply,'추가했습니다');self.assertIn('빨간 컵',seen[-1][0]);self.assertIn('item1',seen[-1][0]);self.assertEqual(seen[0][1],REPLY_SCHEMA)
        with self.assertRaises(ProviderError):run(ConnectionInput(provider='codex'),None,'rules',[],'.',lambda a:None,cli=lambda *a,**kw:'not json')

    def test_cli_schema_flags_and_structured_parsers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'schema.json';path.write_text(json.dumps(REPLY_SCHEMA),encoding='utf-8')
            for provider,flag in [('codex','--output-schema'),('claude_agent','--json-schema'),('antigravity','--json-schema')]:
                args,stdin=cli_request(ConnectionInput(provider=provider),'대화',path)
                self.assertIn(flag,args);self.assertIn('대화',stdin)
            reply={'reply':'응답','actions':[]}
            for provider,event in [('claude_agent',{'type':'result','structured_output':reply}),('antigravity',{'event':'result','result':{'status':'SUCCESS','structured_output':reply}})]:
                self.assertEqual(json.loads(parse_cli(provider,json.dumps(event))),reply)

    def test_no_key_and_failed_native_responses(self):
        cfg=ConnectionInput(mode='api',provider='openai',model='test')
        with self.assertRaises(ProviderError):run(cfg,None,'rules',[],'.',lambda a:None)
        with self.assertRaises(ProviderError):run(cfg,'fixture','rules',[],'.',lambda a:None,http=lambda *a:{'status':'incomplete'})
