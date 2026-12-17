"""Bind the actual FastAPI fields and existing endpoint/service implementations."""
import inspect
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlencode
from fastapi import HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, Response
from pydantic import TypeAdapter
from pydantic_core import PydanticUndefined

ALIASES = {
    ('GET', '/projects'): 'projects.list', ('POST', '/projects'): 'projects.create',
    ('GET', '/projects/{project_id}'): 'projects.get',
    ('PUT', '/projects/{project_id}/name'): 'projects.rename',
    ('DELETE', '/projects/{project_id}'): 'projects.delete',
    ('GET', '/projects/{project_id}/results'): 'results.list',
    ('GET', '/projects/{project_id}/references'): 'references.list',
    ('GET', '/projects/{project_id}/references/selection'): 'references.selection',
    ('POST', '/projects/{project_id}/references/remove'): 'references.remove_many',
    ('POST', '/projects/{project_id}/references/organize'): 'references.organize',
    ('POST', '/projects/{project_id}/inputs'): 'inputs.import',
    ('POST', '/projects/{project_id}/inputs/batch'): 'inputs.import_many',
    ('POST', '/jobs/image'): 'image.generate', ('POST', '/jobs/video'): 'video.generate',
    ('POST', '/jobs/video/continue'): 'video.continue_direct',
    ('GET', '/jobs/{job_id}'): 'jobs.get', ('POST', '/jobs/{job_id}/cancel'): 'jobs.cancel',
    ('POST', '/projects/{project_id}/queue/start'): 'queue.start',
    ('POST', '/projects/{project_id}/queue/stop'): 'queue.stop',
    ('POST', '/prompt/write'): 'prompts.write',
    ('PUT', '/prompt/connection'): 'agent.configure',
    ('POST', '/prompt/connection/test'): 'agent.test',
    ('POST', '/prompt/connection/login'): 'agent.login',
    ('POST', '/projects/{project_id}/workflows'): 'workflows.submit',
}
HIDDEN_FIELDS = {'api_key', 'token', 'password', 'session_token', 'executable', 'project_id', 'ui_context'}


def inline_schema(schema, definitions=None, seen=()):
    if not isinstance(schema, dict):
        return schema
    definitions = definitions or schema.get('$defs', {})
    if '$ref' in schema:
        name = schema['$ref'].rsplit('/', 1)[-1]
        return {} if name in seen else inline_schema(definitions.get(name, {}), definitions, (*seen, name))
    value = {k: ([inline_schema(v, definitions, seen) for v in item] if isinstance(item, list)
                 else inline_schema(item, definitions, seen) if isinstance(item, dict) else item)
             for k, item in schema.items() if k != '$defs'}
    if 'properties' in value:
        value['properties'] = {k: v for k, v in value['properties'].items() if k not in HIDDEN_FIELDS}
        if 'required' in value:
            value['required'] = [k for k in value['required'] if k not in HIDDEN_FIELDS]
    return value


