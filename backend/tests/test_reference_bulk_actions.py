import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from genesis.api.routes_projects import router
from genesis.storage.projects import ProjectStore
from genesis.storage import references
from genesis.storage.shared_references import SharedReferenceStore

class ReferenceBulkTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.root=Path(self.tmp.name)
        self.store=ProjectStore(self.root/'profile')
        self.owner=self.store.create('owner').id;self.other=self.store.create('other').id
        self.source=self.root/'photo.png';Image.new('RGB',(24,32),'blue').save(self.source)
        self.paths=self.store.import_inputs(self.owner,[self.source]*27)
        self.keep=self.store.import_input(self.other,self.source)
        app=FastAPI();app.state.projects=self.store;app.include_router(router)
        self.client=TestClient(app,raise_server_exceptions=False);self.client.__enter__()
        self.route=f'/projects/{self.other}/references'
        self.rows=references.items(self.store,self.owner,limit=100)['items']
        self.targets=[r['id'] for r in self.rows if r['source_project_id']==self.owner]
        self.library=SharedReferenceStore(self.store)
        self.index=self.library.root/'index.json'

    def tearDown(self):self.client.__exit__(None,None,None);self.tmp.cleanup()
    def remove(self,ids):return self.client.post(self.route+'/remove',json={'ids':ids})
    def snapshots(self):
        return {str(p.relative_to(self.root)):hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.root.rglob('*') if p.is_file() and p!=self.index and 'thumbnails' not in p.parts}

    def test_all_selection_covers_pages_and_respects_search_and_folder(self):
        fid=references.save_folder(self.store,self.owner,'target').id
        references.move(self.store,self.owner,self.targets[:25],fid)
        page=self.client.get(self.route,params={'folder_id':fid}).json()
        self.assertEqual(len(page['items']),24)
        answer=self.client.get(self.route+'/selection',params={'folder_id':fid,'q':'photo'})
        self.assertEqual(answer.status_code,200,answer.text)
        self.assertEqual(len(answer.json()['items']),25)
        self.assertEqual({r['id'] for r in answer.json()['items']},set(self.targets[:25]))
        self.assertEqual(self.client.get(self.route+'/selection',params={'q':'missing'}).json()['items'],[])

    def test_bulk_remove_is_global_persistent_and_preserves_sources_and_connected_inputs(self):
        selected=references.select(self.store,self.other,self.targets[0])
        before=self.snapshots()
        response=self.remove(self.targets)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['deleted_count'],27)
        self.assertEqual(self.snapshots(),before)
        self.assertTrue(selected.is_file())
        self.assertEqual(references.items(ProjectStore(self.root/'profile'),self.owner)['total'],1)
        self.assertEqual(self.store.get(self.owner).inputs,self.paths)

    def test_invalid_last_id_does_not_partially_remove_and_empty_is_rejected(self):
        before=self.index.read_bytes()
        self.assertEqual(self.remove([self.targets[0],'ref-missing']).status_code,404)
        self.assertEqual(self.index.read_bytes(),before)
        self.assertEqual(self.remove([]).status_code,422)
        self.assertEqual(self.index.read_bytes(),before)

    def test_duplicate_aliases_and_repeat_removal_are_idempotent(self):
        first=self.client.post(f'/projects/{self.owner}/references/remove',json={'ids':['input:00','input-0','input-00']})
        self.assertEqual(first.status_code,200,first.text)
        self.assertEqual(first.json()['deleted_count'],1)
        again=self.client.post(f'/projects/{self.owner}/references/remove',json={'ids':['input:0']})
        self.assertEqual(again.status_code,200,again.text)
        self.assertEqual(again.json()['deleted_count'],0)
        self.assertEqual(references.items(self.store,self.other,limit=100)['total'],27)

    def test_atomic_save_failure_leaves_original_index_and_allows_retry(self):
        before=self.index.read_bytes()
        with patch.object(SharedReferenceStore,'save',side_effect=OSError('OWNED_SAVE_FAILURE')):
            response=self.remove(self.targets)
        self.assertEqual(response.status_code,500,response.text)
        self.assertEqual(self.index.read_bytes(),before)
        self.assertEqual(self.remove(self.targets).status_code,200)

    def test_old_single_delete_response_remains_compatible(self):
        response=self.client.delete(self.route+'/'+self.targets[0])
        self.assertEqual(response.status_code,200,response.text)
        self.assertTrue(response.json()['deleted'])
        self.assertEqual(response.json()['reference_id'],self.targets[0])
        self.assertEqual(self.client.delete(self.route+'/'+self.targets[0]).status_code,200)

    def test_move_then_delete_over_500_is_one_batch_and_preserves_other_items(self):
        self.store.import_inputs(self.owner,[self.source]*474)
        rows=references.items(self.store,self.owner,limit=1000)['items']
        ids=[r['id'] for r in rows if r['source_project_id']==self.owner]
        self.assertEqual(len(ids),501)
        fid=references.save_folder(self.store,self.other,'501').id
        response=self.client.put(self.route+'/folder',json={'ids':ids,'folder_id':fid})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(references.items(self.store,self.other,folder_id=fid)['total'],501)
        before=self.snapshots()
        self.assertEqual(self.remove(ids).json()['deleted_count'],501)
        self.assertEqual(self.snapshots(),before)
        self.assertEqual(references.items(self.store,self.other)['total'],1)

    def test_invalid_move_keeps_every_assignment(self):
        fid=references.save_folder(self.store,self.other,'unchanged').id
        before=self.index.read_bytes()
        response=self.client.put(self.route+'/folder',json={'ids':[*self.targets,'ref-missing'],'folder_id':fid})
        self.assertEqual(response.status_code,404,response.text)
        self.assertEqual(self.index.read_bytes(),before)
