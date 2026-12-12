import logging
import os
import sys
import time
import threading
from pathlib import Path
import qrcode
import requests
from neonize.client import NewClient
from neonize.events import MessageEv, QREv
from neonize.utils.jid import build_jid
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s whatsapp %(levelname)s %(message)s")
log = logging.getLogger("whatsapp")

API_SECRET = os.getenv("API_SECRET")
if not API_SECRET:
    log.error("API_SECRET is not set; start this worker through main.py")
    sys.exit(1)
DATA_DIR = Path(os.getenv("HUB_DATA_DIR", "./data")).expanduser().resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
BASE_URL = os.getenv("HUB_INTERNAL_URL", f"http://127.0.0.1:{os.getenv('PORT', '7860')}")
HEADERS = {"x-api-key": API_SECRET}

client = NewClient(str(DATA_DIR / "whatsapp_session.db"))

@client.event(QREv)
def on_qr(client: NewClient, qr: QREv):
    img = qrcode.make(qr.Codes[0])
    img.save(DATA_DIR / "whatsapp_qr.png")

@client.event(MessageEv)
def on_message(client: NewClient, event: MessageEv):
    if event.Info.MessageSource.IsFromMe:
        return
    sender_num = event.Info.MessageSource.Sender.User
    sender_name = event.Info.Pushname or sender_num
    msg = event.Message
    # protobuf sub-messages are never None, so test the text itself
    text = msg.conversation or msg.extendedTextMessage.text or "[Media]"

    try:
        requests.post(
            f"{BASE_URL}/api/ingest",
            json={"platform": "WhatsApp", "chat_id": sender_num, "sender": sender_name, "body": text},
            headers=HEADERS,
            timeout=5
        ).raise_for_status()
    except Exception as exc:
        log.warning("could not store incoming message: %s", exc)

def poll_outbox():
    while True:
        try:
            res = requests.get(f"{BASE_URL}/api/outbox", params={"platform": "WhatsApp"},
                               headers=HEADERS, timeout=5)
            res.raise_for_status()
            items = res.json()
        except Exception as exc:
            log.warning("outbox poll failed: %s", exc)
            time.sleep(2)
            continue

        for item in items:
            try:
                client.send_message(build_jid(item["chat_id"]), item["text"])
                delivered = True
            except Exception as exc:  # e.g. not connected yet: the hub will offer it again
                log.warning("send to %s failed: %s", item["chat_id"], exc)
                delivered = False
            try:
                requests.post(f"{BASE_URL}/api/outbox/{item['id']}/ack",
                              params={"ok": str(delivered).lower()}, headers=HEADERS, timeout=5)
            except Exception as exc:
                log.warning("could not acknowledge reply %s: %s", item["id"], exc)
        time.sleep(2)

threading.Thread(target=poll_outbox, daemon=True).start()
client.connect()
