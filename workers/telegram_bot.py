import logging
import os
import sys
import asyncio
import requests
from pathlib import Path
from telethon import TelegramClient, events
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s telegram %(levelname)s %(message)s")
log = logging.getLogger("telegram")

API_ID = os.getenv("TELEGRAM_API_ID")
API_HASH = os.getenv("TELEGRAM_API_HASH")
PHONE = os.getenv("TELEGRAM_PHONE")
API_SECRET = os.getenv("API_SECRET")
DATA_DIR = Path(os.getenv("HUB_DATA_DIR", "./data")).expanduser().resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
BASE_URL = os.getenv("HUB_INTERNAL_URL", f"http://127.0.0.1:{os.getenv('PORT', '7860')}")

if not API_ID or not API_HASH or not PHONE:
    log.info("Telegram worker is disabled until API ID, API hash and phone are configured.")
    sys.exit(0)
if not API_SECRET:
    log.error("API_SECRET is not set; start this worker through main.py")
    sys.exit(1)
HEADERS = {"x-api-key": API_SECRET}

client = TelegramClient(str(DATA_DIR / "telegram_session"), int(API_ID), API_HASH)

async def web_code_callback():
    open(DATA_DIR / "tg_waiting_code.flag", "w").close()
    while not (DATA_DIR / "tg_code.txt").exists():
        await asyncio.sleep(2)
    with open(DATA_DIR / "tg_code.txt", "r") as f:
        code = f.read().strip()
    (DATA_DIR / "tg_code.txt").unlink(missing_ok=True)
    if (DATA_DIR / "tg_waiting_code.flag").exists():
        (DATA_DIR / "tg_waiting_code.flag").unlink()
    return code

@client.on(events.NewMessage(incoming=True))
async def handle_new_message(event):
    sender = await event.get_sender()
    sender_name = getattr(sender, "first_name", None) or getattr(sender, "title", "Unknown")
    text = event.raw_text or "[Media]"
    try:
        # requests is blocking: run it in a thread so the event loop keeps serving Telegram
        res = await asyncio.to_thread(
            requests.post, f"{BASE_URL}/api/ingest",
            json={"platform": "Telegram", "chat_id": str(event.chat_id), "sender": sender_name, "body": text},
            headers=HEADERS, timeout=5)
        res.raise_for_status()
    except Exception as exc:
        log.warning("could not store incoming message: %s", exc)

async def outbox_loop():
    while True:
        try:
            res = await asyncio.to_thread(
                requests.get, f"{BASE_URL}/api/outbox", params={"platform": "Telegram"},
                headers=HEADERS, timeout=5)
            res.raise_for_status()
            items = res.json()
        except Exception as exc:
            log.warning("outbox poll failed: %s", exc)
            await asyncio.sleep(2)
            continue

        for item in items:
            try:
                await client.send_message(int(item["chat_id"]), item["text"])
                delivered = True
            except Exception as exc:
                log.warning("send to %s failed: %s", item["chat_id"], exc)
                delivered = False
            try:
                await asyncio.to_thread(
                    requests.post, f"{BASE_URL}/api/outbox/{item['id']}/ack",
                    params={"ok": str(delivered).lower()}, headers=HEADERS, timeout=5)
            except Exception as exc:
                log.warning("could not acknowledge reply %s: %s", item["id"], exc)
        await asyncio.sleep(2)

async def main():
    await client.start(phone=PHONE, code_callback=web_code_callback)
    asyncio.create_task(outbox_loop())
    await client.run_until_disconnected()

asyncio.run(main())
