"""main: uploaded files are not public. The only way to a file is GET /documents/{id}/download,
which needs a token and writes an audit entry."""
import importlib
import sys

import pytest
from starlette.routing import Match


@pytest.fixture
def app(monkeypatch, tmp_path):
    """The app of a fresh import of main, with an empty temporary folder as the working directory."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delitem(sys.modules, "main", raising=False)
    return importlib.import_module("main").app


def has_route(app, path):
    request = {"type": "http", "method": "GET", "path": path, "headers": []}
    return any(route.matches(request)[0] is not Match.NONE for route in app.routes)


def test_app_has_no_route_under_uploads(app):
    assert has_route(app, "/documents/1/download")  # Proves that has_route() finds a route
    assert not has_route(app, "/uploads/contract.pdf")


def test_importing_main_creates_no_folder(app, tmp_path):
    assert list(tmp_path.iterdir()) == []
