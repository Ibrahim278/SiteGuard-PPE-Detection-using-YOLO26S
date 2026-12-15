import pytest

from app.services.media import MediaError, parse_timestamp
from app.services.urls import UrlError, is_platform_url, is_public_ip, resolve_target


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/video.mp4",
    "http://localhost/video.mp4",
    "http://169.254.169.254/latest/meta-data/",      # cloud metadata
    "http://10.0.0.5/cam.mp4",
    "http://192.168.1.10/cam.mp4",
    "http://[::1]/v.mp4",
    "http://[::ffff:127.0.0.1]/v.mp4",               # IPv4-mapped loopback
    "http://100.64.0.1/v.mp4",                       # CGNAT
    "http://0.0.0.0/v.mp4",
    "file:///etc/passwd",
    "ftp://example.com/v.mp4",
    "http://user:pass@example.com/v.mp4",
    "http://example.com:22/v.mp4",
    "not a url",
])
def test_rejects_unsafe_urls(url):
    with pytest.raises(UrlError):
        resolve_target(url)


def test_public_ip_rules():
    assert is_public_ip("8.8.8.8")
    assert not is_public_ip("172.16.0.1")
    assert not is_public_ip("fd00::1")
    assert not is_public_ip("::ffff:10.0.0.1")


def test_platform_detection():
    assert is_platform_url("https://www.youtube.com/watch?v=abc")
    assert is_platform_url("https://youtu.be/abc")
    assert not is_platform_url("https://youtube.com.evil.example/x.mp4")


@pytest.mark.parametrize("value,expected", [("225", 225), ("3:45", 225), ("1:20:45", 4845), ("2.5", 2.5),
                                            (None, None), ("", None)])
def test_parse_timestamp(value, expected):
    assert parse_timestamp(value) == expected


@pytest.mark.parametrize("value", ["abc", "1:2:3:4", "-5", "5s"])
def test_parse_timestamp_rejects(value):
    with pytest.raises(MediaError):
        parse_timestamp(value)


# --- user-facing messages for links that fail ---------------------------------
from app.services.urls import http_error_message, platform_error_message  # noqa: E402


@pytest.mark.parametrize("status", [401, 403, 429])
def test_blocked_site_suggests_upload(status):
    msg = http_error_message(status)
    assert f"HTTP {status}" in msg and "upload the file" in msg


def test_other_http_errors():
    assert "404" in http_error_message(404) and "Check the address" in http_error_message(404)
    assert "HTTP 500" in http_error_message(500)


class DownloadError(Exception):  # stands in for yt_dlp.utils.DownloadError
    pass


@pytest.mark.parametrize("text, expect", [
    ("ERROR: [youtube] 0p0-lw-NSZ4: Sign in to confirm you're not a bot. Use --cookies-from-browser",
     "YouTube is blocking downloads from this server"),
    ("ERROR: [vimeo] 76979871: The web client only works when logged-in. Use --cookies", "only allows downloads with a signed-in account"),
    ("ERROR: [youtube] abc: Private video. Sign in if you've been granted access", "signed-in account"),
    ("ERROR: [youtube] abc: Sign in to confirm your age. This video may be inappropriate", "signed-in account"),
    ("ERROR: [youtube] abc: Video unavailable. This video has been removed by the uploader", "unavailable"),
    ("ERROR: Unable to download webpage: HTTP Error 429: Too Many Requests", "rate-limiting"),
    ("ERROR: Unsupported URL: https://example.com/page", "Could not read that video link (DownloadError)"),
])
def test_platform_errors_are_explained(text, expect):
    msg = platform_error_message(DownloadError(text), "read")
    assert expect in msg
    assert "--cookies" not in msg  # raw yt-dlp text stays in the server log
