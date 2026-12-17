from dataclasses import dataclass
import json
from pathlib import Path
import struct

SUPPORT = Path(__file__).resolve().parent / "resources/z-image-turbo"


def inspect_safetensors_header(path: Path) -> dict:
    with Path(path).open("rb") as handle:
        prefix = handle.read(8)
        if len(prefix) != 8:
            raise ValueError("safetensors header is missing")
        size = struct.unpack("<Q", prefix)[0]
        if not 2 <= size <= 64 * 1024 * 1024:
            raise ValueError("safetensors header size is invalid")
        raw = handle.read(size)
        if len(raw) != size:
            raise ValueError("safetensors header is truncated")
        return json.loads(raw)


@dataclass(frozen=True)
class ImageAssets:
    transformer: Path
    text_encoder: Path
    vae: Path
    support: Path
    missing: tuple[str, ...]
    variant: str = "z-image-turbo-fp8-e4m3fn"

    @property
    def ready(self):
        return not self.missing

    @classmethod
    def discover(cls, model_root: Path, support: Path = SUPPORT):
        root = Path(model_root)
        transformer, text, vae = (root / "unet/z_image_turbo_fp8_e4m3fn.safetensors", root / "text_encoders/qwen_3_4b.safetensors", root / "vae/ae.safetensors")
        required_support = ["transformer/config.json", "text_encoder/config.json", "vae/config.json", "scheduler/scheduler_config.json", "tokenizer/tokenizer_config.json", "tokenizer/tokenizer.json"]
        missing = [p.relative_to(root).as_posix() for p in (transformer,text,vae) if not p.is_file()]
        missing += [str(Path(support)/p) for p in required_support if not (Path(support)/p).is_file()]
        return cls(transformer, text, vae, Path(support), tuple(missing))

    def validate_headers(self) -> dict:
        if not self.ready:
            raise ValueError("이미지 모델/설정 준비가 필요합니다: " + ", ".join(self.missing))
        qwen = inspect_safetensors_header(self.text_encoder)
        embedding = qwen.get("model.embed_tokens.weight") or qwen.get("embed_tokens.weight")
        if not embedding or embedding["shape"] != [151936, 2560]:
            raise ValueError("Qwen 모델의 글자 해석 구조가 Z-Image 설정과 다릅니다.")
        vae_config = json.loads((self.support / "vae/config.json").read_text(encoding="utf-8"))
        if (vae_config["scaling_factor"],vae_config["shift_factor"],vae_config["latent_channels"]) != (0.3611,0.1159,16):
            raise ValueError("이미지 복원 모델의 설정이 맞지 않습니다.")
        z = inspect_safetensors_header(self.transformer)
        tensors = {key:value for key,value in z.items() if key != "__metadata__"}
        metadata = z.get("__metadata__", {})
        expected = {"cap_embedder.1.weight":[3840,2560], "layers.0.attention.qkv.weight":[11520,3840], "x_pad_token":[1,3840]}
        if (metadata.get("original_file") != "z_image_turbo_bf16.safetensors"
                or metadata.get("dtype") != "fp8_e4m3fn"
                or len(tensors) != 453
                or any(value["dtype"] != "F8_E4M3" for value in tensors.values())
                or any(tensors.get(key, {}).get("shape") != shape for key,shape in expected.items())):
            raise ValueError("Z-Image Turbo FP8 모델의 형식·키·설정이 맞지 않습니다.")
        return {"qwen_tensor_count":len(qwen)-int("__metadata__" in qwen), "variant":self.variant,
                "vae_scaling_factor":0.3611,"vae_shift_factor":0.1159,"z_tensor_count":len(tensors),
                "storage_dtype":"float8_e4m3fn", "compute_dtype":"bfloat16"}
