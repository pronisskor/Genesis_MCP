"""Owned server validation route: validates a graph without queueing or executing it."""
from aiohttp import web
from .checkpoint_nodes import NODE_CLASS_MAPPINGS as _checkpoint_nodes
import asyncio
from pathlib import Path
from uuid import uuid4
import execution
import folder_paths
from server import PromptServer

class GenesisH3VideoDecode:
    """Change the native H3 spatial tile only during its final decode call."""
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'samples': ('LATENT',), 'vae': ('VAE',),
            'tile_size': ('INT', {'default': 384, 'min': 64, 'max': 4096, 'step': 32})}}

    RETURN_TYPES = ('IMAGE',)
    FUNCTION = 'decode'
    CATEGORY = 'Genesis/H3'

    def decode(self, vae, samples, tile_size):
        if type(tile_size) is not int or not 64 <= tile_size <= 4096 or tile_size % 32:
            raise ValueError('Unsupported H3 native video decode tile size.')
        native = getattr(vae, 'first_stage_model', None)
        original = getattr(native, 'tile_size', None)
        if (type(original) is not int or original < 64 or original % 32
                or getattr(native, 'tiling', None) is not True
                or getattr(native, 'tile_overlap_min', None) != 64
                or getattr(native, 'clip_length', None) != 17):
            raise ValueError('The native H3 VAE tile/overlap/temporal contract is incompatible.')
        import nodes
        try:
            native.tile_size = tile_size
            return nodes.VAEDecode().decode(vae, samples)
        finally:
            native.tile_size = original


NODE_CLASS_MAPPINGS = {'GenesisH3VideoDecode': GenesisH3VideoDecode}
NODE_CLASS_MAPPINGS.update(_checkpoint_nodes)
MEDIA_TASKS = {}


@PromptServer.instance.routes.post("/genesis_h3/validate")
async def validate_graph(request):
    payload = await request.json()
    result = await execution.validate_prompt(payload["prompt_id"], payload["prompt"], None)
    return web.json_response({"valid": bool(result[0]), "error": result[1],
                              "outputs": result[2], "node_errors": result[3], "queued": False})


def decode_media(path):
    import av
    video_frames, audio_samples, video_sizes, channels = 0, 0, set(), set()
    with av.open(str(path), options={"err_detect": "explode"}) as container:
        videos = [s for s in container.streams if s.type == "video"]
        audios = [s for s in container.streams if s.type == "audio"]
        if len(videos) != 1 or len(audios) != 1:
            raise ValueError("H3 requires exactly one video and one audio stream")
        fps, sample_rate = float(videos[0].average_rate), int(audios[0].codec_context.sample_rate)
        for packet in container.demux(videos[0], audios[0]):
            for frame in packet.decode():
                if isinstance(frame, av.VideoFrame):
                    video_frames += 1
                    video_sizes.add((frame.width, frame.height))
                    if frame.width > 8192 or frame.height > 8192:
                        raise ValueError("H3 media exceeds its bounded decode contract")
                else:
                    audio_samples += frame.samples
                    channels.add(len(frame.layout.channels))
    if len(video_sizes) != 1 or channels != {2} or not video_frames or not audio_samples:
        raise ValueError("H3 decoded streams are empty or have inconsistent dimensions/stereo channels")
    width, height = next(iter(video_sizes))
    return {"width": width, "height": height, "fps": fps, "frame_count": video_frames,
            "duration_seconds": video_frames / fps, "audio_present": True, "audio_channels": 2,
            "audio_sample_rate": sample_rate, "audio_samples": audio_samples,
            "audio_duration_seconds": audio_samples / sample_rate, "full_video_audio_decode": True}


@PromptServer.instance.routes.post("/genesis_h3/media_start")
async def start_media_validation(request):
    payload = await request.json()
    path = Path(payload["path"]).resolve(strict=True)
    if not path.is_relative_to(Path(folder_paths.get_output_directory()).resolve()):
        raise web.HTTPBadRequest(text="Media path must be inside the owned output folder")
    task_id = uuid4().hex
    MEDIA_TASKS[task_id] = asyncio.create_task(asyncio.to_thread(decode_media, path))
    return web.json_response({"task_id": task_id})


@PromptServer.instance.routes.get("/genesis_h3/media_status/{task_id}")
async def media_validation_status(request):
    task = MEDIA_TASKS.get(request.match_info["task_id"])
    if task is None:
        raise web.HTTPNotFound()
    if not task.done():
        return web.json_response({"done": False})
    try:
        return web.json_response({"done": True, "media": task.result()})
    except BaseException as error:
        return web.json_response({"done": True, "error_type": type(error).__name__, "error": str(error)})
