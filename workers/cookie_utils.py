"""Turn browser-exported cookie JSON into what Playwright's add_cookies() accepts.

Cookie-export extensions (EditThisCookie, Cookie-Editor, ...) emit fields such as
sameSite="no_restriction" / "unspecified", expirationDate, hostOnly, session and
storeId. Playwright rejects those values, which used to make the scraper fail
silently. Used both at upload time (so bad files are reported immediately) and
when the scraper loads the file.
"""
import json

MAX_BYTES = 2_000_000
_SAMESITE = {"strict": "Strict", "lax": "Lax", "none": "None", "no_restriction": "None"}


class CookieError(ValueError):
    """The uploaded file cannot be used as a cookie export."""


def normalize_cookies(raw):
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if len(raw) > MAX_BYTES:
        raise CookieError("file is too large (limit 2 MB)")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise CookieError(f"not valid JSON ({exc})")

    # Playwright storage_state format: {"cookies": [...], "origins": [...]}
    if isinstance(data, dict) and isinstance(data.get("cookies"), list):
        data = data["cookies"]
    if not isinstance(data, list) or not data:
        raise CookieError("expected a non-empty JSON list of cookies")

    out = []
    for i, c in enumerate(data, 1):
        if not isinstance(c, dict):
            raise CookieError(f"cookie #{i} is not an object")
        name, value = c.get("name"), c.get("value")
        if not name or value is None:
            raise CookieError(f"cookie #{i} needs a 'name' and a 'value'")

        item = {"name": str(name), "value": str(value)}
        if c.get("domain"):
            item["domain"] = str(c["domain"])
            item["path"] = str(c.get("path") or "/")
        elif c.get("url"):
            item["url"] = str(c["url"])
        else:
            raise CookieError(f"cookie '{name}' needs a 'domain' or a 'url'")

        exp = c.get("expires", c.get("expirationDate"))
        if isinstance(exp, (int, float)) and not isinstance(exp, bool) and exp > 0:
            item["expires"] = exp  # session cookies (-1 / missing) are left out

        for flag in ("httpOnly", "secure"):
            if isinstance(c.get(flag), bool):
                item[flag] = c[flag]

        same_site = c.get("sameSite")
        if isinstance(same_site, str) and same_site.lower() in _SAMESITE:
            item["sameSite"] = _SAMESITE[same_site.lower()]
            if item["sameSite"] == "None":
                item["secure"] = True  # browsers require Secure with SameSite=None
        # "unspecified" / null / unknown values are omitted: browser default applies.
        out.append(item)
    return out
