"""Regression tests for the Starlette 1.0 breakage.

Starlette 1.0 (2026-03-22) removed:
  * TemplateResponse(name, context)  -> must be TemplateResponse(request, name, context)
  * Router.on_event / on_startup / on_shutdown -> use `lifespan`

The AST tests need no third-party packages. The HTTP smoke test is skipped
unless fastapi + httpx are installed (pip install fastapi httpx pytest).
"""
import ast
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAIN = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))


def _calls(attr):
    return [
        n for n in ast.walk(MAIN)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == attr
    ]


def test_template_response_takes_request_first():
    calls = _calls("TemplateResponse")
    assert len(calls) >= 3, "expected login, setup and dashboard routes"
    for c in calls:
        first = c.args[0]
        assert isinstance(first, ast.Name) and first.id == "request", (
            f"line {c.lineno}: TemplateResponse must be called as "
            f"(request, name, context) on Starlette >= 1.0"
        )


def test_request_not_smuggled_in_context_dict():
    for c in _calls("TemplateResponse"):
        for arg in c.args[1:]:
            if isinstance(arg, ast.Dict):
                keys = [k.value for k in arg.keys if isinstance(k, ast.Constant)]
                assert "request" not in keys, f"line {c.lineno}: drop 'request' from context"


def test_no_default_credentials_in_source():
    for path in list(ROOT.glob("*.py")) + list((ROOT / "workers").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for default in ("admin123", "secret123"):
            assert default not in text, f"{path.name} still contains the default {default!r}"


def test_password_is_never_put_in_a_url():
    for tpl in (ROOT / "templates").glob("*.html"):
        assert "pw={{" not in tpl.read_text(encoding="utf-8"), tpl.name
    assert "?pw=" not in (ROOT / "main.py").read_text(encoding="utf-8")


def test_no_removed_on_event_decorator():
    assert not _calls("on_event"), "app.on_event was removed from Starlette 1.0; use lifespan"


@pytest.fixture
def client(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    for d in ("templates", "static"):
        (tmp_path / d).symlink_to(ROOT / d, target_is_directory=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(ROOT))
    sys.modules.pop("main", None)
    import main

    # NOT used as a context manager on purpose: lifespan (which spawns the
    # WhatsApp/Telegram/scraper subprocesses) must not run in tests.
    return TestClient(main.app), main


def test_pages_render_and_login_flow(client):
    c, main = client
    assert c.get("/healthz").json() == {"status": "ok"}
    assert "Cloud Hub Login" in c.get("/").text
    assert c.get("/setup", follow_redirects=False).status_code == 303   # not logged in

    bad = c.post("/login", data={"pw": "wrong"})
    assert bad.status_code == 401 and "Wrong password" in bad.text

    ok = c.post("/login", data={"pw": main.HUB_PASSWORD}, follow_redirects=False)
    assert ok.status_code == 303 and "hub_auth" in ok.headers["set-cookie"]
    assert "HttpOnly" in ok.headers["set-cookie"]
    assert "Unified Cloud Hub" in c.get("/").text
    assert "Cloud Hub Setup" in c.get("/setup").text


def test_outbox_is_only_consumed_after_ack(client):
    c, main = client
    c.post("/login", data={"pw": main.HUB_PASSWORD})
    c.post("/send-reply", data={"platform": "WhatsApp", "chat_id": "1", "reply_text": "hi"})
    key = {"x-api-key": main.API_SECRET}

    first = c.get("/api/outbox", params={"platform": "WhatsApp"}, headers=key).json()
    again = c.get("/api/outbox", params={"platform": "WhatsApp"}, headers=key).json()
    assert len(first) == 1 and first == again          # fetching does not consume

    assert c.post(f"/api/outbox/{first[0]['id']}/ack", headers=key).status_code == 200
    assert c.get("/api/outbox", params={"platform": "WhatsApp"}, headers=key).json() == []


def test_secrets_are_required_by_api_and_pages(client):
    c, main = client
    assert c.get("/api/outbox", params={"platform": "WhatsApp"}).status_code == 401
    assert c.post("/send-reply", data={"platform": "WhatsApp", "chat_id": "1", "reply_text": "x"}).status_code == 401
    assert c.get("/qr.png").status_code == 401
