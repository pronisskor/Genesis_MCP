"""The file contract contains generation inputs, never executable operations."""
import hashlib
from pathlib import Path

from genesis.contracts.queue import QueueEntryInput
from genesis.contracts.requests import VideoRequest
from genesis.storage.projects import safe_id
from genesis.workflows.store import fingerprint


def identity(submission_id, suffix):
    return hashlib.sha256(('amer:' + submission_id + ':' + suffix).encode()).hexdigest()[:32]


def request_record(value, filename):
    if not isinstance(value, dict) or value.get('schemaVersion') != 1:
        raise ValueError('Amer Genesis request schemaVersion must be 1')
    allowed = {'schemaVersion', 'submissionId', 'amerProjectId', 'genesisProjectId',
               'title', 'items', 'outputDirectory'}
    if set(value) - allowed:
        raise ValueError('Unknown Amer Genesis request fields')
    submission = safe_id(value['submissionId'])
    if submission != filename:
        raise ValueError('Request filename must equal submissionId')
    safe_id(value['amerProjectId'])
    if value.get('genesisProjectId') is not None:
        safe_id(value['genesisProjectId'])
    if not isinstance(value.get('title'), str) or not value['title'].strip():
        raise ValueError('A Genesis project title is required')
    if len(value['title'].strip()) > 120:
        raise ValueError('Genesis project titles have a 120 character limit')
    items = value.get('items')
    if not isinstance(items, list) or not items:
        raise ValueError('At least one generation item is required')
    for item in items:
        if not isinstance(item, dict) or set(item) - {'title', 'prompt', 'negative_prompt', 'image_path', 'request'}:
            raise ValueError('Unknown generation item fields')
        if not isinstance(item.get('prompt'), str):
            raise ValueError('Each generation item requires its prompt')
        if not isinstance(item.get('request', {}), dict):
            raise ValueError('Generation request settings must be an object')
        if item.get('image_path') is not None and not isinstance(item['image_path'], str):
            raise ValueError('image_path must be a local file path')
    return {'submissionId': submission, 'request': value, 'digest': fingerprint(value),
            'genesisProjectId': value.get('genesisProjectId') or identity(submission, 'project'),
            'addedItemIds': [identity(submission, str(index)) for index in range(len(items))],
            'queueRunId': None, 'state': 'received', 'imports': {}, 'error': None}


def entries(record, projects, save):
    project_id = record['genesisProjectId']
    result = []
    for item in record['request']['items']:
        raw = dict(item.get('request', {}))
        if raw.get('project_id', project_id) != project_id:
            raise ValueError('Generation request project_id differs from the selected Genesis project')
        # Outer prompt fields are the original agent-authored prompt, unchanged.
        raw.update(project_id=project_id, prompt=item['prompt'])
        if 'negative_prompt' in item:
            raw['negative_prompt'] = item['negative_prompt']
        if item.get('image_path'):
            raw['start_image_path'] = item['image_path']
        for key in ('start_image_path', 'end_image_path', 'reference_image_paths'):
            values = raw.get(key)
            if not values:
                continue
            paths = values if key == 'reference_image_paths' else [values]
            owned = []
            for value in paths:
                source = str(Path(value).resolve(strict=True))
                project = projects.get(project_id)
                known = {str(Path(path).resolve()): path for path in project.inputs}
                if source in known:
                    owned.append(known[source])
                    continue
                destination = record['imports'].get(source)
                if destination is None:
                    destination = projects.import_input(project_id, Path(source))
                    record['imports'][source] = destination
                    save(record)
                owned.append(destination)
            raw[key] = owned if key == 'reference_image_paths' else owned[0]
        body = VideoRequest.model_validate(raw)
        result.append(QueueEntryInput(kind='video', title=item.get('title', ''), request=body,
                                      output_directory=record['request'].get('outputDirectory')))
    return result


def terminal_event(record, run, queue, projects):
    project_id = record['genesisProjectId']
    requested = set(record['addedItemIds'])
    # Queue items are editable after completion. The run preserves the original
    # item order and the submitted job prefix even if those items are retried.
    requested_jobs = {job_id for item_id, job_id in zip(run['item_ids'], run['job_ids'])
                      if item_id in requested}
    result_ids = set(run['result_ids'])
    outputs = []
    for result in projects.get(project_id).results:
        if result.id not in result_ids or result.job_id not in requested_jobs:
            continue
        row = {'id': result.id, 'path': result.path, 'mediaType': result.media_type,
               'sizeBytes': result.size_bytes, 'sha256': result.sha256}
        if result.metadata.get('export_path'):
            row['exportPath'] = result.metadata['export_path']
        outputs.append(row)
    state = run['state']
    return {'id': 'genesis:' + run['queue_run_id'] + ':terminal',
            'type': 'completed' if state == 'completed' else 'cancelled' if state == 'cancelled' else 'error',
            'source': 'genesis', 'subject': record['submissionId'],
            'projectId': record['request']['amerProjectId'],
            'data': {'queueRunId': run['queue_run_id'], 'genesisProjectId': project_id,
                     'addedItemIds': record['addedItemIds'], 'queueRunItemIds': run['item_ids'],
                     'state': state, 'outputs': outputs, 'error': run.get('error')}}

