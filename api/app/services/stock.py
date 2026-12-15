"""Pixabay and Pexels page links, resolved to a direct video file through their official APIs.

Both sites block automated downloads of their web pages, but each offers a free API that returns
direct links to the video files. A page link such as
``https://pixabay.com/videos/construction-worker-construction-site-135891/`` or
``https://www.pexels.com/video/workers-on-a-construction-site-1234567/`` is turned into the video ID,
the API is asked for that video's files, and the file closest to (but not above) the server's
processing size is chosen. The file itself is then fetched with the normal SSRF-safe downloader.

Each site is enabled by setting its API key (``PPE_PIXABAY_API_KEY``, ``PPE_PEXELS_API_KEY``).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from .urls import UPLOAD_INSTEAD, UrlError

log = logging.getLogger("ppe.stock")

PIXABAY_API = "https://pixabay.com/api/videos/"
PEXELS_API = "https://api.pexels.com/videos/videos/{id}"

_LOCALE = r"(?:[a-z]{2}(?:-[a-z]{2})?/)?"   # e.g. /de/ on Pixabay, /de-de/ on Pexels
_PATTERNS = {
    "pixabay": ({"pixabay.com", "www.pixabay.com"}, re.compile(rf"^/{_LOCALE}videos/(?:[^/]*-)?(\d+)/?$")),
    "pexels": ({"pexels.com", "www.pexels.com"}, re.compile(rf"^/{_LOCALE}video/(?:[^/]*-)?(\d+)/?$")),
}
NAMES = {"pixabay": "Pixabay", "pexels": "Pexels"}


@dataclass
class StockVideo:
    site: str      # "pixabay" or "pexels"
    video_id: str


@dataclass
class VideoFile:
    url: str
    width: int
    height: int


def parse(url: str) -> StockVideo | None:
    """Return the site and video ID for a Pixabay/Pexels video page link, else None."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    for site, (hosts, pattern) in _PATTERNS.items():
        if host in hosts:
            m = pattern.match(parts.path.lower())
            return StockVideo(site, m.group(1)) if m else None
    return None


def is_stock_host(url: str) -> bool:
    try:
        host = (urlsplit(url.strip()).hostname or "").lower()
    except ValueError:
        return False
    return any(host in hosts for hosts, _ in _PATTERNS.values())


def pick_file(files: list[VideoFile], max_side: int) -> VideoFile:
    """The largest file whose long side fits ``max_side``; if none fits, the smallest one."""
    if not files:
        raise UrlError(f"That video has no downloadable files. {UPLOAD_INSTEAD}")
    fitting = [f for f in files if max(f.width, f.height) <= max_side]
    if fitting:
        return max(fitting, key=lambda f: f.width * f.height)
    return min(files, key=lambda f: f.width * f.height)


def resolve(video: StockVideo, api_key: str, max_side: int, timeout: float = 20) -> VideoFile:
    """Ask the site's API for the video's files and pick one to download."""
    name = NAMES[video.site]
    if not api_key:
        raise UrlError(f"{name} links aren't enabled on this server (no {name} API key). {UPLOAD_INSTEAD}")
    try:
        with httpx.Client(timeout=timeout) as client:
            if video.site == "pixabay":
                r = client.get(PIXABAY_API, params={"key": api_key, "id": video.video_id})
            else:
                r = client.get(PEXELS_API.format(id=video.video_id), headers={"Authorization": api_key})
    except httpx.HTTPError as e:
        raise UrlError(f"Could not reach the {name} API ({type(e).__name__}). Try again later.") from None

    if r.status_code in (401, 403) or (video.site == "pixabay" and r.status_code == 400 and "key" in r.text.lower()):
        log.warning("%s API rejected the key: HTTP %s", name, r.status_code)
        raise UrlError(f"The server's {name} API key was rejected. {UPLOAD_INSTEAD}")
    if r.status_code == 429:
        raise UrlError(f"The {name} API limit was reached. Try again in a few minutes.")
    if r.status_code == 404 or (video.site == "pixabay" and r.status_code == 400):
        raise UrlError(f"That {name} video wasn't found. Check the link.")
    if r.status_code != 200:
        log.warning("%s API error: HTTP %s %s", name, r.status_code, r.text[:200])
        raise UrlError(f"The {name} API returned an error (HTTP {r.status_code}). Try again later.")

    data = r.json()
    if video.site == "pixabay":
        hits = data.get("hits") or []
        if not hits:
            raise UrlError(f"That {name} video wasn't found. Check the link.")
        files = [VideoFile(v["url"], int(v.get("width") or 0), int(v.get("height") or 0))
                 for v in (hits[0].get("videos") or {}).values() if isinstance(v, dict) and v.get("url")]
    else:
        files = [VideoFile(f["link"], int(f.get("width") or 0), int(f.get("height") or 0))
                 for f in data.get("video_files") or []
                 if f.get("link") and (f.get("file_type") or "video/mp4") == "video/mp4"]
    return pick_file(files, max_side)