class RouteBinding:
    def __init__(self, app, route, method):
        self.app, self.route, self.method = app, route, method
        self.identity = ALIASES.get((method, route.path), 'api.' + route.unique_id + '.' + method.lower())
        # These are transports/orchestration entries, rather than another model call.
        self.transport = (route.path in {'/app/chat', '/app/chat/stop'} or
            '/chat' in route.path or route.path.startswith(('/operations', '/operation-invocations', '/desktop-commands')) or
            route.path.endswith('/workflows') and method == 'POST')

    def schema(self):
        properties, required = {}, []
        dep = self.route.dependant
        for field in [*dep.path_params, *dep.query_params]:
            if field.name == 'project_id' or field.name in HIDDEN_FIELDS:
                continue
            try:
                properties[field.name] = inline_schema(TypeAdapter(field.field_info.annotation).json_schema())
            except Exception:
                properties[field.name] = {}
            if field.field_info.is_required():
                required.append(field.name)
        if len(dep.body_params) == 1:
            field = dep.body_params[0]
            body = inline_schema(TypeAdapter(field.field_info.annotation).json_schema())
            # The operation accepts direct body properties plus path/query fields.
            if body.get('type') == 'object' and 'properties' in body:
                properties.update({k: v for k, v in body['properties'].items() if k != 'project_id'})
                required.extend(k for k in body.get('required', []) if k != 'project_id')
            else:
                properties['body'] = body
                if field.field_info.is_required():
                    required.append('body')
        elif dep.body_params:
            for field in dep.body_params:
                properties[field.name] = inline_schema(TypeAdapter(field.field_info.annotation).json_schema())
                if field.field_info.is_required():
                    required.append(field.name)
        return {'type': 'object', 'properties': properties, 'required': list(dict.fromkeys(required)), 'additionalProperties': False}

    def spec(self):
        read = self.method == 'GET' or self.route.path in {'/resolution/preview', '/prompt/models', '/prompt/write'}
        generates = ((self.route.path.startswith('/jobs/') and not self.route.path.endswith('/cancel')) or
                     self.route.path.endswith('/queue/start'))
        effect = 'read' if read else 'generate' if generates else 'delete' if self.method == 'DELETE' else 'write'
        if not read and (self.route.path.startswith('/prompt/connection') or self.route.path=='/settings'):
            effect='settings'
        elif not read and self.route.path.startswith('/preferences/output'):
            effect='storage'
        elif not read and (self.route.path.endswith(('/inputs','/inputs/batch','/materials','/upscale/media','/cut/sources','/cut/scripts'))):
            effect='import'
        elif not read and self.route.path.endswith('/remove'):
            effect='delete'
        effects=['settings','storage'] if self.method=='PUT' and self.route.path=='/preferences/output' else [effect]
        return {'operation_id': self.identity, 'description': self.route.description or self.route.summary or self.route.name.replace('_', ' '),
                'executor': 'backend', 'input_schema': self.schema(), 'effects': ['transport'] if self.transport else effects,
                'connected': not self.transport, 'callable': not self.transport, 'product_feature': not self.transport,
                'api': {'method': self.method, 'path': self.route.path},
                'transport_boundary': '호스트가 제공하는 대화·실행 결과 전송 경계' if self.transport else None}

    @staticmethod
    def validated(field, raw):
        value, errors = field.validate(raw, {}, loc=(field.name,))
        if errors:
            raise ValueError('앱 기능 입력 값이 실제 API 형식과 맞지 않습니다.')
        return value

    def invoke(self, project_id, arguments, *, context=None):
        dep = self.route.dependant
        arguments = dict(arguments)
        nested = set(arguments).issubset({'path', 'query', 'body'}) and (
            'body' in arguments or isinstance(arguments.get('path'),dict) or isinstance(arguments.get('query'),dict))
        supplied = {**arguments.get('path', {}), **arguments.get('query', {})} if nested else arguments
        body = arguments.get('body', {}) if nested else arguments
        kwargs, path_values, query = {}, {}, {}
        consumed = set()
        for field in [*dep.path_params, *dep.query_params]:
            if field.name == 'project_id':
                raw = project_id
            elif field.name in HIDDEN_FIELDS:
                raw = ''
            else:
                raw = supplied.get(field.name, PydanticUndefined)
            if raw is PydanticUndefined and not field.field_info.is_required():
                raw = field.default
            value = self.validated(field, raw)
            kwargs[field.name] = value
            consumed.add(field.name)
            (path_values if field in dep.path_params else query)[field.name] = value
        if len(dep.body_params) == 1:
            field = dep.body_params[0]
            raw = dict(body) if isinstance(body, dict) else body
            if not nested and isinstance(raw, dict):
                raw = {k: v for k, v in raw.items() if k not in consumed}
            annotation = field.field_info.annotation
            if isinstance(raw, dict) and 'project_id' in getattr(annotation, 'model_fields', {}):
                if raw.get('project_id', project_id) != project_id:
                    raise ValueError('작업 대상 프로젝트가 일치하지 않습니다.')
                raw['project_id'] = project_id
            def bind_requests(item):
                if not isinstance(item,dict):return
                if item.get('kind') in {'image','video','upscale','cut'} and isinstance(item.get('request'),dict):
                    request=item['request']
                    if request.get('project_id',project_id)!=project_id:raise ValueError('생성 입력의 대상 프로젝트가 일치하지 않습니다.')
                    request['project_id']=project_id
                for value in item.values():bind_requests(value)
            bind_requests(raw)
            kwargs[field.name] = self.validated(field, raw if raw or field.field_info.is_required() else field.default)
        elif dep.body_params:
            for field in dep.body_params:
                kwargs[field.name] = self.validated(field, body.get(field.name, PydanticUndefined))
        elif set(supplied) - consumed:
            raise ValueError('앱 기능에 없는 입력 필드입니다.')
        path = self.route.path
        for key, value in path_values.items():
            path = path.replace('{' + key + '}', str(value))
        if dep.request_param_name:
            scope={'type': 'http', 'app': self.app, 'method': self.method,
                'path': path, 'path_params': path_values, 'query_string': urlencode(query).encode(), 'headers': []}
            if context is not None and context.get('ui_context'):
                scope['state']={'operation_ui_context':deepcopy(context['ui_context'])}
            kwargs[dep.request_param_name] = Request(scope)
        if inspect.iscoroutinefunction(self.route.endpoint):
            raise ValueError('비동기 전송 경계는 전용 앱 작업으로 호출하세요.')
        try:
            answer = self.route.endpoint(**kwargs)
        except HTTPException as error:
            raise ValueError(str(error.detail)) from None
        if isinstance(answer, FileResponse):
            if not Path(answer.path).is_file():
                raise ValueError('앱 결과 파일을 찾을 수 없습니다.')
            asset = {'type': 'app_asset', 'project_id': project_id, 'operation_id': self.identity,
                     'arguments': arguments}
            result = {'asset': asset, 'media_type': answer.media_type}
            if self.method == 'GET' and (answer.media_type or '').startswith('image/'):
                from genesis.automation.photos import capture_operation_image
                visual = capture_operation_image(answer.path, answer.media_type, asset)
                if visual is not None:
                    result['visual_input'] = visual
            return result
        if isinstance(answer, Response):
            raise ValueError('이 전송 응답은 전용 앱 기능으로 확인하세요.')
        return jsonable_encoder(answer)
