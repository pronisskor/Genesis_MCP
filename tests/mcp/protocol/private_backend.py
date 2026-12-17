"""Protocol fixture adds bounded test adapters to the actual application managers."""
import runpy
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import genesis.api.app as module
from genesis.contracts.requests import ImageRequest
from genesis.automation.mcp_dispatch import McpError
original = module.create_app


def create_app(*args, **kwargs):
    app = original(*args, **kwargs)
    def status(arguments, grant, effect):
        return {'manager':type(app.state.jobs).__name__, 'token':'private-fixture-token', 'path':str(Path(args[0]).resolve())}
    def projects(arguments, grant, effect):
        if arguments['action']=='list':
            return {'items':[{'id':identity} for identity in grant.projects]}
        project = app.state.projects.get(arguments['project_id'])
        return {'project_id':project.id,'name':project.name}
    def submit(arguments, grant, effect):
        body = ImageRequest(project_id=arguments['project_id'], **arguments['request'])
        with app.state.jobs.submission_context(submission_key=effect):
            job = app.state.jobs.submit('image',body.project_id,body)
        return {'accepted':True,'job_id':job.id,'project_id':job.project_id,'state':job.state}
    def recover(arguments, grant, effect):
        record = app.state.jobs.ledger.find(effect)
        if record:
            job=record['job']
            return {'accepted':True,'job_id':job['id'],'project_id':job['project_id'],'state':job['state']}
    def job(arguments, grant, effect):
        current=app.state.jobs.get(arguments['job_id'])
        if current.project_id!=arguments['project_id']:raise McpError('PERMISSION_DENIED')
        if arguments['action']=='cancel':current=app.state.jobs.cancel(current.id)
        return {'job_id':current.id,'project_id':current.project_id,'state':current.state}
    for tool, handler in [('genesis_status',status),('genesis_projects',projects),('genesis_job',job)]:app.state.mcp.register(tool,handler)
    app.state.mcp.register('genesis_submit',submit,recover=recover)
    return app


module.create_app=create_app
runpy.run_path(str(Path(__file__).parents[1]/'service/private_backend.py'),run_name='__main__')
