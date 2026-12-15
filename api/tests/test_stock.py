"""Pixabay / Pexels page links resolved through their APIs (network calls are mocked)."""

import shutil
import subprocess

import httpx
import pytest

from app.services import stock
from app.services.stock import StockVideo, VideoFile, parse, pick_file, resolve
from app.services.urls import UrlError
from conftest import wait_for_job


@pytest.mark.parametrize("url, expected", [
    ("https://pixabay.com/videos/construction-worker-construction-site-135891/", ("pixabay", "135891")),
    ("https://pixabay.com/videos/id-135891/", ("pixabay", "135891")),
    ("https://pixabay.com/de/videos/bauarbeiter-baustelle-135891/", ("pixabay", "135891")),
    ("https://www.pexels.com/video/workers-on-a-construction-site-8853470/", ("pexels", "8853470")),
    ("https://www.pexels.com/de-de/video/bauarbeiter-8853470/", ("pexels", "8853470")),
    ("https://www.pexels.com/video/8853470/?utm=x", ("pexels", "8853470")),
])
def test_parse_video_pages(url, expected):
    v = parse(url)
    assert v is not None and (v.site, v.video_id) == expected


@pytest.mark.parametrize("url", [
    "https://pixabay.com/photos/worker-135891/",      # a photo, not a video
    "https://pixabay.com/videos/search/construction/",
    "https://www.pexels.com/search/videos/construction/",
    "https://example.com/videos/clip-135891/",
    "https://www.youtube.com/watch?v=0p0-lw-NSZ4",
])
def test_parse_ignores_other_links(url):
    assert parse(url) is None


def test_pick_file_prefers_largest_that_fits():
    files = [VideoFile("4k", 3840, 2160), VideoFile("hd", 1920, 1080), VideoFile("720", 1280, 720),
             VideoFile("360", 640, 360)]
    assert pick_file(files, 1280).url == "720"
    assert pick_file([VideoFile("4k", 3840, 2160), VideoFile("hd", 1920, 1080)], 1280).url == "hd"
    assert pick_file([VideoFile("portrait", 720, 1280), VideoFile("big", 1080, 1920)], 1280).url == "portrait"
    with pytest.raises(UrlError):
        pick_file([], 1280)


def _mock_api(monkeypatch, handler):
    real = httpx.Client
    monkeypatch.setattr(stock.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def test_resolve_pixabay(monkeypatch):
    seen = {}

    def handler(request):
        seen.update(request.url.params)
        return httpx.Response(200, json={"hits": [{"videos": {
            "large": {"url": "https://cdn.pixabay.com/video/l.mp4", "width": 3840, "height": 2160},
            "medium": {"url": "https://cdn.pixabay.com/video/m.mp4", "width": 1920, "height": 1080},
            "small": {"url": "https://cdn.pixabay.com/video/s.mp4", "width": 1280, "height": 720},
            "tiny": {"url": "https://cdn.pixabay.com/video/t.mp4", "width": 640, "height": 360}}}]})
    _mock_api(monkeypatch, handler)
    f = resolve(StockVideo("pixabay", "135891"), "KEY", 1280)
    assert f.url.endswith("/s.mp4") and seen == {"key": "KEY", "id": "135891"}


def test_resolve_pexels(monkeypatch):
    def handler(request):
        assert request.headers["Authorization"] == "KEY" and request.url.path.endswith("/8853470")
        return httpx.Response(200, json={"video_files": [
            {"link": "https://videos.pexels.com/a.mp4", "file_type": "video/mp4", "width": 1280, "height": 720},
            {"link": "https://videos.pexels.com/b.mp4", "file_type": "video/mp4", "width": 2560, "height": 1440},
            {"link": "https://videos.pexels.com/c.m3u8", "file_type": "video/hls", "width": 1280, "height": 720}]})
    _mock_api(monkeypatch, handler)
    assert resolve(StockVideo("pexels", "8853470"), "KEY", 1280).url == "https://videos.pexels.com/a.mp4"


@pytest.mark.parametrize("site, status, body, message", [
    ("pixabay", 400, "[ERROR 400] Invalid or missing API key", "API key was rejected"),
    ("pixabay", 400, '[ERROR 400] "id" is out of valid range.', "wasn't found"),
    ("pixabay", 200, '{"total": 0, "hits": []}', "wasn't found"),
    ("pexels", 401, "Unauthorized", "API key was rejected"),
    ("pexels", 404, "Not Found", "wasn't found"),
    ("pexels", 429, "Too Many Requests", "limit was reached"),
    ("pexels", 500, "oops", "HTTP 500"),
])
def test_resolve_errors(monkeypatch, site, status, body, message):
    _mock_api(monkeypatch, lambda request: httpx.Response(status, text=body))
    with pytest.raises(UrlError, match=message):
        resolve(StockVideo(site, "1"), "KEY", 1280)


def test_resolve_without_key():
    with pytest.raises(UrlError, match="aren't enabled"):
        resolve(StockVideo("pixabay", "1"), "", 1280)


def _app_settings():
    """The settings objects the running app uses (another test module reloads app.settings)."""
    from app.routers import jobs as router
    from app.services import jobs as service
    return {id(router.settings): router.settings, id(service.settings): service.settings}.values()


def test_job_rejected_without_key(client, monkeypatch):
    for s in _app_settings():
        monkeypatch.setattr(s, "pixabay_api_key", "")
    r = client.post("/api/jobs", data={"url": "https://pixabay.com/videos/construction-worker-135891/"})
    assert r.status_code == 422 and "Pixabay links aren't enabled" in r.json()["detail"]


def test_job_from_stock_link(client, monkeypatch, tmp_path):
    """Page link -> API lookup -> direct download of the chosen file -> analysed."""
    from app.services import urls

    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=10:duration=1",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(clip)], check=True)
    fetched = {}

    def fake_download(url, dest, *a, **k):
        fetched["url"] = url
        shutil.copy(clip, dest)
        return dest

    for s in _app_settings():
        monkeypatch.setattr(s, "pexels_api_key", "KEY")
    monkeypatch.setattr(stock, "resolve", lambda v, key, max_side: VideoFile(f"https://videos.pexels.com/{v.video_id}.mp4", 640, 360))
    monkeypatch.setattr(urls, "download_direct", fake_download)
    r = client.post("/api/jobs", data={"url": "https://www.pexels.com/video/site-workers-8853470/"})
    assert r.status_code == 202, r.text
    job = wait_for_job(client, r.json()["id"])
    assert job["status"] == "done", job["error"]
    assert fetched["url"] == "https://videos.pexels.com/8853470.mp4"
    assert job["summary"]["frames_processed"] == 10
