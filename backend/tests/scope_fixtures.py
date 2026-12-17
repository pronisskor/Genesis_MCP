"""Isolate existing service unit tests from the new external scope-judgment dependency.

Production-boundary behavior is tested separately in test_chat_scope and live tests.
This changes no queue/action/compaction assertions in existing tests.
"""
from genesis.api.app import create_app as real_create_app
from genesis.chat.scope import ScopeVerdict


def allow_scope(**kwargs):
    return ScopeVerdict(decision='allow',tasks=['prompt','materials','references','draft','queue','generation','status'])


def create_app(*args,**kwargs):
    app=real_create_app(*args,**kwargs)
    app.state.chat.scope_checker=allow_scope
    return app
