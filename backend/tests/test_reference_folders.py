from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from PIL import Image
from fastapi.testclient import TestClient
from scope_fixtures import create_app
from genesis.upscale.media import MediaStore
from genesis.contracts.upscale import UpscaleRequest
from genesis.storage.projects import ProjectStore


class FolderTests(unittest.TestCase):
    def test_image_import_is_reference_and_safe_upscale_source(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);app=create_app(root/'app','test')
            try:
                p=app.state.projects.create('source');file=root/'sample.png';Image.new('RGB',(64,32)).save(file)
                media=MediaStore(app.state.projects);info=media.import_file(p.id,file)
                self.assertTrue(info.id.startswith('input:'))
                self.assertEqual(len(app.state.projects.get(p.id).inputs),1)
                self.assertEqual(media.resolve(p.id,info.id)[1].width,64)
                self.assertIn(info.id,[s.id for s in media.list(p.id)])
                from types import SimpleNamespace
                result=app.state.results.publish(p.id,'test',[SimpleNamespace(path=file,media_type='image/png',metadata={})])[0]
                self.assertEqual(media.resolve(p.id,'result:'+result.id)[1].width,64)
                self.assertTrue(Path(result.path).name.startswith('Genesis_'))
                self.assertEqual(UpscaleRequest(project_id=p.id).target_fps,30)
                other=app.state.projects.create('other')
                with self.assertRaises(ValueError):media.resolve(other.id,info.id)
            finally:app.state.queue.shutdown();app.state.jobs.shutdown()

    def test_folders_move_filter_rename_restart_and_ownership(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);app=create_app(root/'app','test')
            with TestClient(app) as c:
                c.headers['X-Genesis-Token']='test';store=app.state.projects;p=store.create('folders');route=f'/projects/{p.id}'
                for n in range(2):
                    file=root/f'{n}.png';Image.new('RGB',(64,32)).save(file);store.import_input(p.id,file)
                original=list(store.get(p.id).inputs)
                response=c.post(route+'/reference-folders',json={'name':'풍경'})
                self.assertEqual(response.status_code,200,response.text);fid=response.json()['id']
                self.assertEqual(c.post(route+'/reference-folders',json={'name':'풍경'}).status_code,409)
                moved=c.put(route+'/references/folder',json={'ids':['input-00'],'folder_id':fid})
                self.assertEqual(moved.status_code,200,moved.text)
                self.assertEqual(c.get(route+'/references',params={'folder_id':fid}).json()['items'][0]['source_reference_id'],'input-0')
                self.assertEqual(c.get(route+'/references',params={'folder_id':''}).json()['total'],1)
                self.assertEqual(c.put(route+'/reference-folders/'+fid,json={'name':'도시'}).status_code,200)
                self.assertEqual(store.get(p.id).inputs,original)
                from genesis.storage import references
                restored=references.items(ProjectStore(root/'app'),p.id,folder_id=fid)
                self.assertEqual(restored['folders'][0]['name'],'도시')
                self.assertEqual(restored['items'][0]['folder_id'],fid)
                other=store.create('other')
                shared=c.get(f'/projects/{other.id}/references',params={'folder_id':fid})
                self.assertEqual(shared.status_code,200)
                self.assertEqual(shared.json()['items'],restored['items'])
                self.assertEqual(c.put(route+'/references/folder',json={'ids':['input-1','input-999'],'folder_id':fid}).status_code,404)
                self.assertNotIn('input-1',store.get(p.id).reference_folder_assignments)
                self.assertEqual(c.post(route+'/references/input-0/select',json={}).json()['path'],original[0])
                self.assertEqual(c.put(route+'/references/folder',json={'ids':['input-0'],'folder_id':None}).status_code,200)

    def test_previous_media_images_remain_in_reference_library(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);app=create_app(root/'app','test')
            with TestClient(app) as c:
                c.headers['X-Genesis-Token']='test';p=app.state.projects.create('legacy');route=f'/projects/{p.id}'
                media=MediaStore(app.state.projects);directory=media.folder(p.id);directory.mkdir()
                uid='a'*32;file=directory/(uid+'.png');Image.new('RGB',(64,32)).save(file)
                from genesis.upscale.media import inspect_media
                (directory/'media.json').write_text(json.dumps({uid:{'file':file.name,'info':inspect_media(file,'media:'+uid,'old.png').model_dump()}}),encoding='utf-8')
                page=c.get(route+'/references').json();self.assertEqual(page['total'],1)
                selected=c.post(route+'/references/media-'+uid+'/select',json={})
                self.assertEqual(selected.status_code,200,selected.text)
                self.assertEqual(len(selected.json()['project']['inputs']),1)
