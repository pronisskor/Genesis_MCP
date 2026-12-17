"""Owned CPU provider on the real create_app/CacheAwareJobs path; no inference model."""
import argparse, json, os, socket, sys, threading, time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('code')
parser.add_argument('--data-root', required=True)
parser.add_argument('--mcp-connection')
parser.add_argument('--model-root')
parser.add_argument('--installation-root')
args = parser.parse_args()
sys.path.insert(0, args.code)
import uvicorn
from PIL import Image
from genesis.api.app import create_app
from genesis.runtime.generation import context_from_environment
from genesis.runtime.server import attach_mcp_lifecycle, hold_backend_process_lease, mcp_connection_record
from genesis.contracts.requests import GeneratedArtifact
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled

installation = Path(args.code).resolve().parent
hold_backend_process_lease(installation)
token = os.environ['GENESIS_SESSION_TOKEN']
identity = os.environ['GENESIS_MCP_INSTALLATION_ID']
publish = mcp_connection_record(args.data_root, args.mcp_connection, token, identity)
app = create_app(Path(args.data_root), token, model_root=Path(args.model_root) if args.model_root else None,
                 runtime=context_from_environment())

def image(request, emit, cancelled, workspace):
    workspace.mkdir(parents=True, exist_ok=True)
    emit({'stage': 'fixture-only', 'progress': 0.2})
    deadline = time.monotonic() + 90
    while not (Path(args.data_root) / 'release-fixture-job').exists():
        if cancelled():
            raise EngineCancelled()
        if time.monotonic() > deadline:
            raise RuntimeError('The owned lifecycle fixture was not released.')
        time.sleep(0.03)
    file = workspace / 'cpu-fixture.png'
    Image.new('RGB', (request.width, request.height), (20, 30, 40)).save(file)
    return [GeneratedArtifact(path=file, media_type='image/png', metadata={'fixture_only': True})]

app.state.jobs.services['image'] = image

@app.get('/fixture/metrics', include_in_schema=False)
def metrics():
    jobs = app.state.jobs
    return {'pid': os.getpid(), 'manager': type(jobs).__name__,
            'same_queue_manager': app.state.queue.jobs is jobs,
            'same_voice_manager': app.state.tts.jobs is jobs,
            'same_music_manager': app.state.music.jobs is jobs,
            'gpu_worker_threads': len([t for t in threading.enumerate() if t.name.startswith('genesis-generation')])}

with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
    sock.bind(('127.0.0.1', 0)); sock.listen(128)
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, access_log=False, log_level='warning'))
    attach_mcp_lifecycle(app, identity, lambda: setattr(server, 'should_exit', True))
    publish(port)
    print(json.dumps({'event': 'listening', 'port': port}), flush=True)
    server.run(sockets=[sock])

