"""Private broker endpoint, excluded from the public MCP tool surface."""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from genesis.automation.mcp_dispatch import HostCall, McpError

router = APIRouter()


@router.post('/_mcp/dispatch')
def dispatch(request: Request, body: HostCall):
    try:
        return {'ok': True, 'data': request.app.state.mcp.execute(body.model_dump())}
    except McpError as error:
        return JSONResponse({'ok': False, 'error': {'code': error.code}}, status_code=422)
    except (ValidationError, ValueError, KeyError, FileNotFoundError):
        return JSONResponse({'ok': False, 'error': {'code': 'INVALID_INPUT'}}, status_code=422)
