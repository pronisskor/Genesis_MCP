from __future__ import annotations

from pathlib import Path
from typing import Any


def cleanup_final_output(path: Path, outcome: dict[str, Any]) -> tuple[bool, tuple[str, ...]]:
    """Remove an unverified final result for every non-success terminal/attempt outcome."""

    if str(outcome.get("state") or "") == "succeeded":
        return False, ()
    target = Path(path)
    if not target.exists():
        return False, ()
    try:
        target.unlink()
    except OSError:
        return False, ("LTX_FINAL_OUTPUT_CLEANUP_FAILED",)
    return True, ()


__all__ = ["cleanup_final_output"]
