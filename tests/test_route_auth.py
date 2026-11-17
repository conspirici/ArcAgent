"""Every route except the explicit public ones must reject a request with no
Firebase token. Guards against a router being mounted without the auth
dependency (e.g. during a restructure)."""
import re

import pytest
from fastapi.testclient import TestClient

from backend.app.main import app

PUBLIC = {"GET /health", "GET /api/health", "GET /", "GET /auth/google/callback"}

# No `with`: the lifespan (DB init) isn't needed to test the auth gate.
client = TestClient(app)


def _routes():
    spec = app.openapi()
    for path, ops in spec["paths"].items():
        for method in ops:
            yield method.upper(), path


@pytest.mark.parametrize("method,path", sorted(_routes()))
def test_route_requires_token(method, path):
    key = f"{method} {path}"
    if key in PUBLIC:
        return
    url = re.sub(r"\{[^}]+\}", "1", path)
    response = client.request(method, url)
    assert response.status_code == 401, f"{key} answered {response.status_code} without a token"


def test_public_routes_exist():
    assert PUBLIC <= {f"{m} {p}" for m, p in _routes()}


def test_websocket_requires_token():
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect("/ws/intelligence"):
            pass
    assert exc.value.code == 4401
