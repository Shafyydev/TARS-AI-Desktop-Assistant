"""Small URL/ordering helpers shared by native and DOM YouTube controls."""
import re
from urllib.parse import urlsplit, parse_qs


def video_id(url):
    if not isinstance(url, str) or not url.strip():
        return None
    value = url if "://" in url else "https://" + url
    parts = urlsplit(value)
    if parts.hostname not in {"youtube.com", "www.youtube.com", "m.youtube.com"} or parts.path != "/watch":
        return None
    identifier = parse_qs(parts.query).get("v", [""])[0]
    return identifier if re.fullmatch(r"[A-Za-z0-9_-]+", identifier) else None


def choose_video(candidates, current_url=None):
    """First visible regular video in visual order; never channels/Shorts/ads."""
    selected = {}
    for entry in candidates:
        key = video_id(entry.get("url"))
        if (not key or entry.get("sponsored") or entry.get("visible") is not True
                or key == video_id(current_url)):
            continue
        existing = selected.get(key)
        if existing is None or (entry["y"], entry["x"]) < (existing["y"], existing["x"]):
            selected[key] = entry
    return min(selected.values(), key=lambda e: (e["y"], e["x"])) if selected else None
