"""URL identity shared by native and connected-browser navigation."""
import os
from urllib.parse import urlsplit

_dashboard_origins = set()


def site_key(url):
    if not isinstance(url, str) or not url.strip() or any(c.isspace() for c in url):
        return None
    value = url.strip()
    if "://" not in value:
        value = "https://" + value
    try:
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            return None
        host = parts.hostname.lower().removeprefix("www.")
        host = {"youtu.be": "youtube.com", "m.youtube.com": "youtube.com"}.get(host, host)
        port = parts.port
        return host + (f":{port}" if port and port != {"http": 80, "https": 443}[parts.scheme] else "")
    except ValueError:
        return None


def register_dashboard_url(url):
    key = site_key(url)
    if key:
        _dashboard_origins.add(key)


def navigation_message(url):
    site = site_key(url)
    label = {"youtube.com": "YouTube", "github.com": "GitHub", "google.com": "Google",
             "aws.amazon.com": "AWS",
             "duckduckgo.com": "DuckDuckGo", "gmail.com": "Gmail", "mail.google.com": "Gmail"}.get(site, site)
    return f"Opening {label or 'the website'}."


def is_dashboard_url(url):
    key = site_key(url)
    return bool(key and (key in _dashboard_origins
                        or key in {"localhost:8765", "127.0.0.1:8765", "::1:8765"}
                        or key == site_key(os.getenv("TARS_DASHBOARD_URL", ""))))
