"""Public contracts loaded on demand; pure helper imports do not load Torch."""
from importlib import import_module

_EXPORTS = {
    'ConditioningRegistry': 'conditioning', 'LtxConditioningPlan': 'conditioning',
    'LtxImageCondition': 'conditioning',
    'LtxCommonEngine': 'engine', 'LtxCommonPreparedJob': 'engine',
    'Ltx8GbComponentFactory': 'gguf_components', 'Ltx8GbRuntimeAssets': 'gguf_components',
    'Ltx8GbBundleSpec': 'gguf_models', 'Ltx8GbModelBundle': 'gguf_models',
    'ModelBundleError': 'gguf_models',
    'DiffusersLtx8GbRuntime': 'gguf_runtime', 'Ltx8GbPreparedJob': 'gguf_job',
    'Ltx8GbGgufExecutionStrategy': 'gguf_strategy', 'Ltx8GbRuntime': 'gguf_strategy',
    'classify_ltx_runtime_exception': 'runtime_failures', 'cleanup_final_output': 'output_cleanup',
}
for _name in (
    'LocalMemoryProbe', 'Ltx8GbBlockStreamer', 'Ltx8GbMemoryManager', 'Ltx8GbMemoryPolicy',
    'Ltx8GbStageSchedule', 'MemoryBudgetError', 'MemoryDecision', 'MemorySnapshot',
    'MemoryStagePlan', 'StaticMemoryProbe',
):
    _EXPORTS[_name] = 'memory_manager'
__all__ = list(_EXPORTS)


def __getattr__(name):
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
    value = getattr(import_module(f'.{module}', __name__), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
