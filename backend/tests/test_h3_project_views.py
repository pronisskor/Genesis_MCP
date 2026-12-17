import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from genesis.operations.projects import AgentProjectStore
from genesis.contracts.projects import ResultRecord
from genesis.storage.h3_project_views import H3ProjectViews


class H3ProjectViewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.store=AgentProjectStore(Path(self.tmp.name))
        self.a=self.store.create('A');self.b=self.store.create('B')
        self.a.requests={'video':{'model_id':'minimax-h3','resolution':{'source_size_explicit':True}}}
        self.a.results=[ResultRecord(id=f'{i:032x}',job_id=f'{i+1:032x}',path=str(self.store.directory(self.a.id)/'results'/f'{i}.mp4'),
            media_type='video/mp4',size_bytes=0,sha256='0'*64,created_at=self.a.created_at,metadata={'model_id':'minimax-h3','width':640,'height':384}) for i in range(5000)]
        self.store.save(self.a);self.cache=H3ProjectViews(self.store)
    def tearDown(self):self.tmp.cleanup()
    def test_5000_rows_use_one_record_read_for_summary_pages_and_thumbnail_lookup(self):
        with patch.object(self.store,'get',wraps=self.store.get) as get:
            first=self.cache.view(self.a.id)
            second=self.cache.view(self.a.id,24)
            for row in first['results']:self.cache.snapshot(self.a.id)['results'][row['id']]
            self.assertEqual(get.call_count,1)
        self.assertEqual(first['h3_results_total'],5000)
        self.assertEqual(len(first['results']),24)
        self.assertEqual(first['results'][-1]['id'],f'{4999:032x}')
        self.assertTrue(set(r['id'] for r in first['results']).isdisjoint(r['id'] for r in second['results']))
        summaries=self.cache.summaries()['projects']
        self.assertTrue(all(not row['results'] for row in summaries))
    def test_write_invalidates_view_and_does_not_drop_other_project(self):
        old=self.cache.view(self.a.id)
        self.store.save_request(self.a.id,'video',{'model_id':'minimax-h3','prompt':'new','resolution':{'source_size_explicit':True}})
        new=self.cache.view(self.a.id)
        self.assertNotEqual(old['h3_revision'],new['h3_revision'])
        self.assertEqual(new['requests']['video']['prompt'],'new')
        self.store.delete(self.b.id)
        with self.assertRaises(FileNotFoundError):self.cache.view(self.b.id)
        self.assertEqual(self.cache.view(self.a.id)['h3_results_total'],5000)
    def test_returned_draft_cannot_mutate_cached_record(self):
        view=self.cache.view(self.a.id);view['requests']['video']['prompt']='external'
        self.assertNotIn('prompt',self.cache.view(self.a.id)['requests']['video'])
    def test_mismatched_manifest_id_is_rejected(self):
        from genesis.storage.projects import atomic_json
        value=self.a.model_dump(mode='json');value['id']=self.b.id
        atomic_json(self.store.directory(self.a.id)/'project.json',value)
        with self.assertRaisesRegex(ValueError,'일치'):self.cache.view(self.a.id)
    def test_shared_image_results_are_not_lost_when_video_history_is_paged(self):
        image=self.a.results[0].model_copy(update={'id':'image-result','media_type':'image/png','metadata':{'model_id':'z-image'}})
        self.a.results.append(image);self.store.save(self.a)
        view=self.cache.view(self.a.id)
        self.assertEqual(len(view['results']),25)
        self.assertEqual(view['h3_results_total'],5000)
        self.assertIn('image-result',[row['id'] for row in view['results']])

if __name__=='__main__':unittest.main()
