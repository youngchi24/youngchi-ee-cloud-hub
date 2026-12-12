"""Device pairing, physical-SIM SMS, call-log sync and screen relay APIs.

Device credentials are random bearer tokens stored only as SHA-256 hashes.
This module deliberately exposes no shell, arbitrary file, or arbitrary command API.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import sqlite3
import time
import uuid
import threading
from functools import wraps
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Cookie, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

log = logging.getLogger("cloud-hub.devices")
router = APIRouter()

DB: sqlite3.Connection | None = None
DB_LOCK = threading.RLock()
IS_AUTHED = None

# device_id -> {"socket": WebSocket, "viewers": set[WebSocket]}
STREAMS: dict[str, dict[str, Any]] = {}
PAIR_ATTEMPTS: dict[str, list[float]] = {}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat(timespec="seconds")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def db() -> sqlite3.Connection:
    assert DB is not None
    return DB


def init_device_hub(data_dir: Path, is_authed) -> None:
    global DB, IS_AUTHED
    IS_AUTHED = is_authed
    path = data_dir / "device_hub.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    DB = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
    DB.row_factory = sqlite3.Row
    DB.execute("PRAGMA journal_mode=WAL")
    DB.execute("PRAGMA busy_timeout=30000")
    DB.executescript("""
    CREATE TABLE IF NOT EXISTS devices (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        model TEXT NOT NULL DEFAULT '',
        android_version TEXT NOT NULL DEFAULT '',
        token_hash TEXT NOT NULL,
        sim_cards_json TEXT NOT NULL DEFAULT '[]',
        created_at TEXT NOT NULL,
        last_seen TEXT,
        battery_percent INTEGER,
        revoked INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS pairing_codes (
        code_hash TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL,
        used INTEGER NOT NULL DEFAULT 0,
        attempts INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS sms_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id TEXT NOT NULL,
        sim_subscription_id INTEGER,
        direction TEXT NOT NULL,
        address TEXT NOT NULL,
        body TEXT NOT NULL,
        timestamp_ms INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'received',
        dedupe_key TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_sms_time ON sms_messages(timestamp_ms DESC);
    CREATE TABLE IF NOT EXISTS sms_outbox (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id TEXT NOT NULL,
        sim_subscription_id INTEGER,
        recipient TEXT NOT NULL,
        body TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'queued',
        attempts INTEGER NOT NULL DEFAULT 0,
        leased_at TEXT,
        error TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_sms_outbox_queue ON sms_outbox(device_id, status, id);
    CREATE TABLE IF NOT EXISTS call_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id TEXT NOT NULL,
        phone_number TEXT NOT NULL,
        contact_name TEXT NOT NULL DEFAULT '',
        call_type TEXT NOT NULL,
        timestamp_ms INTEGER NOT NULL,
        duration_seconds INTEGER NOT NULL DEFAULT 0,
        subscription_id TEXT NOT NULL DEFAULT '',
        dedupe_key TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_call_time ON call_logs(timestamp_ms DESC);
    """)
    DB.commit()


def db_locked(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        with DB_LOCK:
            return fn(*args, **kwargs)
    return wrapped


def check_browser(request: Request, hub_auth: str | None) -> None:
    if not IS_AUTHED or not IS_AUTHED(hub_auth):
        raise HTTPException(status_code=401, detail="Unauthorized")
    origin = request.headers.get("origin")
    if origin:
        from urllib.parse import urlparse
        allowed = {request.headers.get("host"), request.headers.get("x-forwarded-host")}
        if urlparse(origin).netloc not in allowed:
            raise HTTPException(status_code=403, detail="Cross-site request blocked")


def device_row(device_id: str, authorization: str | None):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Device bearer token required")
    raw = authorization[7:].strip()
    if len(raw) < 40:
        raise HTTPException(status_code=401, detail="Invalid device token")
    row = db().execute(
        "SELECT * FROM devices WHERE id = ? AND revoked = 0 AND token_hash = ?",
        (device_id, token_hash(raw)),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="Device not found or access revoked")
    return row


class PairRequest(BaseModel):
    code: str = Field(min_length=6, max_length=16)
    device_name: str = Field(min_length=1, max_length=60)
    model: str = Field(default="", max_length=120)
    android_version: str = Field(default="", max_length=40)
    sim_cards: list[dict[str, Any]] = Field(default_factory=list, max_length=4)


class HeartbeatRequest(BaseModel):
    model: str = Field(default="", max_length=120)
    android_version: str = Field(default="", max_length=40)
    sim_cards: list[dict[str, Any]] = Field(default_factory=list, max_length=4)
    battery_percent: int | None = Field(default=None, ge=0, le=100)


class SmsIncoming(BaseModel):
    sim_subscription_id: int | None = None
    direction: str = Field(default="inbound", pattern="^(inbound|outbound)$")
    address: str = Field(min_length=1, max_length=40)
    body: str = Field(max_length=5000)
    timestamp_ms: int = Field(ge=0)
    dedupe_key: str = Field(min_length=8, max_length=160)


class SmsIncomingBatch(BaseModel):
    items: list[SmsIncoming] = Field(max_length=100)


class CallRecord(BaseModel):
    phone_number: str = Field(default="", max_length=40)
    contact_name: str = Field(default="", max_length=120)
    call_type: str = Field(pattern="^(incoming|outgoing|missed|rejected|blocked|unknown)$")
    timestamp_ms: int = Field(ge=0)
    duration_seconds: int = Field(default=0, ge=0, le=86400)
    subscription_id: str = Field(default="", max_length=80)
    dedupe_key: str = Field(min_length=8, max_length=160)


class CallBatch(BaseModel):
    items: list[CallRecord] = Field(max_length=500)


class SendSmsRequest(BaseModel):
    device_id: str = Field(min_length=10, max_length=64)
    sim_subscription_id: int | None = None
    recipient: str = Field(min_length=3, max_length=40)
    body: str = Field(min_length=1, max_length=5000)


class SmsAck(BaseModel):
    ok: bool
    error: str = Field(default="", max_length=300)
    delivered: bool = False


@router.post("/api/dashboard/pairing-code")
@db_locked
def create_pairing_code(request: Request, hub_auth: str | None = Cookie(default=None)):
    check_browser(request, hub_auth)
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    code = "".join(secrets.choice(alphabet) for _ in range(8))
    expires = utc_now() + timedelta(minutes=15)
    db().execute("DELETE FROM pairing_codes WHERE used=1 OR expires_at < ?", (iso_now(),))
    db().execute(
        "INSERT INTO pairing_codes(code_hash, created_at, expires_at) VALUES(?,?,?)",
        (token_hash(code), iso_now(), expires.isoformat(timespec="seconds")),
    )
    db().commit()
    return {"code": code, "expires_at": expires.isoformat(timespec="seconds"), "instructions": "Enter this code in the Cloud Hub Android companion. It expires in 15 minutes and can only be used once."}


@router.post("/api/devices/pair")
@db_locked
def pair_device(payload: PairRequest, request: Request):
    ip = request.client.host if request.client else "unknown"
    now = time.time()
    attempts = [t for t in PAIR_ATTEMPTS.get(ip, []) if now - t < 600]
    if len(attempts) >= 15:
        raise HTTPException(status_code=429, detail="Too many pairing attempts. Try again in 10 minutes.")
    attempts.append(now)
    PAIR_ATTEMPTS[ip] = attempts
    code = payload.code.strip().upper()
    row = db().execute("SELECT * FROM pairing_codes WHERE code_hash = ?", (token_hash(code),)).fetchone()
    if row is None or row["used"] or row["attempts"] >= 5 or row["expires_at"] < iso_now():
        if row is not None:
            db().execute("UPDATE pairing_codes SET attempts = attempts + 1 WHERE code_hash = ?", (token_hash(code),))
            db().commit()
        raise HTTPException(status_code=400, detail="Pairing code is invalid, expired, or already used")
    device_id = str(uuid.uuid4())
    device_token = secrets.token_urlsafe(48)
    safe_sims = payload.sim_cards[:4]
    db().execute(
        "INSERT INTO devices(id,name,model,android_version,token_hash,sim_cards_json,created_at,last_seen) VALUES(?,?,?,?,?,?,?,?)",
        (device_id, payload.device_name.strip(), payload.model.strip(), payload.android_version.strip(), token_hash(device_token), json.dumps(safe_sims), iso_now(), iso_now()),
    )
    db().execute("UPDATE pairing_codes SET used = 1 WHERE code_hash = ?", (token_hash(code),))
    db().commit()
    return {"device_id": device_id, "device_token": device_token, "status": "paired", "warning": "Store this token securely. It is only returned once."}


@router.post("/api/device/{device_id}/heartbeat")
@db_locked
def device_heartbeat(device_id: str, payload: HeartbeatRequest, authorization: str | None = Header(default=None)):
    device_row(device_id, authorization)
    db().execute(
        "UPDATE devices SET last_seen=?, model=?, android_version=?, sim_cards_json=?, battery_percent=? WHERE id=?",
        (iso_now(), payload.model.strip(), payload.android_version.strip(), json.dumps(payload.sim_cards[:4]), payload.battery_percent, device_id),
    )
    db().commit()
    return {"status": "online", "server_time": iso_now()}


@router.post("/api/device/{device_id}/sms/incoming")
@db_locked
def ingest_sms(device_id: str, payload: SmsIncomingBatch, authorization: str | None = Header(default=None)):
    device_row(device_id, authorization)
    inserted = 0
    for item in payload.items:
        cursor = db().execute(
            "INSERT OR IGNORE INTO sms_messages(device_id,sim_subscription_id,direction,address,body,timestamp_ms,status,dedupe_key,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (device_id, item.sim_subscription_id, item.direction, item.address.strip(), item.body, item.timestamp_ms, "received" if item.direction == "inbound" else "sent_on_device", f"{device_id}:{item.dedupe_key}", iso_now()),
        )
        inserted += max(cursor.rowcount, 0)
    db().commit()
    db().execute("UPDATE devices SET last_seen=? WHERE id=?", (iso_now(), device_id))
    db().commit()
    return {"status": "ok", "inserted": inserted, "received": len(payload.items)}


@router.post("/api/device/{device_id}/calls/sync")
@db_locked
def ingest_calls(device_id: str, payload: CallBatch, authorization: str | None = Header(default=None)):
    device_row(device_id, authorization)
    inserted = 0
    for item in payload.items:
        cursor = db().execute(
            "INSERT OR IGNORE INTO call_logs(device_id,phone_number,contact_name,call_type,timestamp_ms,duration_seconds,subscription_id,dedupe_key,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (device_id, item.phone_number, item.contact_name, item.call_type, item.timestamp_ms, item.duration_seconds, item.subscription_id, f"{device_id}:{item.dedupe_key}", iso_now()),
        )
        inserted += max(cursor.rowcount, 0)
    db().commit()
    db().execute("UPDATE devices SET last_seen=? WHERE id=?", (iso_now(), device_id))
    db().commit()
    return {"status": "ok", "inserted": inserted, "received": len(payload.items)}


@router.get("/api/device/{device_id}/outbox")
@db_locked
def device_outbox(device_id: str, authorization: str | None = Header(default=None)):
    device_row(device_id, authorization)
    stale = (utc_now() - timedelta(minutes=2)).isoformat(timespec="seconds")
    now = iso_now()
    rows = db().execute(
        "SELECT id,sim_subscription_id,recipient,body,attempts FROM sms_outbox "
        "WHERE device_id=? AND (status='queued' OR (status='in_flight' AND leased_at < ?)) ORDER BY id LIMIT 20",
        (device_id, stale),
    ).fetchall()
    ids = [row["id"] for row in rows]
    if ids:
        db().executemany("UPDATE sms_outbox SET status='in_flight', leased_at=?, attempts=attempts+1, updated_at=? WHERE id=?", [(now, now, i) for i in ids])
        db().commit()
    return [{"id": r["id"], "sim_subscription_id": r["sim_subscription_id"], "recipient": r["recipient"], "body": r["body"], "attempts": r["attempts"] + 1} for r in rows]


@router.post("/api/device/{device_id}/outbox/{message_id}/ack")
@db_locked
def device_outbox_ack(device_id: str, message_id: int, payload: SmsAck, authorization: str | None = Header(default=None)):
    device_row(device_id, authorization)
    row = db().execute("SELECT * FROM sms_outbox WHERE id=? AND device_id=?", (message_id, device_id)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Message not found")
    if payload.ok:
        status = "delivered" if payload.delivered else "submitted"
        db().execute("UPDATE sms_outbox SET status=?, error='', updated_at=? WHERE id=?", (status, iso_now(), message_id))
        if status == "submitted":
            db().execute(
                "INSERT OR IGNORE INTO sms_messages(device_id,sim_subscription_id,direction,address,body,timestamp_ms,status,dedupe_key,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (device_id, row["sim_subscription_id"], "outbound", row["recipient"], row["body"], int(time.time() * 1000), "submitted", f"outbox:{message_id}", iso_now()),
            )
    else:
        if row["status"] in ("submitted", "delivered"):
            status = row["status"]
        else:
            status = "failed" if row["attempts"] >= 5 else "queued"
            db().execute("UPDATE sms_outbox SET status=?, error=?, leased_at=NULL, updated_at=? WHERE id=?", (status, payload.error or "Android could not submit SMS", iso_now(), message_id))
    db().commit()
    return {"status": status}


@router.get("/api/dashboard/devices")
@db_locked
def list_devices(request: Request, hub_auth: str | None = Cookie(default=None)):
    check_browser(request, hub_auth)
    rows = db().execute("SELECT id,name,model,android_version,sim_cards_json,created_at,last_seen,battery_percent,revoked FROM devices ORDER BY created_at DESC").fetchall()
    now = utc_now()
    output = []
    for row in rows:
        try:
            seen = datetime.fromisoformat(row["last_seen"]) if row["last_seen"] else None
        except ValueError:
            seen = None
        online = bool(seen and (now - seen).total_seconds() < 120 and not row["revoked"])
        output.append({"id": row["id"], "name": row["name"], "model": row["model"], "android_version": row["android_version"], "sim_cards": json.loads(row["sim_cards_json"] or "[]"), "created_at": row["created_at"], "last_seen": row["last_seen"], "battery_percent": row["battery_percent"], "online": online, "revoked": bool(row["revoked"])})
    return output


@router.post("/api/dashboard/devices/{device_id}/revoke")
async def revoke_device(device_id: str, request: Request, hub_auth: str | None = Cookie(default=None)):
    check_browser(request, hub_auth)
    with DB_LOCK:
        cursor = db().execute("UPDATE devices SET revoked=1 WHERE id=?", (device_id,))
        db().commit()
    if cursor.rowcount == 0:
        raise HTTPException(status_code=404, detail="Device not found")
    state = STREAMS.pop(device_id, None)
    if state:
        sockets = ([state["socket"]] if state.get("socket") else []) + list(state.get("viewers", set()))
        for socket in sockets:
            try:
                await socket.close(code=1008, reason="Device access revoked")
            except Exception:
                pass
    return {"status": "revoked"}


@router.get("/api/dashboard/sms")
@db_locked
def list_sms(request: Request, limit: int = 200, hub_auth: str | None = Cookie(default=None)):
    check_browser(request, hub_auth)
    limit = min(max(limit, 1), 500)
    rows = db().execute(
        "SELECT s.*,d.name AS device_name FROM sms_messages s LEFT JOIN devices d ON d.id=s.device_id ORDER BY timestamp_ms DESC LIMIT ?", (limit,)
    ).fetchall()
    return [dict(r) for r in rows]


@router.get("/api/dashboard/calls")
@db_locked
def list_calls(request: Request, limit: int = 200, hub_auth: str | None = Cookie(default=None)):
    check_browser(request, hub_auth)
    limit = min(max(limit, 1), 500)
    rows = db().execute(
        "SELECT c.*,d.name AS device_name FROM call_logs c LEFT JOIN devices d ON d.id=c.device_id ORDER BY timestamp_ms DESC LIMIT ?", (limit,)
    ).fetchall()
    return [dict(r) for r in rows]


@router.post("/api/dashboard/sms/send")
@db_locked
def queue_sms(payload: SendSmsRequest, request: Request, hub_auth: str | None = Cookie(default=None)):
    check_browser(request, hub_auth)
    device = db().execute("SELECT id FROM devices WHERE id=? AND revoked=0", (payload.device_id,)).fetchone()
    if device is None:
        raise HTTPException(status_code=404, detail="Connected device not found")
    normalized = re.sub(r"[\s()-]", "", payload.recipient)
    if not re.fullmatch(r"\+?[0-9]{5,20}", normalized):
        raise HTTPException(status_code=422, detail="Enter a valid phone number, preferably in international format")
    now = iso_now()
    cursor = db().execute(
        "INSERT INTO sms_outbox(device_id,sim_subscription_id,recipient,body,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
        (payload.device_id, payload.sim_subscription_id, normalized, payload.body.strip(), "queued", now, now),
    )
    db().commit()
    return {"id": cursor.lastrowid, "status": "queued", "note": "The Android companion must be online and have SMS permission and cellular service. 'Submitted' means Android accepted the message for sending, not that the recipient received it."}


@router.websocket("/ws/device/{device_id}/screen")
async def device_screen_socket(websocket: WebSocket, device_id: str):
    try:
        with DB_LOCK:
            device_row(device_id, websocket.headers.get("authorization"))
    except HTTPException:
        await websocket.close(code=4401)
        return
    await websocket.accept()
    old = STREAMS.get(device_id)
    if old and old.get("socket") is not None:
        try:
            await old["socket"].close(code=4001, reason="Replaced by a newer device stream")
        except Exception:
            pass
    viewers = old.get("viewers", set()) if old else set()
    STREAMS[device_id] = {"socket": websocket, "viewers": viewers}
    try:
        while True:
            event = await websocket.receive()
            if event.get("type") == "websocket.disconnect":
                break
            frame = event.get("bytes")
            if frame:
                stale = []
                for viewer in list(viewers):
                    try:
                        await viewer.send_bytes(frame)
                    except Exception:
                        stale.append(viewer)
                for viewer in stale:
                    viewers.discard(viewer)
            elif event.get("text"):
                # Only low-risk status messages are accepted from the companion.
                try:
                    data = json.loads(event["text"])
                    if data.get("type") == "ping":
                        await websocket.send_text(json.dumps({"type": "pong"}))
                except Exception:
                    continue
    except WebSocketDisconnect:
        pass
    finally:
        state = STREAMS.get(device_id)
        if state and state.get("socket") is websocket:
            state["socket"] = None
            if not state.get("viewers"):
                STREAMS.pop(device_id, None)


@router.websocket("/ws/dashboard/screen/{device_id}")
async def dashboard_screen_socket(websocket: WebSocket, device_id: str):
    token = websocket.cookies.get("hub_auth")
    if not IS_AUTHED or not IS_AUTHED(token):
        await websocket.close(code=4401)
        return
    origin = websocket.headers.get("origin")
    if origin:
        from urllib.parse import urlparse
        allowed_hosts = {websocket.headers.get("host"), websocket.headers.get("x-forwarded-host")}
        if urlparse(origin).netloc not in allowed_hosts:
            await websocket.close(code=4403)
            return
    with DB_LOCK:
        device = db().execute("SELECT id FROM devices WHERE id=? AND revoked=0", (device_id,)).fetchone()
    if device is None:
        await websocket.close(code=4404)
        return
    await websocket.accept()
    state = STREAMS.setdefault(device_id, {"socket": None, "viewers": set()})
    state["viewers"].add(websocket)
    try:
        while True:
            text = await websocket.receive_text()
            try:
                command = json.loads(text)
            except json.JSONDecodeError:
                continue
            # Restrict remote input to normalized taps/swipes. No shell or keylogger API.
            if command.get("type") not in {"tap", "swipe"}:
                continue
            coords = command.get("points", [])
            if not isinstance(coords, list) or len(coords) not in ({1} if command["type"] == "tap" else {2}):
                continue
            if any(not isinstance(p, dict) or not all(isinstance(p.get(k), (int, float)) and 0 <= p[k] <= 1 for k in ("x", "y")) for p in coords):
                continue
            device_socket = state.get("socket")
            if device_socket:
                try:
                    await device_socket.send_text(json.dumps({"type": command["type"], "points": coords}))
                except Exception:
                    pass
    except WebSocketDisconnect:
        pass
    finally:
        state = STREAMS.get(device_id)
        if state:
            state["viewers"].discard(websocket)
            if not state.get("socket") and not state["viewers"]:
                STREAMS.pop(device_id, None)


def create_device_router(data_dir: Path, is_authed):
    init_device_hub(data_dir, is_authed)
    return router
