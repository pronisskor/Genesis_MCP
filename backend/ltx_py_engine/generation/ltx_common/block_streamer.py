from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Callable, Iterable, Iterator, Sequence

from .memory_budget import MemoryBudgetError
from .memory_types import StreamableBlock
from .runtime_cancellation import GenerationCancelled


class Ltx8GbBlockStreamer:
    """Keep only the approved transformer block window on GPU."""

    def __init__(self, manager: Any) -> None:
        self.manager = manager

    @staticmethod
    def _cancel(cancel_token: dict[str, Any]) -> None:
        if bool(cancel_token.get("cancelled")):
            raise GenerationCancelled("8GB generation cancelled during transformer block streaming")

    def run(
        self,
        blocks: Iterable[StreamableBlock],
        run_block: Callable[[StreamableBlock], None],
        *,
        cancel_token: dict[str, Any],
    ) -> None:
        sequence = tuple(blocks)
        if not sequence:
            return
        decision = self.manager.ensure_gpu_window(
            block_gpu_bytes=[int(block.gpu_bytes) for block in sequence],
            workspace_gpu_bytes=max(int(block.workspace_gpu_bytes) for block in sequence),
        )
        if not decision.accepted:
            raise MemoryBudgetError("; ".join(decision.reasons))
        max_resident = self.manager.policy.max_resident_blocks
        prefetch = self.manager.policy.prefetch_blocks
        resident: list[StreamableBlock] = []

        def load(block: StreamableBlock) -> None:
            if block not in resident:
                while len(resident) >= max_resident:
                    resident.pop(0).move_to_cpu()
                block.move_to_gpu()
                resident.append(block)

        try:
            for index, block in enumerate(sequence):
                self._cancel(cancel_token)
                load(block)
                for offset in range(1, prefetch + 1):
                    if index + offset < len(sequence):
                        load(sequence[index + offset])
                run_block(block)
                self._cancel(cancel_token)
                while len(resident) > max(1, prefetch + 1):
                    resident.pop(0).move_to_cpu()
        finally:
            for block in tuple(resident):
                try:
                    block.move_to_cpu()
                finally:
                    if block in resident:
                        resident.remove(block)
            self.manager.clear_cache()

    @contextmanager
    def forward_hooks(
        self,
        blocks: Sequence[Any],
        *,
        cancel_token: dict[str, Any],
        block_gpu_bytes: Sequence[int] | None = None,
        workspace_gpu_bytes: int = 0,
    ) -> Iterator[None]:
        """Attach real pre/post forward hooks to a transformer block sequence."""
        sequence = tuple(blocks)
        if not sequence:
            yield
            return
        estimates = tuple(block_gpu_bytes or [self._estimate_block_bytes(block) for block in sequence])
        decision = self.manager.ensure_gpu_window(
            block_gpu_bytes=estimates,
            workspace_gpu_bytes=workspace_gpu_bytes,
        )
        if not decision.accepted:
            raise MemoryBudgetError("; ".join(decision.reasons))
        max_resident = self.manager.policy.max_resident_blocks
        prefetch = self.manager.policy.prefetch_blocks
        resident: list[int] = []
        handles: list[Any] = []

        def move(index: int, device: str) -> None:
            block = sequence[index]
            mover = getattr(block, "to", None)
            if not callable(mover):
                raise RuntimeError(f"transformer block {index} cannot move to {device}")
            mover(device)

        def ensure(index: int) -> None:
            if index in resident:
                return
            while len(resident) >= max_resident:
                old = resident.pop(0)
                if old != index:
                    move(old, "cpu")
            move(index, self.manager.device)
            resident.append(index)

        for index, block in enumerate(sequence):
            def before(_module: Any, _args: tuple[Any, ...], *, index: int = index) -> None:
                self._cancel(cancel_token)
                ensure(index)
                for offset in range(1, prefetch + 1):
                    if index + offset < len(sequence):
                        ensure(index + offset)

            def after(_module: Any, _args: tuple[Any, ...], output: Any, *, index: int = index) -> Any:
                self._cancel(cancel_token)
                keep_from = max(0, index - prefetch)
                for loaded in tuple(resident):
                    if loaded < keep_from:
                        move(loaded, "cpu")
                        resident.remove(loaded)
                return output

            handles.append(block.register_forward_pre_hook(before))
            handles.append(block.register_forward_hook(after))
        try:
            yield
        finally:
            for handle in handles:
                try:
                    handle.remove()
                except Exception:
                    pass
            for index in tuple(resident):
                try:
                    move(index, "cpu")
                finally:
                    if index in resident:
                        resident.remove(index)
            self.manager.clear_cache()

    @staticmethod
    def _estimate_block_bytes(block: Any) -> int:
        total = 0
        try:
            for tensor in block.parameters():
                total += int(tensor.numel()) * int(tensor.element_size())
        except Exception:
            pass
        return max(total, 1)


__all__ = ["Ltx8GbBlockStreamer"]
