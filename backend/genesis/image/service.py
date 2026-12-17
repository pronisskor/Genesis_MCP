from pathlib import Path
from uuid import uuid4
from PIL import Image
from genesis.contracts.requests import GeneratedArtifact, ImageRequest
from genesis.image.loader import ImageLoader
from genesis.image.assets import SUPPORT
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled


class ImageService:
    def __init__(self, *, model_root: Path, workspace: Path, support: Path = SUPPORT, loader=None):
        self.workspace = Path(workspace)
        self.loader = loader or ImageLoader(model_root, support)

    def generate(self, request: ImageRequest, emit, is_cancelled) -> list[GeneratedArtifact]:
        if is_cancelled():
            raise EngineCancelled("이미지 생성이 취소됐습니다.")
        outputs = []
        self.workspace.mkdir(parents=True, exist_ok=True)
        try:
            for index,image in enumerate(self.loader.generate(request, emit, is_cancelled)):
                if is_cancelled():
                    raise EngineCancelled()
                output = self.workspace / (uuid4().hex + ".png")
                image.save(output, format="PNG")
                outputs.append(GeneratedArtifact(path=output,media_type="image/png",metadata={
                    "prompt":request.prompt,"seed":(request.seed+index) % 2**64,"width":request.width,"height":request.height,
                    "num_steps":request.num_steps,"variant":image.info.get("genesis_model_variant", "fixture")}))
                with Image.open(output) as verified:
                    verified.verify()
                if is_cancelled():
                    raise EngineCancelled()
            if len(outputs) != request.num_images:
                raise ValueError("요청한 이미지 수와 생성 결과 수가 다릅니다.")
            return outputs
        except BaseException:
            for artifact in outputs:
                artifact.path.unlink(missing_ok=True)
            raise
        finally:
            self.loader.release()
