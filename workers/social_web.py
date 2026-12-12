import logging
import os
import sys
import time
import requests
from pathlib import Path
from playwright.sync_api import sync_playwright
from dotenv import load_dotenv

try:                                    # started as `python3 workers/social_web.py`
    from cookie_utils import CookieError, normalize_cookies
except ImportError:                     # imported as workers.social_web
    from workers.cookie_utils import CookieError, normalize_cookies

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s scraper %(levelname)s %(message)s")
log = logging.getLogger("scraper")

API_SECRET = os.getenv("API_SECRET")
DATA_DIR = Path(os.getenv("HUB_DATA_DIR", "./data")).expanduser().resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
BASE_URL = os.getenv("HUB_INTERNAL_URL", f"http://127.0.0.1:{os.getenv('PORT', '7860')}")
seen_messages = set()

def send_to_hub(platform, sender, body):
    msg_hash = f"{platform}:{sender}:{body}"
    if msg_hash not in seen_messages:
        seen_messages.add(msg_hash)
        try:
            requests.post(
                f"{BASE_URL}/api/ingest",
                json={"platform": platform, "chat_id": "web", "sender": sender, "body": body},
                headers={"x-api-key": API_SECRET},
                timeout=5
            ).raise_for_status()
        except Exception as exc:
            seen_messages.discard(msg_hash)  # try again next cycle
            log.warning("could not store %s message: %s", platform, exc)

def load_cookies(path, label):
    """Normalised cookies, or None (and a log line saying why) if the file is unusable."""
    try:
        with open(path, "rb") as f:
            return normalize_cookies(f.read())
    except (CookieError, OSError) as exc:
        log.error("%s cookie file %s is unusable: %s", label, path, exc)
        return None

def run_scraper():
    if not API_SECRET:
        log.error("API_SECRET is not set; start this worker through main.py")
        sys.exit(1)
    while True:
        fb_cookies = load_cookies(str(DATA_DIR / "fb_cookies.json"), "Facebook") if (DATA_DIR / "fb_cookies.json").exists() else None
        tt_cookies = load_cookies(str(DATA_DIR / "tiktok_cookies.json"), "TikTok") if (DATA_DIR / "tiktok_cookies.json").exists() else None
        if not fb_cookies and not tt_cookies:
            time.sleep(15)
            continue

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context()

                if fb_cookies:
                    context.add_cookies(fb_cookies)
                if tt_cookies:
                    context.add_cookies(tt_cookies)

                page = context.new_page()

                if fb_cookies:
                    page.goto("https://messenger.com", timeout=30000)
                    page.wait_for_timeout(4000)
                    for row in page.locator("div[role='row']").all()[:5]:
                        text = row.inner_text().replace("\n", " - ")
                        if text:
                            send_to_hub("Facebook", "Messenger", text)

                if tt_cookies:
                    page.goto("https://tiktok.com", timeout=30000)
                    page.wait_for_timeout(4000)
                    for item in page.locator("div[data-e2e='chat-list-item']").all()[:5]:
                        text = item.inner_text().replace("\n", " - ")
                        if text:
                            send_to_hub("TikTok", "TikTok DM", text)

                browser.close()
        except Exception:
            log.exception("scrape cycle failed")

        time.sleep(30)

if __name__ == "__main__":
    run_scraper()
