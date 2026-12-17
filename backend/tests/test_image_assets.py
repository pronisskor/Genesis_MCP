import json
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from genesis.image.assets import inspect_safetensors_header, ImageAssets


class ImageAssetTests(unittest.TestCase):
    def test_header_inspection_reads_metadata_without_weight_body(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "qwen.safetensors"
            header = json.dumps({"model.embed_tokens.weight": {"dtype": "BF16", "shape": [151936, 2560], "data_offsets": [0, 777]} }).encode()
            path.write_bytes(struct.pack("<Q", len(header)) + header)
            inspected = inspect_safetensors_header(path)
            self.assertEqual(inspected["model.embed_tokens.weight"]["shape"], [151936, 2560])

    def test_absent_assets_are_reported_without_creating_folders(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "models"
            assets = ImageAssets.discover(root, Path(tmp) / "support")
            self.assertFalse(assets.ready)
            self.assertIn("text_encoders/qwen_3_4b.safetensors", " ".join(assets.missing))
            self.assertFalse(root.exists())

    def test_impossible_header_length_is_rejected_before_body_read(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.safetensors"
            path.write_bytes(struct.pack("<Q", 2**40))
            with self.assertRaises(ValueError):
                inspect_safetensors_header(path)

    def test_fused_z_attention_maps_to_all_three_real_weights(self):
        import torch
        from genesis.image.loader import convert_z_state
        fused = torch.arange(12).reshape(6, 2)
        source = {"layers.0.attention.qkv.weight": fused}
        converted = convert_z_state(source)
        self.assertEqual(converted["layers.0.attention.to_q.weight"].tolist(), [[0, 1], [2, 3]])
        self.assertEqual(converted["layers.0.attention.to_k.weight"].tolist(), [[4, 5], [6, 7]])
        self.assertEqual(converted["layers.0.attention.to_v.weight"].tolist(), [[8, 9], [10, 11]])
        self.assertIn("layers.0.attention.qkv.weight", source)
