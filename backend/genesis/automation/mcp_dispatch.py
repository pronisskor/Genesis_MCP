"""Bounded host dispatch and durable admissions; never a second generation worker."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import threading
from contextlib import contextmanager
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

TOOLS = {
    'genesis_status': {None}, 'genesis_projects': {'list', 'get', 'create'},
    'genesis_assets': {'list', 'get', 'import'}, 'genesis_draft': {'get', 'update'},
    'genesis_queue': {'list', 'add', 'add_sequence', 'update', 'reorder', 'start', 'stop', 'remove', 'copy'},
    'genesis_submit': {None}, 'genesis_job': {'get', 'cancel'},
    'genesis_results': {'list', 'get', 'thumbnail'},
    'genesis_video_action': {'remake', 'continue', 'queue'},
    'genesis_edit': {'create', 'get', 'update', 'validate', 'preview', 'render'},
    'genesis_setup': {'manifest', 'status', 'install', 'cancel'},
}


class McpError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class HostGrant(BaseModel):
    model_config = ConfigDict(extra='forbid')
    installation_id: str = Field(pattern=r'^[a-f0-9]{24}$')
    grant_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    projects: list[str] = Field(max_length=1000)
    project_scope: Literal['selected', 'all'] = 'selected'
    rights: list[str] = Field(max_length=6)
    features: list[str] = Field(max_length=7)
    setup_features: list[str] = Field(default_factory=list, max_length=20)
    # The broker preserves up to 20 legacy folders and supplies one shared MCP inbox.
    import_roots: list[dict[str, str]] = Field(default_factory=list, max_length=21)
    allow_create: bool = False


class HostCall(BaseModel):
    model_config = ConfigDict(extra='forbid')
    tool: str = Field(max_length=50)
    arguments: dict
    grant: HostGrant
    effect_key: str | None = Field(default=None, pattern=r'^[a-f0-9]{64}$')


def requirements(tool, args):
    action = args.get('action')
    right, feature = 'read', None
    if tool == 'genesis_submit': right, feature = 'generate', args.get('kind')
    elif tool == 'genesis_queue':
        right = 'read' if action == 'list' else 'generate' if action == 'start' else 'cancel' if action == 'stop' else 'write'
        feature = 'video' if action == 'add_sequence' else args.get('entry', {}).get('kind')
    elif tool == 'genesis_job': right, feature = ('cancel' if action == 'cancel' else 'read'), args.get('kind')
    elif tool == 'genesis_video_action': right, feature = ('generate' if action == 'continue' else 'write'), 'video'
    elif tool == 'genesis_edit': right, feature = ('read' if action in {'get', 'validate', 'preview'} else 'generate' if action == 'render' else 'edit'), 'editing'
    elif tool == 'genesis_setup': right = 'install' if action in {'install', 'cancel'} else 'read'
    elif action in {'create', 'update', 'import'}: right = 'write'
    return right, feature


class McpDispatch:
    def __init__(self, app, root):
        self.app = app
        self.lock = threading.RLock()
        self.handlers = {}
        self.recovery = {}
        folder = Path(root) / 'mcp'
        folder.mkdir(parents=True, exist_ok=True)
        self.database = folder / 'receipts.sqlite3'
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS receipts (identity TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, state TEXT NOT NULL, result TEXT)')
        from genesis.automation.mcp_adapters import install_adapters
        install_adapters(self)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.database, timeout=30)
        try:
            db.execute('PRAGMA synchronous=FULL')
            with db:
                yield db
        finally:
            db.close()

    def register(self, tool, handler, *, recover=None):
        if tool not in TOOLS: raise McpError('UNKNOWN_TOOL')
        self.handlers[tool] = handler
        if recover is not None: self.recovery[tool] = recover

    def authorize(self, call):
        tool, args, grant = call.tool, call.arguments, call.grant
        expected = os.environ.get('GENESIS_MCP_INSTALLATION_ID')
        if expected and grant.installation_id != expected: raise McpError('PERMISSION_DENIED')
        if tool not in TOOLS or args.get('action') not in TOOLS[tool]: raise McpError('INVALID_INPUT')
        if any(key in args for key in ('authorization', 'source', 'clientInfo', 'executable', 'operation_id', 'grant')): raise McpError('INVALID_INPUT')
        if len(json.dumps(args, ensure_ascii=False, allow_nan=False).encode()) > 262144: raise McpError('INVALID_INPUT')
        right, feature = requirements(tool, args)
        if right not in grant.rights or feature and feature not in grant.features: raise McpError('PERMISSION_DENIED')
        for project in (args.get('project_id'), args.get('target_project_id')):
            if project is None:
                continue
            if not isinstance(project, str) or project == 'app-agent-workspace':
                raise McpError('PERMISSION_DENIED')
            if grant.project_scope == 'selected':
                if project not in grant.projects:
                    raise McpError('PERMISSION_DENIED')
            else:
                try:
                    manifest = self.app.state.projects.directory(project) / 'project.json'
                except ValueError:
                    raise McpError('PERMISSION_DENIED') from None
                if not manifest.is_file():
                    raise McpError('NOT_FOUND')
        if tool == 'genesis_projects' and args.get('action') == 'create' and not grant.allow_create: raise McpError('PERMISSION_DENIED')
        if tool == 'genesis_setup' and right == 'install' and args.get('feature') not in grant.setup_features: raise McpError('PERMISSION_DENIED')
        if right != 'read' and (not call.effect_key or not isinstance(args.get('request_key'), str)): raise McpError('INVALID_INPUT')
        return right != 'read'

    def execute(self, raw):
        call = HostCall.model_validate(raw)
        mutation = self.authorize(call)
        handler = self.handlers.get(call.tool)
        if handler is None: raise McpError('NEEDS_SETUP')
        if not mutation: return handler(call.arguments, call.grant, None)
        identity = json.dumps([call.grant.installation_id, call.grant.grant_id, call.arguments.get('project_id', 'installation'), call.arguments['request_key']], separators=(',', ':'))
        effect = hashlib.sha256(identity.encode()).hexdigest()
        if effect != call.effect_key: raise McpError('INVALID_INPUT')
        digest = hashlib.sha256(json.dumps([call.tool, call.arguments], sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        with self.lock:
            with self.connect() as db:
                previous = db.execute('SELECT fingerprint,state,result FROM receipts WHERE identity=?', (identity,)).fetchone()
            if previous:
                if previous[0] != digest: raise McpError('REQUEST_CONFLICT')
                recover = self.recovery.get(call.tool)
                if previous[1] == 'completed':
                    latest = recover(call.arguments,call.grant,effect) if recover else None
                    return latest if latest is not None else json.loads(previous[2])
                recovered = recover(call.arguments, call.grant, effect) if recover else None
                if recovered is None: raise McpError('REQUEST_INTERRUPTED')
                self.commit(identity, recovered)
                return recovered
            with self.connect() as db:
                db.execute('INSERT INTO receipts VALUES (?, ?, ?, NULL)', (identity, digest, 'admitting'))
            try:
                value = handler(call.arguments, call.grant, effect)
                self.commit(identity, value)
                return value
            except McpError as error:
                # These codes guarantee that admission made no change, so a setup/retry is safe.
                if error.code in {'NEEDS_SETUP', 'PERMISSION_DENIED', 'INVALID_INPUT', 'BUSY', 'NOT_FOUND', 'LIMIT_EXCEEDED'}:
                    with self.connect() as db: db.execute('DELETE FROM receipts WHERE identity=?', (identity,))
                raise

    def commit(self, identity, value):
        with self.connect() as db:
            db.execute('UPDATE receipts SET state=?,result=? WHERE identity=?', ('completed', json.dumps(value, ensure_ascii=False, allow_nan=False), identity))
