"""Offline suite: external HTTP is forbidden unless an individual test supplies its mock."""
import pytest
import requests


@pytest.fixture(autouse=True)
def no_external_http(monkeypatch):
    def forbidden(*args,**kwargs):
        raise AssertionError('External HTTP disabled in offline tests; use a fixture/session mock')
    monkeypatch.setattr(requests.sessions.Session,'request',forbidden)
