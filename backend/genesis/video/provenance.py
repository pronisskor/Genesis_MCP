"""Carry generation identity across derived media without copying stale media facts."""
IDENTITY_KEYS = ('model_id', 'model_label', 'continuation_enabled')


def result_provenance(projects, project_id, result_id):
    if not result_id:
        return {}
    result = next((item for item in projects.get(project_id).results if item.id == result_id), None)
    if result is None:
        return {}
    return {key: result.metadata[key] for key in IDENTITY_KEYS if key in result.metadata}
