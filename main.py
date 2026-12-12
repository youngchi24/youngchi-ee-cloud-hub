import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import subprocess
import threading
import sys
from pathlib import Path
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from urllib.parse import quote, urlparse

from fastapi import FastAPI, HTTPException, Header, Form, UploadFile, File, Request, Cookie
from fastapi.responses import RedirectResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from dotenv import load_dotenv, set_key, dotenv_values

from workers.cookie_utils import CookieError, normalize_cookies
from device_hub import create_device_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s hub %(levelname)s %(message)s")
log = logging.getLogger("cloud-hub")

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("HUB_DATA_DIR", str(Path.cwd() / "data"))).expanduser().resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
ENV_FILE = DATA_DIR / ".env"

# Keep compatibility with a developer's existing local .env, but write new
# settings to the data directory so a mounted production disk can preserve them.
load_dotenv(APP_DIR / ".env", override=False)
load_dotenv(ENV_FILE, override=False)


def data_path(name):
    path = DATA_DIR / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _require_secret(name):
    """Require stable secrets in hosted environments; generate only for local use."""
    value = os.getenv(name)
    if value:
        return value
    if os.getenv("RENDER") or os.getenv("ENVIRONMENT") == "production":
        raise RuntimeError(f"Missing required environment variable: {name}")
    value = secrets.token_urlsafe(32)
    os.environ[name] = value
    try:
        set_key(str(ENV_FILE), name, value)
    except OSError as exc:
        log.warning("Could not persist locally generated %s: %s", name, exc)
    log.warning("%s was not configured; generated a local development secret.", name)
    return value


HUB_PASSWORD = _require_secret("HUB_PASSWORD")
API_SECRET = _require_secret("API_SECRET")

# ---------------------------------------------------------------- authentication
COOKIE_NAME = "hub_auth"
COOKIE_MAX_AGE = 30 * 24 * 3600
SESSION_TOKEN = hmac.new(
    hashlib.sha256(f"{HUB_PASSWORD}:{API_SECRET}".encode()).digest(),
    b"cloud-hub-session", hashlib.sha256,
).hexdigest()  # changes whenever either secret changes -> old sessions die


def is_authed(token):
    return bool(token) and hmac.compare_digest(token, SESSION_TOKEN)


def require_auth(token):
    if not is_authed(token):
        raise HTTPException(status_code=401, detail="Unauthorized")


def check_api_key(key):
    if not key or not hmac.compare_digest(key, API_SECRET):
        raise HTTPException(status_code=401, detail="Invalid API Key")


def _is_https(request: Request):
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    return proto.split(",")[0].strip() == "https"


def check_origin(request: Request):
    """CSRF guard for cookie-authenticated POSTs: a browser always sends Origin
    on cross-site POSTs, and it must name this host (or the proxy's forwarded host)."""
    origin = request.headers.get("origin")
    if not origin:
        return
    allowed = {request.headers.get("host"), request.headers.get("x-forwarded-host")}
    if urlparse(origin).netloc not in allowed:
        raise HTTPException(status_code=403, detail="Cross-site request blocked")


def _session_cookie_args(request: Request):
    https = _is_https(request)
    # Hugging Face shows Spaces inside an iframe on huggingface.co, which is a
    # third-party context: that needs SameSite=None (which requires Secure).
    return dict(key=COOKIE_NAME, value=SESSION_TOKEN, max_age=COOKIE_MAX_AGE,
                httponly=True, secure=https, samesite="none" if https else "lax", path="/")


# ------------------------------------------------------------------ worker procs
_workers = {}
_workers_lock = threading.Lock()
_TELEGRAM_KEYS = ("TELEGRAM_API_ID", "TELEGRAM_API_HASH", "TELEGRAM_PHONE")
_worker_watchdog_stop = threading.Event()
_worker_watchdog_thread = None


def ensure_worker(name, restart=False):
    """Start one worker process, avoiding duplicate clients on session files."""
    with _workers_lock:
        proc = _workers.get(name)
        if proc is not None and proc.poll() is None:
            if not restart:
                return proc
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        env = dict(os.environ)
        env["HUB_DATA_DIR"] = str(DATA_DIR)
        env["API_SECRET"] = API_SECRET
        env["HUB_INTERNAL_URL"] = f"http://127.0.0.1:{os.getenv('PORT', '7860')}"
        proc = subprocess.Popen(
            [sys.executable, str(APP_DIR / "workers" / f"{name}.py")],
            cwd=str(APP_DIR), env=env,
        )
        _workers[name] = proc
        log.info("Started %s worker (pid=%s)", name, proc.pid)
        return proc


