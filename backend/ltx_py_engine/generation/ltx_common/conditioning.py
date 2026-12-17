from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class LtxImageCondition:
    role: str
    source: str
    strength: float


@dataclass(frozen=True, slots=True)
class LtxConditioningPlan:
    mode: str
    images: tuple[LtxImageCondition, ...]


class ConditioningStrategy(Protocol):
    mode: str

    def build(self, inputs: dict[str, Any]) -> LtxConditioningPlan: ...


def _required_text(inputs: dict[str, Any], key: str) -> str:
    value = inputs.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{key} is required")
    return value.strip()


def _strength(inputs: dict[str, Any], key: str, default: float) -> float:
    value = inputs.get(key, default)
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= float(value) <= 1:
        raise ValueError(f"{key} must be from 0 to 1")
    return float(value)


class T2VConditioning:
    mode = "t2v"

    def build(self, inputs: dict[str, Any]) -> LtxConditioningPlan:
        if inputs.get("input_image") or inputs.get("end_image"):
            raise ValueError("t2v does not accept image conditioning")
        return LtxConditioningPlan(mode=self.mode, images=())


class I2VConditioning:
    mode = "i2v"

    def build(self, inputs: dict[str, Any]) -> LtxConditioningPlan:
        start = _required_text(inputs, "input_image")
        if inputs.get("end_image"):
            raise ValueError("i2v does not accept end_image")
        return LtxConditioningPlan(
            mode=self.mode,
            images=(
                LtxImageCondition(
                    role="start",
                    source=start,
                    strength=_strength(inputs, "start_image_strength", 0.9),
                ),
            ),
        )


class StartEndConditioning:
    mode = "start_end"

    def build(self, inputs: dict[str, Any]) -> LtxConditioningPlan:
        start = _required_text(inputs, "input_image")
        end = _required_text(inputs, "end_image")
        return LtxConditioningPlan(
            mode=self.mode,
            images=(
                LtxImageCondition(
                    role="start",
                    source=start,
                    strength=_strength(inputs, "start_image_strength", 0.9),
                ),
                LtxImageCondition(
                    role="end",
                    source=end,
                    strength=_strength(inputs, "end_image_strength", 0.9),
                ),
            ),
        )


class ConditioningRegistry:
    def __init__(self, strategies: tuple[ConditioningStrategy, ...] | None = None) -> None:
        selected = strategies or (T2VConditioning(), I2VConditioning(), StartEndConditioning())
        self._strategies = {strategy.mode: strategy for strategy in selected}

    def build(self, request: dict[str, Any]) -> LtxConditioningPlan:
        inputs = request.get("inputs")
        if not isinstance(inputs, dict):
            raise ValueError("inputs must be an object")
        mode = inputs.get("video_mode")
        if not isinstance(mode, str) or mode not in self._strategies:
            raise ValueError("video_mode must be one of t2v, i2v, start_end")
        return self._strategies[mode].build(inputs)
