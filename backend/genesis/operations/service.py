"""One app-owned operation surface for GUI, authorized adapters and durable workflows."""
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import threading
from uuid import uuid4
from fastapi.routing import APIRoute
from pydantic import ValidationError
from genesis.operations.catalog import DESKTOP, desktop_specs
from genesis.operations.contracts import ExecutionContext, public_value
from genesis.operations.desktop import DesktopCommandQueue
from genesis.operations.projects import APP_AGENT_PROJECT_ID
from genesis.operations.routes import RouteBinding
from genesis.storage.projects import atomic_json, now


class OperationService:
    def __init__(self, app, data_root):
        self.app, self.root = app, Path(data_root)
        self.desktop = DesktopCommandQueue(self.root)
        self.lock = threading.RLock()
        self.path = self.root / 'operations' / 'receipts.json'
        self.receipts = json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {}
        self.workflows = None
        self.specs, self.bindings, self.handlers = {}, {}, {}
        self.route_signature = None
        self.deferred = {}
        if not hasattr(app.state, 'automation'):
            from genesis.automation.service import AutomationService
            app.state.automation = AutomationService(app.state.projects, app.state.queue, app.state.jobs,
                output_preferences=getattr(app.state, 'output_preferences', None),
                results=getattr(app.state, 'results', None),
                video_providers=getattr(app.state, 'video_providers', None))
        app.state.automation.actions.operations = self
        changed = False
        for row in self.receipts.values():
            if row.get('state') == 'executing' or row.get('deferred'):
                row.update(state='interrupted', ok=False, error='앱 종료 전에 실행 결과가 확인되지 않았습니다.')
                changed = True
        if changed:
            self._save()
        self.refresh()

    def attach_workflows(self, workflows):
        self.workflows = workflows

    def _actions(self):
        actions = self.app.state.automation.actions
        actions.workflows = self.workflows
        return actions

    def _save(self):
        atomic_json(self.path, self.receipts)

    def refresh(self):
        routes = [(r, method) for r in self.app.routes if isinstance(r, APIRoute)
                  for method in sorted(r.methods or ()) if method in {'GET','POST','PUT','DELETE','PATCH'}]
        signature = tuple((r.path, method, id(r.endpoint)) for r, method in routes)
        if signature == self.route_signature:
            return
        with self.lock:
            self.specs, self.bindings = {}, {}
            for route, method in routes:
                binding = RouteBinding(self.app, route, method)
                self.specs[binding.identity] = binding.spec()
                self.bindings[binding.identity] = binding
                if binding.identity=='workflows.submit':
                    self.specs[binding.identity].update(control_adapter='submit_workflow',
                        service='WorkflowService.submit',execution_adapter={'type':'chat_tool','name':'submit_workflow'})
            for spec in desktop_specs():
                self.specs[spec['operation_id']] = spec
            from genesis.automation.media import MediaPreparation
            self.specs['media.prepare'] = dict(operation_id='media.prepare',
                description='외부 에이전트용 등록 사진 정보와 요청 설정 조회; 프롬프트 작성이나 생성은 실행하지 않음',
                executor='backend', input_schema=MediaPreparation.model_json_schema(),
                effects=['read'], connected=True, service='genesis.automation.media.prepare_media')
            if 'video.continue_direct' in self.bindings:
                self.bindings['video.continue'] = self.bindings['video.continue_direct']
                self.specs['video.continue'] = dict(self.specs['video.continue_direct'], operation_id='video.continue')
            # Legacy operations remain adapters to their existing app services.
            # Public route discovery is independent of this compatibility layer.
            from genesis.automation.capabilities import ACTIONS
            for name, action in ACTIONS.items():
                if name in {'discover_operations','describe_operation','execute_operation','operation_receipt','submit_workflow'}:
                    continue
                identity = 'legacy.' + name
                effects = ['read'] if action.authorization == 'read' else ['generate'] if name in {'generate','start_queue','run_cut'} else ['write']
                if name in {'remove_reference','remove_item'}:effects=['delete']
                elif name=='save_results':effects=['storage']
                elif name=='set_output_directory':effects=['settings','storage']
                elif name in {'import_result','import_cut_result','set_cut_script'}:effects=['import']
                self.specs[identity] = dict(operation_id=identity, description='기존 앱 작업: ' + name,
                    executor='backend', input_schema={'type':'object'}, effects=effects, connected=True,
                    service='genesis.automation.actions.AppActions.' + name)
                if name=='remember_work':
                    self.specs[identity].update(connected=False,callable=False,product_feature=False,adapter='remember_work',effects=['transport'])
            self.specs['ui.selection.read']=dict(operation_id='ui.selection.read',description='현재 요청의 전수 선택 ID를 페이지로 조회',
                executor='backend',connected=True,effects=['read'],service='ExecutionContext.ui_context',
                input_schema={'type':'object','properties':{'offset':{'type':'integer','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':100}},'additionalProperties':False})
            self.route_signature = signature

    build = refresh

    def describe(self):
        self.refresh()
        return deepcopy(list(self.specs.values()))

    def _cancelled(self, context):
        callback = context.get('cancelled')
        return bool(callback and callback())

    def _authorize_target(self,project_id,authorization,request_id):
        # Direct service/explicit authenticated workflow callers already own their
        # plan boundary. Chat payloads can never manufacture this host grant.
        if authorization.get('source')!='chat' and 'origin_project_id' not in authorization:return
        allowed=set(authorization.get('target_project_ids',[]))
        if authorization.get('origin_project_id') is not None:allowed.add(authorization['origin_project_id'])
        with self.lock:
            created=[r.get('result',{}).get('id') for r in self.receipts.values()
                if r.get('request_id')==request_id and r.get('operation_id')=='projects.create' and r.get('state')=='completed']
        allowed.update(value for value in created if isinstance(value,str))
        if project_id not in allowed:raise ValueError('현재 사용자 요청에서 선택하지 않은 프로젝트는 변경하거나 열 수 없습니다.')

    @staticmethod
    def _authorize(spec, authorization):
        effects = set(spec.get('effects', [])) - {'read'}
        if 'transport' in effects:
            raise ValueError('대화·실행 결과 전송은 호스트가 관리합니다. 해당 제품 기능을 선택하세요.')
        if not effects:
            return
        if not isinstance(authorization, dict) or not isinstance(authorization.get('message'), str) or not authorization['message'].strip():
            raise ValueError('현재 사용자 요청의 실행 권한이 필요합니다.')
        operations = authorization.get('operations', authorization.get('requested_operations', []))
        allowed_effects = authorization.get('effects', authorization.get('allowed_effects', []))
        if spec['operation_id'] in operations or '*' in operations or effects <= set(allowed_effects):
            return
        name = spec['operation_id'].removeprefix('legacy.')
        if name in authorization.get('requested_actions', []):
            return
        raise ValueError('현재 사용자 요청에서 허용하지 않은 앱 변경입니다.')

    @staticmethod
    def _check_arguments(arguments, authorization, owned_root=None, known_paths=()):
        if not isinstance(arguments, dict):
            raise ValueError('작업 입력은 객체여야 합니다.')
        hidden = {'api_key','token','password','session_token','credential','executable'}
        def visit(item, name=''):
            if isinstance(item, dict):
                if any(str(k).lower()=='ui_context' for k in item):
                    raise ValueError('화면 상태는 앱이 전달합니다. 작업 인수로 지정할 수 없습니다.')
                if any(str(k).lower() in hidden for k in item):
                    raise ValueError('비밀값·실행 파일 경로는 앱의 연결 설정 화면에서 입력하세요.')
                for key, value in item.items():
                    visit(value, str(key))
            elif isinstance(item, list):
                for value in item:
                    visit(value, name)
            elif isinstance(item, str) and (name in {'path','paths','directory','output_directory','start_image_path','end_image_path','reference_image_paths'}):
                if Path(item).is_absolute():
                    permitted = [*authorization.get('paths', []),*known_paths]
                    owned = owned_root is not None and Path(item).resolve().is_relative_to(owned_root) and Path(item).is_file()
                    if not owned and item not in permitted and item not in authorization.get('message', ''):
                        raise ValueError('현재 사용자가 지정하거나 앱에서 선택한 파일·폴더만 사용할 수 있습니다.')
        visit(arguments)

    def _verified_paths(self,project_id,context,arguments=None):
        """Paths come from app state or ACKs of this request, never model grants."""
        paths=[]
        preferences=getattr(self.app.state,'output_preferences',None)
        if preferences is not None:
            directory=preferences.get().directory
            if directory:paths.append(directory)
        candidates=[]
        def find_candidates(value):
            if isinstance(value,dict):
                for item in value.values():find_candidates(item)
            elif isinstance(value,list):
                for item in value:find_candidates(item)
            elif isinstance(value,str) and Path(value).is_absolute():candidates.append(Path(value).resolve())
        find_candidates(arguments or {})
        if candidates:
            from genesis.storage.shared_references import SharedReferenceStore
            library=SharedReferenceStore(self.app.state.projects)
            data=library.load()
            for record in data['items'].values():
                filename=record.get('file')
                if filename and library.safe_path('assets',filename).resolve() in candidates:
                    paths.append(str(library.asset_path(record,verify=True)))
        with self.lock:
            receipts=[deepcopy(r) for r in self.receipts.values() if r.get('request_id')==context['request_id']]
        for receipt in receipts:
            command_id=receipt.get('desktop_command_id')
            if not command_id:continue
            command=self.desktop.get(command_id)
            if command['state']!='completed':continue
            if command['operation_id']=='output.choose_folder':
                result=command.get('result',{})
                directory=result.get('directory') or result.get('path')
                if isinstance(directory,str) and Path(directory).is_absolute():paths.append(directory)
            elif command['operation_id'].startswith('files.import_'):
                def collect(value,key=''):
                    if isinstance(value,dict):
                        for k,v in value.items():collect(v,k)
                    elif isinstance(value,list):
                        for v in value:collect(v,key)
                    elif key in {'path','paths'} and isinstance(value,str) and Path(value).is_file():paths.append(value)
                collect(command.get('result',{}))
        return paths

    def execute(self, project_id, operation, arguments, *, context):
        self.refresh()
        try:
            parsed = ExecutionContext.model_validate(context)
        except ValidationError:
            raise ValueError('앱이 만든 실행 문맥과 단계 ID가 필요합니다.') from None
        context = parsed.model_dump()
        spec = self.specs.get(operation)
        if not spec:
            raise ValueError('등록되지 않은 앱 기능입니다. 기능 목록을 다시 확인하세요.')
        self._authorize(spec, context['authorization'])
        self._authorize_target(project_id,context['authorization'],context['request_id'])
        self.app.state.projects.get(project_id)
        self._check_arguments(arguments, context['authorization'], self.app.state.projects.directory(project_id).resolve(),
                              self._verified_paths(project_id,context,arguments))
        if project_id == APP_AGENT_PROJECT_ID and ('generate' in spec['effects'] or operation.startswith(('inputs.', 'files.import_', 'prompts.write_for_media'))):
            raise ValueError('실제 작업 프로젝트를 만들거나 연 뒤 생성·가져오기를 실행하세요.')
        schema = spec['input_schema']
        if schema.get('additionalProperties') is False and set(arguments) - set(schema.get('properties', {})) - {'body','path','query'}:
            raise ValueError('앱 기능에 없는 입력 필드입니다.')
        identity = json.dumps([project_id, operation, arguments], sort_keys=True, ensure_ascii=False, allow_nan=False)
        digest = hashlib.sha256(identity.encode()).hexdigest()
        key = hashlib.sha256((str(project_id) + '\0' + context['effect_key']).encode()).hexdigest()
        with self.lock:
            previous = self.receipts.get(key)
            if previous:
                if previous['digest'] != digest:
                    raise ValueError('같은 단계 ID에 다른 작업을 실행할 수 없습니다.')
                return self.get_receipt(project_id, previous['invocation_id'])
            if self._cancelled(context):
                raise ValueError('작업 요청이 취소되었습니다.')
            record = dict(invocation_id=uuid4().hex, effect_key=context['effect_key'], operation_id=operation,
                project_id=project_id, digest=digest, state='executing', request_id=context['request_id'],
                workflow_id=context['workflow_id'], step_id=context['step_id'], created_at=now())
            self.receipts[key] = record
            self._save()
            binding = self.bindings.get(operation)
            transaction_lock = getattr(self.app.state.automation, 'transaction_lock', None)
            deferred = binding and (binding.route.path == '/projects/{project_id}' and binding.method == 'DELETE' or
                (binding.route.openapi_extra or {}).get('defer_during_transaction') is True)
            if deferred and transaction_lock and transaction_lock.locked():
                command=self.desktop.enqueue_host(project_id,operation,deepcopy(arguments),invocation_id=record['invocation_id'])
                record.update(state='waiting_user',desktop_command_id=command['command_id'], deferred=True)
                self.deferred[key] = (project_id, operation, deepcopy(arguments), context)
                self._save()
                return self._public(record)
        return self._execute_record(record, arguments, context)

    def _execute_record(self, record, arguments, context):
        try:
            if self._cancelled(context):
                with self.lock:
                    record.update(state='cancelled',ok=False,deferred=False,error='작업 요청이 취소되었습니다.')
                    self._save()
                    return self._public(record)
            jobs = self.app.state.jobs
            submission = jobs.submission_context(owner=context.get('sequence_owner'), submission_key=context['effect_key']) if hasattr(jobs, 'submission_context') else nullcontext()
            with submission:
                answer = self._invoke(record['project_id'], record['operation_id'], arguments, context, record['invocation_id'])
            answer = public_value(answer)
            with self.lock:
                if isinstance(answer, dict) and answer.get('state') in {'accepted','waiting_user','running','completed','failed','cancelled','interrupted'}:
                    record.update(answer)
                else:
                    record.update(state='completed', result=answer, outputs=self._outputs(answer, record['project_id']))
                record.update(ok=record['state'] not in {'failed','cancelled','interrupted'}, updated_at=now(), deferred=False)
                self._save()
                return self._public(record)
        except Exception as error:
            from genesis.automation.cancellation import TurnCancelled
            cancelled=isinstance(error,TurnCancelled) or self._cancelled(context)
            with self.lock:
                record.update(state='cancelled' if cancelled else 'failed', ok=False,
                    error='작업 요청이 취소되었습니다.' if cancelled else self._error(error), deferred=False, updated_at=now())
                self._save()
            if isinstance(error,TurnCancelled):raise
            raise ValueError(record['error']) from None

    @staticmethod
    def _error(error):
        if isinstance(error, ValidationError):
            return '앱 기능 입력 값이 올바르지 않습니다.'
        if isinstance(error, (ValueError, RuntimeError, FileNotFoundError)):
            return str(error) if not isinstance(error, FileNotFoundError) else '앱에서 소유한 파일을 찾을 수 없습니다.'
        from fastapi import HTTPException
        if isinstance(error, HTTPException):
            return str(error.detail)
        return '앱 기능을 처리하지 못했습니다. 처리 기록을 확인하세요.'

    def _invoke(self, project_id, operation, arguments, context, invocation_id):
        if operation=='ui.selection.read':
            offset,limit=arguments.get('offset',0),arguments.get('limit',60)
            if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=100:raise ValueError('선택 조회 범위를 확인하세요.')
            ids=context.get('ui_context',{}).get('selection',{}).get('reference_ids',[])
            return {'ids':ids[offset:offset+limit],'total':len(ids),'next_offset':offset+limit if offset+limit<len(ids) else None}
        if operation in DESKTOP:
            body = DESKTOP[operation].model_validate(arguments).model_dump(exclude_none=True)
            if body.get('project_id'):
                self._authorize_target(body['project_id'],context['authorization'],context['request_id'])
                self.app.state.projects.get(body['project_id'])
            command = self.desktop.enqueue(project_id, operation, body, invocation_id=invocation_id,
                expected_ui_revision=context['ui_context'].get('revision'))
            return {'state':'waiting_user', 'desktop_command_id':command['command_id']}
        if operation == 'media.prepare':
            from genesis.automation.media import prepare_media
            return prepare_media(self.app, project_id, arguments)
        if operation.startswith('legacy.'):
            from genesis.automation.contracts import AppAction
            arguments=self._authored_arguments(project_id,arguments)
            if operation in {'legacy.generate','legacy.set_draft','legacy.add_item'} and isinstance(arguments.get('request'),dict):
                arguments={**arguments,'request':self._input_reference_patch(project_id,arguments['request'])}
            with self.app.state.queue.lock,self.app.state.jobs.lock,self.app.state.projects.lock:
                answer = self._actions().execute(project_id, AppAction(name=operation[7:], arguments=json.dumps(arguments, ensure_ascii=False)))
        else:
            binding = self.bindings[operation]
            if 'job_id' in arguments:
                if self.app.state.jobs.get(arguments['job_id']).project_id!=project_id:
                    raise ValueError('현재 대상 프로젝트의 생성 작업을 선택하세요.')
            if binding.method=='POST' and binding.route.path in {'/jobs/image','/jobs/video','/jobs/upscale','/jobs/cut'}:
                # The route's complete request is the final validation boundary;
                # omitted user settings first inherit the same app draft as UI.
                kind=binding.route.path.rsplit('/',1)[-1]
                patch=deepcopy(arguments.get('body',arguments))
                if patch.get('project_id',project_id)!=project_id:raise ValueError('생성 대상 프로젝트가 다릅니다.')
                patch.pop('project_id',None)
                patch=self._input_reference_patch(project_id,patch)
                with self.app.state.queue.lock,self.app.state.jobs.lock,self.app.state.projects.lock:
                    entry=self._actions().entry(project_id,{'kind':kind,'request':patch})
                arguments=entry.request.model_dump(mode='json')
            arguments = self._owned_arguments(project_id, arguments)
            answer = binding.invoke(project_id, arguments, context=context)
        submits='generate' in self.specs[operation]['effects']
        if submits and isinstance(answer, dict) and answer.get('submitted_job'):
            return {**answer, 'state':'accepted'}
        if submits and isinstance(answer, dict) and answer.get('id') and answer.get('kind') in {'image','video','upscale','cut'} and 'phase' in answer:
            return {'state':'accepted','submitted_job':answer['id'],'kind':answer['kind']}
        if operation in {'queue.start','legacy.start_queue'}:
            queue = self.app.state.queue
            run_id = answer.get('queue_run_id') if isinstance(answer, dict) else None
            run_id = run_id or getattr(queue, 'active_run_id', None) or getattr(queue, 'last_run_id', None)
            if run_id:
                return {'state':'running','queue_run_id':run_id,'result':answer}
        return {'state':'completed','result':answer,'outputs':self._outputs(answer,project_id)}

    def requires_gpu(self,operation,arguments=None):
        self.refresh()
        return bool(set(self.specs.get(operation,{}).get('effects',[])) & {'generate','gpu'})

    def _input_reference_patch(self,project_id,patch):
        project=self.app.state.projects.get(project_id)
        known={Path(value).resolve():f'input:{index}' for index,value in enumerate(project.inputs)}
        def reference(value):
            if not value or isinstance(value,str) and value.startswith('input:'):return value
            if not isinstance(value,str):raise ValueError('등록된 입력 사진 참조를 사용하세요.')
            token=known.get(Path(value).resolve())
            if token is None:raise ValueError('대상 프로젝트에 등록한 입력 사진을 사용하세요.')
            return token
        result=deepcopy(patch)
        for key in ('start_image_path','end_image_path','mask_image_path'):
            if key in result:result[key]=reference(result[key])
        if 'reference_image_paths' in result:
            if not isinstance(result['reference_image_paths'],list):raise ValueError('등록 사진 목록을 지정하세요.')
            result['reference_image_paths']=[reference(value) for value in result['reference_image_paths']]
        return result

    def _authored_arguments(self, project_id, arguments):
        if 'prompt_source' in arguments:
            raise ValueError('내장 대화 이력 대신 외부 에이전트가 작성한 프롬프트 원문을 request에 포함하세요.')
        return arguments

    def _owned_arguments(self, project_id, arguments):
        project = self.app.state.projects.get(project_id)
        def visit(item, key=''):
            if isinstance(item, dict):
                return {k: visit(v, k) for k, v in item.items()}
            if isinstance(item, list):
                return [visit(v, key) for v in item]
            if key in {'start_image_path','end_image_path','reference_image_paths','mask_image_path'} and isinstance(item, str) and item.startswith('input:'):
                from genesis.automation.contracts import PhotoReference
                from genesis.automation.photos import resolve_photos
                return str(resolve_photos(self.app.state.projects, project_id, [PhotoReference(reference=item)])[0][1])
            if key in {'start_image_path','end_image_path','reference_image_paths','mask_image_path'} and item:
                if item not in project.inputs:raise ValueError('대상 프로젝트에 등록한 입력 사진을 사용하세요.')
            return item
        return visit(arguments)

    def flush_deferred(self):
        """Flush host effects after the current app transaction releases its snapshot."""
        with self.lock:
            items, self.deferred = self.deferred, {}
        for key, (project_id, operation, arguments, context) in items.items():
            with self.lock:
                record=self.receipts[key]
                command=self.desktop.get(record['desktop_command_id'])
                if self._cancelled(context) or command['state']=='cancelled':
                    self.receipts[key].update(state='cancelled', ok=False, deferred=False)
                    self._save()
                    should_cancel=True
                else:should_cancel=False
            if should_cancel:
                self.desktop.cancel(record['desktop_command_id'])
                continue
            if not self.desktop.begin_host(record['desktop_command_id']):
                with self.lock:
                    record.update(state='cancelled',ok=False,deferred=False);self._save()
                continue
            try:
                self._execute_record(record, arguments, context)
            except ValueError:
                pass
            finally:
                self.desktop.ack(record['desktop_command_id'],consumer_id='genesis-backend',
                    state=record['state'] if record['state'] in {'completed','failed','cancelled','interrupted'} else 'completed',
                    result=record.get('result',{}),error=record.get('error'))

    def _outputs(self, answer, project_id):
        if isinstance(answer, dict):
            explicit=answer.get('outputs')
            if 'outputs' in answer and not isinstance(explicit,dict):return deepcopy(explicit)
            outputs=deepcopy({k:v for k,v in answer.items() if k!='outputs'})
            result_fields={'id','job_id','path','media_type','size_bytes','sha256','created_at'}
            if result_fields.issubset(answer) and '/' in str(answer['media_type']):
                outputs['results']=[{'type':'result','project_id':project_id,'id':answer['id']}]
            elif answer.get('id') and answer.get('media_type') in {'image','video'}:
                outputs.setdefault('source_id',answer['id'])
                outputs.setdefault('sources',[{'type':'media','project_id':project_id,'id':answer['id']}])
            paths=answer.get('paths') if isinstance(answer.get('paths'),list) else [answer['path']] if isinstance(answer.get('path'),str) else []
            if paths:
                try:project=self.app.state.projects.get(project_id)
                except FileNotFoundError:project=None
                if project is not None:
                    known={Path(path).resolve():f'input:{index}' for index,path in enumerate(project.inputs)}
                    references=[known[Path(path).resolve()] for path in paths if isinstance(path,str) and Path(path).resolve() in known]
                    if references:
                        outputs.setdefault('references',references)
                        outputs.setdefault('inputs',[{'type':'input','id':ref,'reference':ref,'project_id':project_id} for ref in references])
                        if len(paths)==1:outputs.setdefault('reference',references[0])
            if isinstance(explicit,dict):outputs.update(deepcopy(explicit))
            return outputs
        return {'items':answer} if isinstance(answer, list) else {'value':answer}

    @staticmethod
    def _public(record):
        return deepcopy(public_value({k:v for k,v in record.items() if k not in {'digest','effect_key'}}))

    def get_receipt(self, project_id, invocation_id):
        with self.lock:
            record = next((r for r in self.receipts.values() if r['invocation_id'] == invocation_id and r['project_id'] == project_id), None)
            if record is None:
                raise ValueError('현재 프로젝트의 실행 결과를 찾을 수 없습니다.')
            if record.get('desktop_command_id'):
                command = self.desktop.get(record['desktop_command_id'])
                if command['state'] in {'completed','failed','cancelled','interrupted'}:
                    record.update(state=command['state'], result=command.get('result', {}), error=command.get('error'),
                                  outputs=self._outputs(command.get('result', {}), project_id),ok=command['state']=='completed')
                    self._save()
            if record.get('queue_run_id'):
                try:
                    run=self.app.state.queue.get_run(record['queue_run_id'])
                except KeyError:
                    run=None
                if run and run['state'] in {'completed','failed','cancelled','interrupted'}:
                    record.update(state=run['state'],result=public_value(run),outputs=run.get('outputs',{}),
                        result_ids=run.get('result_ids',[]),error=run.get('error'),ok=run['state']=='completed')
                    self._save()
            ledger=getattr(self.app.state.jobs,'ledger',None)
            if not record.get('submitted_job') and record['state']=='interrupted' and ledger is not None:
                admitted=ledger.find(record['effect_key'])
                if admitted:
                    record.update(submitted_job=admitted['job']['id'],kind=admitted['job']['kind'])
            if record.get('submitted_job'):
                try:
                    terminal=self.app.state.jobs.terminal_receipt(record['submitted_job'])
                except KeyError:
                    return self._public(record)
                if terminal is not None:
                    outputs = dict(record.get('outputs', {}))
                    outputs.update(terminal.get('outputs',{}))
                    record.update(state=terminal['state'], result_ids=terminal['result_ids'], outputs=outputs,
                                  error=terminal.get('error'), ok=terminal['state'] == 'completed')
                    self._save()
            return self._public(record)
