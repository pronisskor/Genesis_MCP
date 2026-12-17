"""Real CPU media boundaries plus API reservation; no inference models."""
import hashlib
import importlib.util
import subprocess
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import av
import numpy as np
from fastapi.testclient import TestClient
from genesis.api.app import create_app
from genesis.contracts.requests import GeneratedArtifact
from genesis.storage.projects import ProjectStore
from genesis.storage.results import ResultStore
from genesis.upscale.service import ffmpeg_path


def digest(path):
    with Path(path).open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def fixture(folder, name, color='red', tone=440, audio=True, frames=25):
    path = folder / (name + '.mp4')
    command = [str(ffmpeg_path()), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
               '-f', 'lavfi', '-i', f'color=c={color}:s=256x256:r=24:d={frames/24}']
    if audio:
        command += ['-f', 'lavfi', '-i', f'sine=frequency={tone}:sample_rate=48000:duration={frames/24}',
                    '-c:a', 'aac', '-ac', '2']
    command += ['-frames:v', str(frames), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-threads', '2', str(path)]
    subprocess.run(command, check=True, capture_output=True,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return path


class ContinuationTests(unittest.TestCase):
    def implementation(self):
        self.assertIsNotNone(importlib.util.find_spec('genesis.video.continuation'),
                             'last-frame continuation product behavior is missing')
        from genesis.video import continuation
        return continuation

    def test_last_display_frame_and_av_join_keep_original_and_trim_one_frame(self):
        implementation = self.implementation()
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source, segment = fixture(folder, 'source'), fixture(folder, 'segment', 'blue', 880)
            before = digest(source)
            source_info = implementation.scan_video(source, lambda: False, last_frame=folder/'last.png')
            new_info = implementation.scan_video(segment, lambda: False)
            self.assertEqual(source_info['frame_count'], 25)
            from PIL import Image
            with Image.open(folder/'last.png') as image:
                self.assertGreater(np.array(image)[:, :, 0].mean(), 200)
            output, evidence = implementation.append_segment(source, segment, source_info, new_info,
                                                             folder, lambda: False, lambda event: None)
            with av.open(str(output)) as container:
                frames = list(container.decode(video=0))
                self.assertEqual(len(frames), 49)
                self.assertEqual(frames[-1].time, 48/24)
                self.assertGreater(frames[24].to_ndarray(format='rgb24')[:, :, 0].mean(), 200)
                self.assertGreater(frames[25].to_ndarray(format='rgb24')[:, :, 2].mean(), 200)
            with av.open(str(output)) as container:
                samples = np.concatenate([frame.to_ndarray() for frame in container.decode(audio=0)], axis=1).mean(axis=0)
                self.assertGreater(len(samples), 48_000*2)
                for start, frequency in ((.2, 440), (1.3, 880)):
                    part = samples[int(start*48000):int((start+.2)*48000)]
                    peak = np.fft.rfftfreq(len(part), 1/48000)[np.abs(np.fft.rfft(part)).argmax()]
                    self.assertAlmostEqual(peak, frequency, delta=6)
            self.assertEqual(evidence['frame_count'], 49)
            self.assertAlmostEqual(evidence['duration_seconds'], 49/24)
            self.assertEqual(digest(source), before)

    def test_silent_source_keeps_only_its_interval_silent(self):
        implementation = self.implementation()
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)
            source=fixture(folder, 'silent', audio=False)
            segment=fixture(folder, 'audio', tone=880)
            output, _ = implementation.append_segment(source, segment,
                implementation.scan_video(source, lambda: False), implementation.scan_video(segment, lambda: False),
                folder, lambda: False, lambda event: None)
            with av.open(str(output)) as container:
                signal=np.concatenate([f.to_ndarray() for f in container.decode(audio=0)], axis=1)
            self.assertLess(np.abs(signal[:, 10000:20000]).mean(), .0001)
            self.assertGreater(np.abs(signal[:, 65000:75000]).mean(), .01)

    def test_source_id_path_and_sha_are_checked_before_generation(self):
        implementation = self.implementation()
        with TemporaryDirectory() as tmp:
            root=Path(tmp); projects=ProjectStore(root/'data'); project=projects.create('여행')
            source=fixture(root, 'source')
            result=ResultStore(projects).publish(project.id, 'a'*32, [GeneratedArtifact(path=source,media_type='video/mp4')])[0]
            found=implementation.resolve_source(projects, project.id, result.id)
            self.assertEqual(found[0], Path(result.path).resolve())
            other=projects.create('다른 프로젝트')
            with self.assertRaises(ValueError):implementation.resolve_source(projects,other.id,result.id)
            Path(result.path).write_bytes(b'changed')
            with self.assertRaises(ValueError):implementation.resolve_source(projects,project.id,result.id)
            project=projects.get(project.id); project.results[0].path=str(source); projects.save(project)
            with self.assertRaises(ValueError):implementation.resolve_source(projects,project.id,result.id)

    def test_service_uses_exact_source_dimensions_and_preserves_seed_and_negative(self):
        implementation = self.implementation()
        from genesis.contracts.requests import VideoContinuationRequest
        from genesis.video.adapter import build_engine_request
        with TemporaryDirectory() as tmp:
            root=Path(tmp); projects=ProjectStore(root/'data'); project=projects.create('프로젝트')
            source=fixture(root, 'source')
            result=ResultStore(projects).publish(project.id,'a'*32,[GeneratedArtifact(path=source,media_type='video/mp4')])[0]
            workspace=root/'work'; workspace.mkdir()
            observed=[]
            def generate(request, emit, cancelled, folder):
                observed.append(build_engine_request(request,job_id='owned'))
                path=fixture(folder,'new','blue',880)
                return [GeneratedArtifact(path=path,media_type='video/mp4',metadata={'stageSeeds':['190','75','46']})]
            request=VideoContinuationRequest(project_id=project.id,source_result_id=result.id,prompt='Continue moving',
                                             negative_prompt='do not turn',duration_seconds=1,seed=190)
            artifacts=implementation.ContinuationService(projects,generate).generate(request,lambda event:None,lambda:False,workspace)
            inputs=observed[0]['inputs']
            self.assertEqual((inputs['width'],inputs['height'],inputs['fps']),(256,256,24))
            self.assertEqual((inputs['seed'],inputs['negative_prompt'],inputs['image_condition_strength']),(190,'do not turn',1))
            self.assertEqual(inputs['video_mode'],'i2v')
            self.assertEqual(inputs.get('image_preprocess_profile'), 'continuation-source-geometry-v1')
            self.assertEqual(inputs['image_interpolation'], 'bilinear')
            self.assertEqual(artifacts[0].metadata['continuation']['source_sha256'],result.sha256)
            new=ResultStore(projects).publish(project.id,'b'*32,artifacts)[0]
            self.assertIn('Genesis_Ext_002.mp4',Path(new.path).name)
            self.assertEqual(digest(result.path),result.sha256)

    def test_cancel_scan_raises_and_api_busy_uses_video_reservation(self):
        implementation=self.implementation()
        from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled
        with TemporaryDirectory() as tmp:
            root=Path(tmp); source=fixture(root,'source')
            with self.assertRaises(EngineCancelled):implementation.scan_video(source,lambda:True)
            app=create_app(root/'data','cpu-test-session')
            with TestClient(app) as client:
                headers={'X-Genesis-Token':'cpu-test-session'}
                project=app.state.projects.create('시험')
                result=app.state.results.publish(project.id,'a'*32,[GeneratedArtifact(path=source,media_type='video/mp4')])[0]
                entered=threading.Event()
                def waiting(request,emit,cancelled,folder):
                    entered.set()
                    app.state.jobs.cancels[app.state.jobs.active_id].wait(5)
                    raise EngineCancelled()
                app.state.jobs.services['video']=waiting
                body={'project_id':project.id,'source_result_id':result.id,'prompt':'Continue','duration_seconds':1}
                response=client.post('/jobs/video/continue',json=body,headers=headers)
                self.assertEqual(response.status_code,200,response.text)
                job=response.json(); self.assertEqual(job['kind'],'video'); self.assertTrue(entered.wait(1))
                self.assertEqual(client.post('/jobs/video/continue',json=body,headers=headers).status_code,409)
                client.post('/jobs/'+job['id']+'/cancel',json={},headers=headers)
                self.assertEqual(app.state.jobs.wait_terminal(job['id']).state,'cancelled')
                self.assertEqual(digest(result.path),result.sha256)
                self.assertFalse((root/'data/temp'/job['id']).exists())
                def generated(request,emit,cancelled,folder):
                    return [GeneratedArtifact(path=fixture(folder,'new','blue',880),media_type='video/mp4')]
                app.state.jobs.services['video']=implementation.ContinuationService(app.state.projects,generated).generate
                retried=client.post('/jobs/video/continue',json=body,headers=headers)
                self.assertEqual(retried.status_code,200,retried.text)
                completed=app.state.jobs.wait_terminal(retried.json()['id'])
                self.assertEqual(completed.state,'completed',completed.error)
                stored=app.state.projects.get(project.id).results[-1]
                self.assertIn('Genesis_Ext_002.mp4',Path(stored.path).name)
                self.assertGreater(stored.metadata['generation_timing']['request_to_saved_seconds'],0)
                self.assertFalse((root/'data/temp'/completed.id).exists())
                self.assertEqual(digest(result.path),result.sha256)

    def test_changed_source_during_generation_fails_without_publishing_and_can_retry(self):
        implementation=self.implementation()
        from genesis.contracts.requests import VideoContinuationRequest
        from genesis.jobs.manager import JobManager
        with TemporaryDirectory() as tmp:
            root=Path(tmp); projects=ProjectStore(root/'data'); project=projects.create('보존')
            source=fixture(root,'source'); results=ResultStore(projects)
            original=results.publish(project.id,'a'*32,[GeneratedArtifact(path=source,media_type='video/mp4')])[0]
            owned=Path(original.path); original_bytes=owned.read_bytes(); mutate=[True]
            def generated(request,emit,cancelled,folder):
                segment=fixture(folder,'new','blue',880)
                if mutate[0]:owned.write_bytes(b'user replacement during generation')
                return [GeneratedArtifact(path=segment,media_type='video/mp4')]
            manager=JobManager(root/'data/temp',{'video':implementation.ContinuationService(projects,generated).generate},
                               results.publish,results.remove_job_results,timing_publisher=results.record_timing)
            request=VideoContinuationRequest(project_id=project.id,source_result_id=original.id,prompt='Continue',duration_seconds=1)
            try:
                failed=manager.wait_terminal(manager.submit('video',project.id,request).id)
                self.assertEqual(failed.state,'failed');self.assertIn('원본 영상이 변경',failed.error)
                self.assertEqual(len(projects.get(project.id).results),1)
                self.assertEqual(owned.read_bytes(),b'user replacement during generation')
                self.assertFalse((root/'data/temp'/failed.id).exists())
                owned.write_bytes(original_bytes);mutate[0]=False
                completed=manager.wait_terminal(manager.submit('video',project.id,request).id)
                self.assertEqual(completed.state,'completed',completed.error)
                self.assertEqual(digest(owned),original.sha256)
            finally:manager.shutdown()


if __name__ == '__main__':unittest.main()
