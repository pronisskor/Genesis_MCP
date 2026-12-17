"""Lifecycle regressions on the real application managers, CPU calculations only."""
import test_mcp_adapters as adapter_tests
import test_mcp_authorization as authorization_tests

# These inherited tests exercise the repaired provider lifecycle and production
# dispatch after its GUI integration; no alternate executor is constructed.
class LifecycleRegressionTests(adapter_tests.McpAdapterTests):
    def test_copy_then_generate_a_then_delete_b(self):
        self.ready_fixture();self.h3_contract_fixture()
        self.call('genesis_assets',dict(action='import',project_id=self.b.id,request_key='source-photo',kind='image',root_id='chosen',relative_path='photo.png'))
        self.call('genesis_queue',dict(action='add',project_id=self.b.id,request_key='source-cut',entry={'kind':'video','title':'C15','request':{'model_id':'minimax-h3','prompt':'retained','duration_seconds':3,'reference_image_paths':['input:0']}}))
        self.call('genesis_queue',dict(action='copy',project_id=self.b.id,target_project_id=self.a.id,position='back',request_key='copy-before-generate'))
        generated=self.call('genesis_submit',self.image_args('generate-after-copy'));self.assertEqual(self.app.state.jobs.wait_terminal(generated['job_id']).state,'completed')
        result=self.app.state.projects.get(self.a.id).results[0]
        from pathlib import Path
        before=Path(result.path).read_bytes();self.assertEqual(self.client.delete('/projects/'+self.b.id).status_code,200)
        self.assertEqual(Path(result.path).read_bytes(),before);self.assertTrue(Path(self.app.state.projects.get(self.a.id).inputs[0]).is_file())

def load_tests(loader,tests,pattern):
    tests.addTests(loader.loadTestsFromTestCase(authorization_tests.McpAuthorizationTests))
    return tests
