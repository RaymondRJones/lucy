from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess

from fastapi import FastAPI, File, UploadFile
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
import pytest

from app.api.routes import router
from app.core.config import Settings
from app.core.request_guard import READ_ONLY_METHODS, add_request_guards
from app.main import app

REPO_ROOT = Path(__file__).resolve().parents[3]
EVIL = "http://evil.example"
CHANGING_ROUTES = [
    (method, re.sub(r"{\w+}", "00000000-0000-0000-0000-000000000404", f"/api/v1{route.path}"))
    for route in router.routes
    if isinstance(route, APIRoute)
    for method in route.methods - READ_ONLY_METHODS
]


def _guarded_client(settings: Settings, base_url: str) -> tuple[TestClient, list[str]]:
    """Returns a client for a small guarded app, and the list of changes that reached its routes."""
    changes: list[str] = []
    guarded = FastAPI()
    add_request_guards(guarded, settings)

    @guarded.get("/read")
    def read():
        return {"status": "ok"}

    @guarded.post("/change")
    def change():
        changes.append("change")

    @guarded.post("/upload")
    async def upload(file: UploadFile = File(...)):
        changes.append("upload")

    return TestClient(guarded, base_url=base_url), changes


@pytest.fixture
def default_settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.delenv("GREEN_CARD_PACKET_ALLOWED_HOSTS")
    return Settings(_env_file=None)


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000", "localhost", "LOCALHOST:8001"])
def test_local_hosts_are_allowed(default_settings: Settings, host: str) -> None:
    client, _ = _guarded_client(default_settings, "http://localhost:8000")

    assert client.get("/read", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize(
    "host", ["evil.example", "evil.example:8000", "localhost.evil.example", "192.168.1.23:8000", "testserver", ""]
)
def test_other_hosts_are_refused(default_settings: Settings, host: str) -> None:
    client, changes = _guarded_client(default_settings, "http://localhost:8000")

    # A rebound page is same-origin with the host name it was opened at.
    headers = {"Host": host, "Origin": f"http://{host}", "Sec-Fetch-Site": "same-origin"}

    assert client.get("/read", headers=headers).status_code == 400
    assert client.post("/change", headers=headers).status_code == 400
    assert changes == []


def test_real_app_refuses_an_unknown_host() -> None:
    response = TestClient(app).get("/api/v1/cases", headers={"Host": "evil.example"})

    assert response.status_code == 400
    assert response.text == "Invalid host header"


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://localhost:3000", "Sec-Fetch-Site": "same-site"},
        {"Origin": "http://127.0.0.1:3000", "Sec-Fetch-Site": "cross-site"},
        # The API's own /docs page.
        {"Origin": "http://localhost:8000", "Sec-Fetch-Site": "same-origin"},
        {"Sec-Fetch-Site": "same-origin"},
        # Command-line tools.
        {},
    ],
)
def test_changes_from_allowed_pages_and_tools_run(default_settings: Settings, headers: dict[str, str]) -> None:
    client, changes = _guarded_client(default_settings, "http://localhost:8000")

    assert client.post("/change", headers=headers).status_code == 200
    assert client.post("/upload", headers=headers, files={"file": b"x"}).status_code == 200
    assert changes == ["change", "upload"]


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": EVIL, "Sec-Fetch-Site": "cross-site"},
        {"Origin": EVIL},
        # Sandboxed frames and some redirects.
        {"Origin": "null"},
        {"Origin": ""},
        # Another app on this computer.
        {"Origin": "http://localhost:5173", "Sec-Fetch-Site": "same-site"},
        {"Origin": "https://localhost:3000"},
        {"Origin": "http://localhost:3000.evil.example"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
    ],
)
def test_changes_from_other_pages_never_run(default_settings: Settings, headers: dict[str, str]) -> None:
    client, changes = _guarded_client(default_settings, "http://localhost:8000")

    refused = client.post("/change", headers=headers)

    assert refused.status_code == 403
    assert "http://localhost:3000" in refused.json()["detail"]
    assert client.post("/upload", headers=headers, files={"file": b"x"}).status_code == 403
    assert changes == []


@pytest.mark.parametrize(("method", "path"), CHANGING_ROUTES)
def test_every_changing_route_refuses_another_site(method: str, path: str) -> None:
    response = TestClient(app).request(method, path, headers={"Origin": EVIL})

    assert response.status_code == 403


def test_downloads_opened_as_links_still_work(default_settings: Settings) -> None:
    client, _ = _guarded_client(default_settings, "http://localhost:8000")

    assert client.get("/read").status_code == 200
    # A link from http://127.0.0.1:3000 to http://localhost:8000 is cross-site.
    assert client.get("/read", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200


def test_web_app_can_read_why_the_host_was_refused(default_settings: Settings) -> None:
    client, _ = _guarded_client(default_settings, "http://localhost:8000")

    response = client.get("/read", headers={"Host": "evil.example", "Origin": "http://localhost:3000"})

    assert response.status_code == 400
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "access-control-allow-origin" not in client.get("/read", headers={"Origin": EVIL}).headers


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")
def test_lan_mode_allows_only_the_shared_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    script = (
        f"import {{ lanApiEnv }} from {json.dumps((REPO_ROOT / 'scripts' / 'lan-access.mjs').as_uri())};"
        "console.log(JSON.stringify(lanApiEnv({ lanHost: '192.168.1.23', shareHost: 'My-PC.local', webPort: 3001 })));"
    )
    output = subprocess.run(
        ["node", "--input-type=module", "--eval", script], capture_output=True, text=True, check=True
    ).stdout
    for name, value in json.loads(output).items():
        monkeypatch.setenv(name, value)
    client, changes = _guarded_client(Settings(_env_file=None), "http://192.168.1.23:8001")

    for host in ("192.168.1.23", "my-pc.local", "localhost", "127.0.0.1"):
        headers = {"Host": f"{host}:8001", "Origin": f"http://{host}:3001"}
        assert client.get("/read", headers=headers).headers["access-control-allow-origin"] == headers["Origin"]
        assert client.post("/change", headers=headers).status_code == 200
    assert len(changes) == 4

    assert client.get("/read", headers={"Host": "192.168.1.99:8001"}).status_code == 400
    assert client.post("/change", headers={"Origin": EVIL}).status_code == 403
    assert client.post("/change", headers={"Origin": "http://192.168.1.99:3001"}).status_code == 403
    assert len(changes) == 4
