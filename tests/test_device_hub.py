"""Integration tests for device enrollment, SIM SMS queues and call-log sync."""
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture
def hub(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    for name in ("templates", "static"):
        (tmp_path / name).symlink_to(ROOT / name, target_is_directory=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(ROOT))
    for name in ("main", "device_hub"):
        sys.modules.pop(name, None)
    import main
    return TestClient(main.app), main


def paired_device(client, main):
    client.post("/login", data={"pw": main.HUB_PASSWORD})
    code = client.post("/api/dashboard/pairing-code", json={}).json()["code"]
    response = client.post("/api/devices/pair", json={
        "code": code,
        "device_name": "Test handset",
        "model": "Pixel test",
        "android_version": "15",
        "sim_cards": [{"subscriptionId": 7, "slotIndex": 0, "displayName": "SIM 1"}],
    })
    assert response.status_code == 200, response.text
    return response.json()


def test_pairing_code_is_one_time_and_device_token_is_required(hub):
    c, main = hub
    c.post("/login", data={"pw": main.HUB_PASSWORD})
    code = c.post("/api/dashboard/pairing-code", json={}).json()["code"]
    payload = {"code": code, "device_name": "My phone", "sim_cards": []}
    paired = c.post("/api/devices/pair", json=payload)
    assert paired.status_code == 200
    assert c.post("/api/devices/pair", json=payload).status_code == 400
    device_id = paired.json()["device_id"]
    assert c.post(f"/api/device/{device_id}/heartbeat", json={}).status_code == 401
    auth = {"Authorization": "Bearer " + paired.json()["device_token"]}
    assert c.post(f"/api/device/{device_id}/heartbeat", json={"battery_percent": 82}, headers=auth).status_code == 200
    listed = c.get("/api/dashboard/devices").json()
    assert listed[0]["battery_percent"] == 82 and listed[0]["online"] is True


def test_sms_ingest_deduplicates_and_dashboard_lists_message(hub):
    c, main = hub
    paired = paired_device(c, main)
    auth = {"Authorization": "Bearer " + paired["device_token"]}
    device_id = paired["device_id"]
    item = {"sim_subscription_id": 7, "address": "+2348012345678", "body": "Hello", "timestamp_ms": 1780000000000, "dedupe_key": "sms-local-123"}
    first = c.post(f"/api/device/{device_id}/sms/incoming", json={"items": [item]}, headers=auth)
    second = c.post(f"/api/device/{device_id}/sms/incoming", json={"items": [item]}, headers=auth)
    assert first.json()["inserted"] == 1
    assert second.json()["inserted"] == 0
    rows = c.get("/api/dashboard/sms").json()
    assert len(rows) == 1 and rows[0]["body"] == "Hello"


def test_sms_outbox_and_call_log_sync(hub):
    c, main = hub
    paired = paired_device(c, main)
    auth = {"Authorization": "Bearer " + paired["device_token"]}
    device_id = paired["device_id"]

    queued = c.post("/api/dashboard/sms/send", json={
        "device_id": device_id, "sim_subscription_id": 7,
        "recipient": "+2348012345678", "body": "Reply from Cloud Hub"
    })
    assert queued.status_code == 200, queued.text
    outbox = c.get(f"/api/device/{device_id}/outbox", headers=auth)
    assert len(outbox.json()) == 1
    message_id = outbox.json()[0]["id"]
    ack = c.post(f"/api/device/{device_id}/outbox/{message_id}/ack", json={"ok": True}, headers=auth)
    assert ack.json()["status"] == "submitted"
    assert c.get(f"/api/device/{device_id}/outbox", headers=auth).json() == []

    call = {"phone_number": "+2348012345678", "contact_name": "Alex", "call_type": "missed", "timestamp_ms": 1780000000000, "duration_seconds": 0, "subscription_id": "7", "dedupe_key": "call-log-22"}
    assert c.post(f"/api/device/{device_id}/calls/sync", json={"items": [call]}, headers=auth).json()["inserted"] == 1
    assert c.post(f"/api/device/{device_id}/calls/sync", json={"items": [call]}, headers=auth).json()["inserted"] == 0
    calls = c.get("/api/dashboard/calls").json()
    assert len(calls) == 1 and calls[0]["call_type"] == "missed"


def test_revoked_device_cannot_sync(hub):
    c, main = hub
    paired = paired_device(c, main)
    auth = {"Authorization": "Bearer " + paired["device_token"]}
    device_id = paired["device_id"]
    assert c.post(f"/api/dashboard/devices/{device_id}/revoke", json={}).json()["status"] == "revoked"
    assert c.post(f"/api/device/{device_id}/heartbeat", json={}, headers=auth).status_code == 401


def test_device_center_is_login_protected_and_renders_controls(hub):
    c, main = hub
    assert c.get("/control", follow_redirects=False).status_code == 303
    c.post("/login", data={"pw": main.HUB_PASSWORD})
    page = c.get("/control")
    assert page.status_code == 200
    assert "Connect an Android phone" in page.text
    assert "Screen mirroring" in page.text
    assert "No Assistive Touch-style floating overlay" in page.text


def test_authenticated_screen_stream_relays_frames_and_only_tap_commands(hub):
    c, main = hub
    paired = paired_device(c, main)
    device_id = paired["device_id"]
    auth = {"Authorization": "Bearer " + paired["device_token"]}
    with c.websocket_connect(f"/ws/device/{device_id}/screen", headers=auth) as phone:
        with c.websocket_connect(f"/ws/dashboard/screen/{device_id}") as viewer:
            phone.send_bytes(b"jpeg-frame")
            assert viewer.receive_bytes() == b"jpeg-frame"
            viewer.send_text('{"type":"tap","points":[{"x":0.2,"y":0.8}]}')
            assert phone.receive_text() == '{"type": "tap", "points": [{"x": 0.2, "y": 0.8}]}'
            viewer.send_text('{"type":"shell","command":"id"}')
            # No unsupported command is forwarded.
            viewer.send_text('{"type":"ping"}')
            phone.send_text('{"type":"ping"}')
            assert phone.receive_text() == '{"type": "pong"}'


def test_android_companion_uses_passive_overlay_without_assistive_touch_controls():
    manifest = (ROOT / "android-companion/app/src/main/AndroidManifest.xml").read_text(encoding="utf-8")
    overlay = (ROOT / "android-companion/app/src/main/java/com/cloudhub/companion/overlay/CloudHubOverlayService.kt").read_text(encoding="utf-8")
    assert "android.permission.SYSTEM_ALERT_WINDOW" in manifest
    assert ".overlay.CloudHubOverlayService" in manifest
    assert "TYPE_APPLICATION_OVERLAY" in overlay
    assert "FLAG_NOT_TOUCHABLE" in overlay
    assert "Button(" not in overlay
    assert "Assistive Touch" in overlay
    assert "BIND_ACCESSIBILITY_SERVICE" in manifest
    assert "FOREGROUND_SERVICE_REMOTE_MESSAGING" in manifest
