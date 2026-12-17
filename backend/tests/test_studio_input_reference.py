import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from PIL import Image
from fastapi.testclient import TestClient
from scope_fixtures import create_app, allow_scope
from genesis.chat.contracts import AgentReply, ChatAction, ChatSend
from genesis.chat.intent import allowed_actions


class StudioReferenceTests(unittest.TestCase):
    def test_legacy_pagination_search_thumbnail_and_results(self):
        with TemporaryDirectory() as folder:
            root=Path(folder); app=create_app(root/'app','test')
            with TestClient(app) as c:
                c.headers['X-Genesis-Token']='test'
                p=app.state.projects.create('References'); route=f'/projects/{p.id}'
                for n in range(27):
                    file=root/f'flower-{n:02}.png';Image.new('RGB',(1200,600),(n,100,200)).save(file)
                    app.state.projects.import_input(p.id,file)
                response=c.get(route+'/references?limit=24').json()
                self.assertEqual(response['total'],27); self.assertEqual(len(response['items']),24)
                self.assertEqual(response['items'][0]['name'],'flower-26.png')
                self.assertEqual(len(c.get(route+'/references?offset=24&limit=24').json()['items']),3)
                found=c.get(route+'/references?q=flower-03').json()['items'];self.assertEqual(len(found),1)
                image=c.get(route+'/references/'+found[0]['id']+'/thumbnail')
                self.assertEqual(image.status_code,200)
                from io import BytesIO
                with Image.open(BytesIO(image.content)) as im:self.assertLessEqual(max(im.size),256);self.assertEqual(im.width/im.height,2)
                self.assertEqual(c.get(route+'/references?limit=1000').status_code,422)
                self.assertEqual(c.get(route+'/references/result-unknown/thumbnail').status_code,404)
                saved=app.state.projects.get(p.id)
                raw=saved.model_dump(mode='json');raw.pop('input_metadata')
                app.state.projects.directory(p.id).joinpath('project.json').write_text(json.dumps(raw),encoding='utf8')
                self.assertEqual(len(c.get(route+'/references').json()['items']),24)
                self.assertEqual(app.state.projects.get(p.id).inputs,saved.inputs)

    def test_original_prompt_pair_and_photo_roles_for_actions(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);app=create_app(root/'app','test')
            try:
                p=app.state.projects.create('Pair')
                photos=[]
                for n in range(2):
                    file=root/f'{n}.png';Image.new('RGB',(64,64)).save(file);photos.append(app.state.projects.import_input(p.id,file))
                pair={'kind':'video','title':'A','text':'  [SHOT] A\n[ACTION] six seconds  ','negative_prompt':'  distortion, camera shake\nwrong pose  '}
                app.state.chat.runner=lambda *a,**kw:AgentReply(reply='프롬프트입니다.',actions=[],prompt_blocks=[pair])
                view=app.state.chat.send(p.id,ChatSend(request_id='first',message='프롬프트 작성',attachments=[{'reference':'input:0','role':'start'},{'reference':'input:1','role':'end'}]))
                original=view.conversation.messages[-1]
                def run(cfg,key,guide,transcript,folder,execute,**kw):
                    payload={'kind':'video','prompt_source':{'message_id':original.id,'block_index':0},'request':{'duration_seconds':6}}
                    answer=execute(ChatAction(name='add_item',arguments=json.dumps(payload)))
                    self.assertTrue(answer['ok'],answer)
                    return AgentReply(reply='추가했습니다.',actions=[])
                app.state.chat.runner=run
                app.state.chat.send(p.id,ChatSend(request_id='second',message='프롬프트와 사진 그대로 목록에 추가해.'))
                request=app.state.queue.get(p.id).items[0].request
                self.assertEqual(request.prompt,pair['text']);self.assertEqual(request.negative_prompt,pair['negative_prompt'])
                self.assertEqual((request.start_image_path,request.end_image_path),tuple(photos))
                self.assertFalse(app.state.jobs.jobs)
                self.assertIn('generate',allowed_actions('프롬프트와 사진 그대로 입력해서 생성 진행해.'))
                self.assertNotIn('generate',allowed_actions('프롬프트만 작성해.'))
                from unittest.mock import patch
                from types import SimpleNamespace
                received=[]
                def submit(kind,project_id,request,**kwargs):
                    received.append(request);kwargs['on_reserved']()
                    return SimpleNamespace(id='cpu-job',state='queued')
                def generate(cfg,key,guide,transcript,folder,execute,**kw):
                    payload={'kind':'video','prompt_source':{'message_id':original.id,'block_index':0},'request':{'duration_seconds':6}}
                    self.assertTrue(execute(ChatAction(name='generate',arguments=json.dumps(payload)))['ok'])
                    return AgentReply(reply='생성 요청을 접수했습니다.',actions=[])
                app.state.chat.runner=generate
                with patch.object(app.state.jobs,'submit',side_effect=submit):
                    app.state.chat.send(p.id,ChatSend(request_id='third',message='프롬프트와 사진 그대로 입력해서 생성 진행해.'))
                self.assertEqual(received[0].prompt,pair['text']);self.assertEqual(received[0].negative_prompt,pair['negative_prompt'])
                self.assertEqual((received[0].start_image_path,received[0].end_image_path),tuple(photos))
                self.assertEqual(received[0].duration_seconds,6)
                with TestClient(app) as c:
                    c.headers['X-Genesis-Token']='test'
                    draft={'project_id':p.id,'prompt':pair['text'],'negative_prompt':pair['negative_prompt']}
                    self.assertEqual(c.put(f'/projects/{p.id}/draft/video',json=draft).status_code,200)
                    self.assertEqual(app.state.projects.get(p.id).requests['video']['prompt'],pair['text'])
            finally:app.state.queue.shutdown();app.state.jobs.shutdown()

    def test_reference_selection_owned_result_and_foreign_path_denied(self):
        from genesis.contracts.projects import ResultRecord
        with TemporaryDirectory() as folder:
            root=Path(folder);app=create_app(root/'app','test')
            with TestClient(app) as c:
                c.headers['X-Genesis-Token']='test';p=app.state.projects.create('Results')
                results=app.state.projects.directory(p.id)/'results';results.mkdir()
                image=results/'made.png';Image.new('RGB',(64,128)).save(image)
                p.results=[ResultRecord(id='made',job_id='test',path=str(image),media_type='image/png',size_bytes=image.stat().st_size,sha256='test',created_at=p.created_at)]
                app.state.projects.save(p);route=f'/projects/{p.id}/references'
                items=c.get(route).json()['items'];self.assertEqual(items[0]['source'],'result')
                selected=c.post(route+'/result-made/select').json()
                self.assertTrue(Path(selected['path']).is_file());self.assertTrue(image.is_file())
                p=app.state.projects.get(p.id);p.inputs.append(str(root/'outside.png'));Image.new('RGB',(64,64)).save(root/'outside.png');app.state.projects.save(p)
                self.assertEqual(c.get(route+'/input-1/thumbnail').status_code,422)


if __name__=='__main__':unittest.main()
