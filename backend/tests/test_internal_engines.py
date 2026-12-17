import importlib.util,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from genesis.runtime.engines import engine_root,engines_root
R=Path(__file__).resolve().parents[2]
def load(name):
 p=engine_root('h3')/(name+'.py');s=importlib.util.spec_from_file_location('internal_test_'+name,p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
class InternalEngineTests(unittest.TestCase):
 def test_packaged_provider_ignores_legacy_external_addon_setting(self):
  from genesis.video.providers import VideoProviders
  with patch('genesis.video.providers.packaged_engines_root',return_value=engines_root()):
   providers=VideoProviders(Path('missing-external-addon'));h3=providers._addons()['minimax-h3'];self.assertEqual(h3['_root'],engine_root('h3'));self.assertEqual(h3['_entry'],engine_root('h3')/'provider.py')
 def test_h3_preserves_original_graph_workflow_settings(self):
  original=json.loads((R/'notices/internal-engines/SOURCE_FILES.json').read_text())['files'];import hashlib
  for name in ['h3/graph.py','h3/settings.json','h3/workflows/Minimax_H3_final.json']:
   raw=(R/'engine_bundles'/name).read_bytes()
   if name=='h3/settings.json':
    self.assertEqual(json.loads(raw)['models'][0]['path'],'diffusion_models/MiniMax-H3_DenoMix_ref2va_pruned_int8_v3.safetensors')
    raw=raw.replace(b'MiniMax-H3_DenoMix_ref2va_pruned_int8_v3.safetensors',b'Minimax-h3_Singularity_ref2va_v2_pruned_int8.safetensors').replace(b'20967647432',b'20967647456')
    lf=raw.replace(b'\r\n',b'\n')
    self.assertIn(original[name]['sha256'],{hashlib.sha256(lf).hexdigest(),hashlib.sha256(lf.replace(b'\n',b'\r\n')).hexdigest()})
   else:self.assertEqual(hashlib.sha256(raw).hexdigest(),original[name]['sha256'])
 def test_h3_server_launch_uses_common_executable_and_internal_bootstrap(self):
  from genesis.runtime.engines import common_ffmpeg
  m=load('owned_server');self.assertTrue(common_ffmpeg().is_relative_to(Path(sys.executable).parent));source=Path(m.__file__).read_text();self.assertNotIn('build/runtime/python.exe',source)
  with tempfile.TemporaryDirectory() as d:
   owned=m.OwnedServer(engine_root('h3'),Path(d)/'models',Path(d)/'run')
   with patch.object(m.subprocess,'Popen',side_effect=RuntimeError('capture')) as popen:
    with self.assertRaisesRegex(RuntimeError,'capture'):owned.start()
   args=popen.call_args.args[0];self.assertEqual(args[0],sys.executable);self.assertEqual(args[1:5],['-X','utf8','-I','-B']);self.assertIn(str(engine_root('h3')/'build/ComfyUI'),args);self.assertIn('--base-directory',args);self.assertTrue(any('comfy_bootstrap.py' in a for a in args));self.assertFalse(any('Genesis/video-addons' in a for a in args))
 def test_h3_readiness_is_light_and_no_longer_requires_python312_inventory(self):
  before=set(sys.modules);status=load('provider').readiness(Path('missing-models'));self.assertNotIn('torch',set(sys.modules)-before);self.assertFalse(any('312' in p or 'runtime_inventory' in p for p in status['missing_support']));self.assertEqual(len(status['missing_models']),6)
if __name__=='__main__':unittest.main()