def _worker_watchdog():
    """Restart crashed workers while the web service remains alive."""
    while not _worker_watchdog_stop.wait(10):
        for name in ("whatsapp_bot", "social_web"):
            proc = _workers.get(name)
            if proc is None or proc.poll() is not None:
                log.warning("%s worker is not running; restarting it", name)
                try:
                    ensure_worker(name, restart=True)
                except Exception:
                    log.exception("Could not restart %s worker", name)
        if all(os.getenv(key) for key in _TELEGRAM_KEYS):
            proc = _workers.get("telegram_bot")
            if proc is None or proc.poll() is not None:
                log.warning("Telegram worker is not running; restarting it")
                try:
                    ensure_worker("telegram_bot", restart=True)
                except Exception:
                    log.exception("Could not restart Telegram worker")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _worker_watchdog_thread
    ensure_worker("whatsapp_bot")
    ensure_worker("social_web")
    if all(os.getenv(key) for key in _TELEGRAM_KEYS):
        ensure_worker("telegram_bot")
    _worker_watchdog_stop.clear()
    _worker_watchdog_thread = threading.Thread(target=_worker_watchdog, daemon=True)
    _worker_watchdog_thread.start()
    try:
        yield
    finally:
        _worker_watchdog_stop.set()
        if _worker_watchdog_thread:
            _worker_watchdog_thread.join(timeout=3)
        with _workers_lock:
            processes = list(_workers.values())
            for proc in processes:
                if proc.poll() is None:
                    proc.terminate()
            for proc in processes:
                if proc.poll() is None:
                    try:
                        proc.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        proc.kill()
            _workers.clear()


os.makedirs("workers", exist_ok=True)
app = FastAPI(lifespan=lifespan)

@app.get("/healthz")
def healthz():
    return {"status": "ok"}
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")
app.include_router(create_device_router(DATA_DIR, is_authed))

# ---------------------------------------------------------------------- database
# outbox.sent: 0 = pending, 1 = delivered, 2 = gave up after MAX_SEND_ATTEMPTS
MAX_SEND_ATTEMPTS = 5
db_lock = threading.Lock()  # one shared connection is used from the request threadpool
conn = sqlite3.connect(str(data_path("hub_data.db")), check_same_thread=False, timeout=30)
conn.execute("PRAGMA journal_mode=WAL")
conn.execute("PRAGMA busy_timeout=30000")
conn.execute("""
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        platform TEXT, chat_id TEXT, sender TEXT, body TEXT, created_at TEXT
    )
""")
conn.execute("""
    CREATE TABLE IF NOT EXISTS outbox (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        platform TEXT, chat_id TEXT, reply_text TEXT, sent INTEGER DEFAULT 0,
        attempts INTEGER DEFAULT 0
    )
""")
try:  # databases created by older versions lack the column
    conn.execute("ALTER TABLE outbox ADD COLUMN attempts INTEGER DEFAULT 0")
except sqlite3.OperationalError:
    pass
conn.commit()


class IncomingMsg(BaseModel):
    platform: str
    chat_id: str
    sender: str
    body: str


# --------------------------------------------------------------- worker-facing API
@app.post("/api/ingest")
def ingest_message(msg: IncomingMsg, x_api_key: str = Header(None)):
    check_api_key(x_api_key)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with db_lock:
        conn.execute(
            "INSERT INTO messages (platform, chat_id, sender, body, created_at) VALUES (?, ?, ?, ?, ?)",
            (msg.platform, msg.chat_id, msg.sender, msg.body, now)
        )
        conn.commit()
    return {"status": "ok"}


@app.get("/api/outbox")
def get_pending_replies(platform: str, x_api_key: str = Header(None)):
    """Pending replies. Nothing is marked as sent here: the worker must call
    /api/outbox/{id}/ack after it actually delivered (or failed to deliver)."""
    check_api_key(x_api_key)
    with db_lock:
        rows = conn.execute(
            "SELECT id, chat_id, reply_text FROM outbox WHERE platform = ? AND sent = 0 ORDER BY id",
            (platform,)).fetchall()
    return [{"id": r[0], "chat_id": r[1], "text": r[2]} for r in rows]


@app.post("/api/outbox/{outbox_id}/ack")
def ack_reply(outbox_id: int, ok: bool = True, x_api_key: str = Header(None)):
    check_api_key(x_api_key)
    with db_lock:
        if ok:
            conn.execute("UPDATE outbox SET sent = 1 WHERE id = ? AND sent = 0", (outbox_id,))
        else:  # retry on the next poll, give up (sent = 2) after MAX_SEND_ATTEMPTS
            conn.execute(
                "UPDATE outbox SET attempts = attempts + 1, "
                "sent = CASE WHEN attempts + 1 >= ? THEN 2 ELSE 0 END "
                "WHERE id = ? AND sent = 0", (MAX_SEND_ATTEMPTS, outbox_id))
        conn.commit()
    return {"status": "ok"}


