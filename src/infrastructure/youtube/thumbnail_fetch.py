"""Bounded, read-only downloads from YouTube's official thumbnail hosts."""

from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request

_MAX_THUMBNAIL_BYTES = 5 * 1024 * 1024
_THUMBNAIL_FETCH_TIMEOUT_SECONDS = 5


def is_official_thumbnail_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(url)
        host = (parsed.hostname or "").lower()
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and port in {None, 443}
        and parsed.username is None
        and parsed.password is None
        and bool(re.fullmatch(r"i[a-z0-9-]*\.ytimg\.com", host))
    )


class _OfficialThumbnailRedirect(urllib.request.HTTPRedirectHandler):
    """Do not allow an official image URL to redirect to another origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_official_thumbnail_url(newurl):
            raise urllib.error.URLError("thumbnail redirect left official ytimg hosts")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_official_thumbnail(
    url: str, *, timeout: float = _THUMBNAIL_FETCH_TIMEOUT_SECONDS
) -> bytes:
    if not is_official_thumbnail_url(url):
        raise ValueError("thumbnail URL is not an official HTTPS ytimg host")
    request = urllib.request.Request(
        url,
        headers={
            "Cache-Control": "no-cache",
            "User-Agent": "youtube-automation-thumbnail-verifier/1",
        },
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _OfficialThumbnailRedirect()
    )
    with opener.open(request, timeout=timeout) as response:
        if not is_official_thumbnail_url(response.geturl()):
            raise ValueError("thumbnail response URL is not an official HTTPS ytimg host")
        content_length = response.headers.get("Content-Length")
        if content_length and int(content_length) > _MAX_THUMBNAIL_BYTES:
            raise ValueError("remote thumbnail exceeds the size limit")
        payload = response.read(_MAX_THUMBNAIL_BYTES + 1)
    if not isinstance(payload, bytes):
        raise ValueError("remote thumbnail did not contain bytes")
    if len(payload) > _MAX_THUMBNAIL_BYTES:
        raise ValueError("remote thumbnail exceeds the size limit")
    return payload
