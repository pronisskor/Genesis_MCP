"""Small CPU previews of existing H3 results; never imports a generation engine."""
import asyncio
import hashlib
import os
from pathlib import Path
import subprocess
from uuid import uuid4

from starlette.concurrency import run_in_threadpool


class H3ResultPreviewCache:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.slots = asyncio.Semaphore(2)
        self.pending: dict[str, asyncio.Task] = {}

    @staticmethod
    def key(project_id: str, result, source: Path) -> str:
        stat = source.stat()
        value = f'h3-jpeg-v1:{project_id}:{result.id}:{result.sha256}:{stat.st_size}:{stat.st_mtime_ns}'
        return hashlib.sha256(value.encode()).hexdigest()

    async def get(self, key: str, source: Path) -> Path:
        destination = self.root / f'{key}.jpg'
        if destination.is_file() and destination.stat().st_size:
            return destination
        task = self.pending.get(key)
        if task is None:
            if len(self.pending) >= 48:
                raise RuntimeError('Preview queue is full')
            task = asyncio.create_task(self._produce(source, destination))
            self.pending[key] = task
            def done(completed):
                self.pending.pop(key, None)
                if not completed.cancelled():
                    completed.exception()  # Consume an error if the requesting window closed.
            task.add_done_callback(done)
        return await asyncio.shield(task)

    async def _produce(self, source: Path, destination: Path) -> Path:
        async with self.slots:
            await run_in_threadpool(self.extract, source, destination)
        return destination

    @staticmethod
    def extract(source: Path, destination: Path):
        import imageio_ffmpeg
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(f'{destination.stem}.{uuid4().hex}.jpg')
        try:
            subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-hide_banner', '-loglevel', 'error',
                            '-threads', '1', '-i', str(source), '-frames:v', '1', '-an',
                            '-vf', 'scale=384:216:force_original_aspect_ratio=decrease:force_divisible_by=2',
                            '-threads', '1', '-q:v', '4', '-y', str(temporary)],
                           check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE, timeout=20,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            if not temporary.is_file() or temporary.stat().st_size < 4:
                raise RuntimeError('No preview frame')
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