# --------------------------------------------------------------- browser-facing API
@app.post("/login")
def login(request: Request, pw: str = Form("")):
    check_origin(request)
    if not hmac.compare_digest(pw.encode(), HUB_PASSWORD.encode()):
        return templates.TemplateResponse(request, "login.html", {"error": True}, status_code=401)
    response = RedirectResponse(url="/", status_code=303)
    response.set_cookie(**_session_cookie_args(request))
    return response


@app.post("/logout")
def logout(request: Request):
    check_origin(request)
    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


@app.post("/send-reply")
def queue_reply(request: Request, platform: str = Form(...), chat_id: str = Form(...),
                reply_text: str = Form(...), hub_auth: str = Cookie(None)):
    check_origin(request)
    require_auth(hub_auth)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    with db_lock:
        conn.execute("INSERT INTO outbox (platform, chat_id, reply_text, sent) VALUES (?, ?, ?, 0)",
                     (platform, chat_id, reply_text))
        conn.execute("INSERT INTO messages (platform, chat_id, sender, body, created_at) VALUES (?, ?, ?, ?, ?)",
                     (platform, chat_id, "You (Sent)", reply_text, now))
        conn.commit()
    return RedirectResponse(url="/", status_code=303)


@app.get("/qr.png")
def serve_qr(hub_auth: str = Cookie(None)):
    require_auth(hub_auth)  # the QR code links a WhatsApp account: never public
    if data_path("whatsapp_qr.png").exists():
        return FileResponse(str(data_path("whatsapp_qr.png")))
    raise HTTPException(status_code=404, detail="QR not ready")


@app.post("/save-telegram")
def save_telegram(request: Request, tg_id: str = Form(""), tg_hash: str = Form(""),
                  tg_phone: str = Form(""), tg_code: str = Form(""), hub_auth: str = Cookie(None)):
    check_origin(request)
    require_auth(hub_auth)
    current = dotenv_values(ENV_FILE)
    changed = False
    for key, value in (("TELEGRAM_API_ID", tg_id), ("TELEGRAM_API_HASH", tg_hash),
                       ("TELEGRAM_PHONE", tg_phone)):
        value = value.strip()
        if value and value != current.get(key):
            set_key(str(ENV_FILE), key, value)
            os.environ[key] = value
            changed = True
    if tg_code:
        with open(data_path("tg_code.txt"), "w") as f:
            f.write(tg_code.strip())
    else:
        if changed and data_path("tg_waiting_code.flag").exists():
            data_path("tg_waiting_code.flag").unlink()  # belongs to the worker we are replacing
        ensure_worker("telegram_bot", restart=changed)
    return RedirectResponse(url="/setup?saved=1", status_code=303)


@app.post("/upload-cookies")
async def upload_cookies(request: Request, fb_file: UploadFile = File(None),
                         tiktok_file: UploadFile = File(None), hub_auth: str = Cookie(None)):
    check_origin(request)
    require_auth(hub_auth)
    errors = []
    for label, upload, path in (("Facebook", fb_file, data_path("fb_cookies.json")),
                                ("TikTok", tiktok_file, data_path("tiktok_cookies.json"))):
        if not (upload and upload.filename):
            continue
        try:
            cookies = normalize_cookies(await upload.read())
        except CookieError as exc:
            errors.append(f"{label}: {exc}")
            continue
        with open(path, "w") as f:
            json.dump(cookies, f)
    if errors:
        return RedirectResponse(url="/setup?error=" + quote("; ".join(errors)), status_code=303)
    return RedirectResponse(url="/setup?saved=1", status_code=303)


@app.get("/setup")
def setup_page(request: Request, saved: str = "", error: str = "", hub_auth: str = Cookie(None)):
    if not is_authed(hub_auth):
        return RedirectResponse(url="/", status_code=303)
    tg_status = "Waiting for SMS code..." if data_path("tg_waiting_code.flag").exists() else "Ready / Connected"
    return templates.TemplateResponse(request, "setup.html", {
        "saved": saved, "error": error,
        "has_qr": data_path("whatsapp_qr.png").exists(), "tg_status": tg_status
    })


@app.get("/control")
def device_control_page(request: Request, hub_auth: str = Cookie(None)):
    if not is_authed(hub_auth):
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(request, "device_hub.html", {})


@app.get("/")
def dashboard(request: Request, hub_auth: str = Cookie(None)):
    if not is_authed(hub_auth):
        return templates.TemplateResponse(request, "login.html")
    with db_lock:
        rows = conn.execute("SELECT platform, chat_id, sender, body, created_at FROM messages ORDER BY id DESC LIMIT 50").fetchall()
    messages = [{"platform": r[0], "chat_id": r[1], "sender": r[2], "body": r[3], "created_at": r[4]} for r in rows]
    return templates.TemplateResponse(request, "index.html", {"messages": messages})
