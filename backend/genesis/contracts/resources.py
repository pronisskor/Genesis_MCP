from typing import Literal
from pydantic import BaseModel, Field


class GpuResources(BaseModel):
    adapter_id: str
    name: str | None = None
    source: Literal['windows_pdh'] = 'windows_pdh'
    utilization_kind: Literal['busiest_engine'] = 'busiest_engine'
    utilization_percent: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    dedicated_used_bytes: int | None = Field(default=None, ge=0)
    shared_used_bytes: int | None = Field(default=None, ge=0)
    dedicated_total_bytes: int | None = Field(default=None, ge=0)
    shared_limit_bytes: int | None = Field(default=None, ge=0)
    temperature_c: float | None = Field(default=None, ge=-40, le=200, allow_inf_nan=False)
    memory_temperature_c: float | None = Field(default=None, ge=-40, le=200, allow_inf_nan=False)
    temperature_source: Literal['nvidia_nvml'] | None = None


class ResourceSnapshot(BaseModel):
    sampled_at: str | None = None
    age_ms: int | None = None
    interval_ms: int = 1000
    status: Literal['warming_up', 'ready', 'partial', 'unavailable', 'stale'] = 'warming_up'
    scope: Literal['system'] = 'system'
    cpu_percent: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    ram_used_bytes: int | None = Field(default=None, ge=0)
    ram_total_bytes: int | None = Field(default=None, ge=0)
    ram_percent: float | None = Field(default=None, ge=0, le=100, allow_inf_nan=False)
    cpu_temperature_c: float | None = Field(default=None, ge=-40, le=200, allow_inf_nan=False)
    ram_temperature_c: float | None = Field(default=None, ge=-40, le=200, allow_inf_nan=False)
    selected_gpu_id: str | None = None
    gpus: list[GpuResources] = Field(default_factory=list)
    unavailable: list[str] = Field(default_factory=list)
    temperature_unavailable: list[str] = Field(default_factory=list)
