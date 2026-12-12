import json
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from workers.cookie_utils import CookieError, normalize_cookies


EXPORT = json.dumps([
    {"domain": ".facebook.com", "expirationDate": 1893456000.5, "hostOnly": False, "httpOnly": True,
     "name": "c_user", "path": "/", "sameSite": "no_restriction", "secure": False, "session": False,
     "storeId": "0", "value": "1000"},
    {"domain": ".facebook.com", "hostOnly": False, "httpOnly": False, "name": "wd", "path": "/",
     "sameSite": "unspecified", "secure": True, "session": True, "storeId": "0", "value": "1x1"},
    {"url": "https://tiktok.com", "name": "sid", "value": "abc", "sameSite": "Lax"},
])


def test_browser_export_is_converted_to_playwright_format():
    a, b, c = normalize_cookies(EXPORT)
    assert a == {"name": "c_user", "value": "1000", "domain": ".facebook.com", "path": "/",
                 "expires": 1893456000.5, "httpOnly": True, "secure": True, "sameSite": "None"}
    assert not {"sameSite", "expires", "storeId", "hostOnly", "session"} & set(b)
    assert c == {"name": "sid", "value": "abc", "url": "https://tiktok.com", "sameSite": "Lax"}


def test_storage_state_wrapper_is_accepted():
    raw = json.dumps({"cookies": [{"name": "a", "value": "b", "domain": "x.com"}], "origins": []})
    assert len(normalize_cookies(raw)) == 1


@pytest.mark.parametrize("bad", [b"not json", b"[]", b'{"a":1}', b"[1]", b'[{"name":"a"}]',
                                 b'[{"name":"a","value":"b"}]', b"x" * 2_000_001])
def test_unusable_files_are_rejected_with_a_message(bad):
    with pytest.raises(CookieError):
        normalize_cookies(bad)
