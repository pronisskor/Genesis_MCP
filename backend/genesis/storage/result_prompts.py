"""Read the saved prompt and requested video details for one published result."""
from pathlib import PureWindowsPath


def string_field(value, names, *, nonblank=False):
    if not isinstance(value,dict):return None
    for name in names:
        found=value.get(name)
        if isinstance(found,str) and (not nonblank or found.strip()):return found
    return None


def result_prompt(projects, ledger, project_id, result_id, *, include_generation=False):
    project=projects.get(project_id)
    result=next((value for value in project.results if value.id==result_id),None)
    if result is None:raise KeyError(result_id)
    submitted=None
    if ledger is not None:
        try:record=ledger.get(result.job_id)
        except KeyError:record=None
        if isinstance(record,dict):
            job=record.get('job',{})
            raw=record.get('request')
            if (job.get('id')==result.job_id and job.get('project_id')==project_id
                    and result.id in job.get('output_ids',[]) and isinstance(raw,dict)
                    and raw.get('project_id')==project_id):
                submitted=raw
    prompt=string_field(submitted,['prompt'],nonblank=True)
    origin='job' if prompt is not None else 'metadata'
    if prompt is None:prompt=string_field(result.metadata,['prompt','positive_prompt','positivePrompt'],nonblank=True)
    if prompt is None:origin='missing'
    negative=string_field(result.metadata,['negativePrompt','negative_prompt'])
    if negative is None:negative=string_field(submitted,['negative_prompt'])
    payload = {'result_id':result.id,'job_id':result.job_id,'filename':PureWindowsPath(result.path).name,
               'prompt':prompt,'negative_prompt':negative,'prompt_source':origin,
               'continued':result.metadata.get('operation')=='continue'}
    if include_generation and result.media_type.startswith('video/'):
        from genesis.storage.result_generation import video_generation_settings

        payload['generation'] = video_generation_settings(result.metadata, submitted or {}, project.input_metadata)
    return payload
