# MiniGene internal engines

These are private, code-only copies of the previously configured Qwen ComfyUI core and the existing H3 addon/core/custom nodes. ComfyUI is GPL-3.0; its LICENSE is preserved at each core root. Each custom node retains its own upstream license/notice files. MiniGene-specific interpreter/path adapters are described in the work record and do not change model sampling graphs.

SOURCE_FILES.json records the original bytes, upstream core commits, paths relative to each original root, and hashes before adapter changes. Model weights and the H3 Python environment are not included. The cp313 Qwen child-only dependency licenses and sources remain in ../qwen-common-python; the same verified libraries are used by the internal H3 child. Common Python and torch remain unchanged.
