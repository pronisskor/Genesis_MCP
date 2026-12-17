"""Only calculation readiness is replaced; all MCP adapters remain production code."""
import runpy, sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import genesis.api.app as module
from genesis.automation.mcp_dispatch import McpError
original=module.create_app
def create_app(*args,**kwargs):
    app=original(*args,**kwargs)
    def fixture_readiness(kind,model=None):
        if kind!='image':raise McpError('NEEDS_SETUP')
    app.state.mcp_adapters.ensure_ready=fixture_readiness
    return app
module.create_app=create_app
runpy.run_path(str(Path(__file__).parents[1]/'service/private_backend.py'),run_name='__main__')
