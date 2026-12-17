"""Validate a general operation plan and its data-only result references."""
from copy import deepcopy
from genesis.storage.projects import safe_id
from genesis.workflows.store import encoded

STATES = {'queued','running','awaiting_job','awaiting_desktop','awaiting_queue',
          'completed','failed','cancelled','interrupted'}
TERMINAL = {'completed','failed','cancelled','interrupted'}
WAITING = {'awaiting_job','awaiting_desktop','awaiting_queue'}


def references(value):
    if isinstance(value, dict):
        if 'from_step' in value:
            if (set(value) - {'from_step','output','index'} or not isinstance(value.get('from_step'),str)
                    or not isinstance(value.get('output'), str) or not value['output']):
                raise ValueError('앞 단계 결과의 참조 형식을 확인하세요.')
            if 'index' in value and (type(value['index']) is not int or value['index'] < 0):
                raise ValueError('결과 순번은 0 이상의 정수여야 합니다.')
            yield value
        else:
            for child in value.values():
                yield from references(child)
    elif isinstance(value, list):
        for child in value:
            yield from references(child)


def validate_plan(plan):
    if not isinstance(plan, dict) or set(plan) != {'steps'} or not isinstance(plan['steps'], list) or not 1 <= len(plan['steps']) <= 2000:
        raise ValueError('실행할 작업 단계를 지정하세요.')
    result, seen = [], set()
    encoded(plan)
    for original in plan['steps']:
        if not isinstance(original, dict) or set(original) - {'id','operation','arguments','depends_on','project_id'}:
            raise ValueError('작업 단계 형식을 확인하세요.')
        step = deepcopy(original)
        if not isinstance(step.get('id'),str):
            raise ValueError('단계 ID를 확인하세요.')
        identity = safe_id(step['id'])
        if identity in seen or not isinstance(step.get('operation'), str) or not step['operation'].strip():
            raise ValueError('단계 ID와 실행 기능을 확인하세요.')
        step.setdefault('arguments', {})
        step.setdefault('depends_on', [])
        if not isinstance(step['arguments'], dict) or not isinstance(step['depends_on'], list):
            raise ValueError('단계 인수와 선행 단계 형식을 확인하세요.')
        target=step.get('project_id')
        if target is not None and not isinstance(target,(str,dict)):
            raise ValueError('단계의 대상 프로젝트를 확인하세요.')
        if isinstance(target,dict) and 'from_step' not in target:
            raise ValueError('단계의 대상 프로젝트는 실제 ID 또는 선행 결과 참조여야 합니다.')
        if isinstance(target,str):safe_id(target)
        for ref in references({'arguments':step['arguments'],'project_id':target}):
            if ref['from_step'] not in seen:
                raise ValueError('결과 참조는 먼저 실행되는 단계만 지정할 수 있습니다.')
            if ref['from_step'] not in step['depends_on']:
                step['depends_on'].append(ref['from_step'])
        if any(not isinstance(dep, str) or dep not in seen for dep in step['depends_on']):
            raise ValueError('선행 단계는 앞에 있는 실제 단계만 지정할 수 있습니다.')
        step['depends_on'] = list(dict.fromkeys(step['depends_on']))
        result.append(step); seen.add(identity)
    return {'steps':result}


def _output_at(outputs, path):
    if not isinstance(outputs,dict):
        raise ValueError('선행 작업의 출력 객체를 찾을 수 없습니다.')
    # Existing records may have a literal key containing dots. Keep its meaning.
    if path in outputs:
        return outputs[path]
    current=outputs
    for part in path.split('.'):
        if not part:
            raise ValueError('출력 경로에는 빈 항목을 사용할 수 없습니다.')
        if isinstance(current,dict):
            if part not in current:
                raise ValueError('요청한 출력 경로의 항목을 찾을 수 없습니다.')
            current=current[part]
        elif isinstance(current,list):
            if not part.isascii() or not part.isdecimal():
                raise ValueError('출력 배열 경로에는 0 이상의 정수 순번이 필요합니다.')
            index=int(part)
            if index>=len(current):
                raise ValueError('요청한 출력 경로의 배열 순번이 없습니다.')
            current=current[index]
        else:
            raise ValueError('출력 경로는 객체와 배열 안의 값만 찾을 수 있습니다.')
    return current


def resolve_arguments(arguments, steps):
    known = {step['id']:step for step in steps}
    def resolve(value, key=None):
        if isinstance(value, dict):
            if 'from_step' in value:
                next(references(value))
                source = known.get(value['from_step'])
                if source is None or source['state'] != 'completed':
                    raise ValueError('선행 작업의 완료 결과를 찾을 수 없습니다.')
                output = _output_at(source.get('outputs'),value['output'])
                if 'index' in value:
                    if not isinstance(output, list) or value['index'] >= len(output):
                        raise ValueError('요청한 순번의 선행 작업 결과가 없습니다.')
                    output = output[value['index']]
                output=deepcopy(output)
                if key == 'source_result_id' and isinstance(output, dict):
                    if output.get('type') != 'result' or not isinstance(output.get('project_id'), str):
                        raise ValueError('영상 원본에는 검증된 결과 참조가 필요합니다.')
                    return safe_id(output['id'])
                if key == 'project_id' and isinstance(output,dict):
                    if output.get('type')!='project':
                        raise ValueError('대상 프로젝트에는 프로젝트 결과 참조가 필요합니다.')
                    return safe_id(output['id'])
                return output
            return {k:resolve(v,k) for k,v in value.items()}
        if isinstance(value, list):
            return [resolve(item) for item in value]
        return value
    return resolve(arguments)
