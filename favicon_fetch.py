"""Find website icons through Google S2 and the target site's public assets."""

from __future__ import annotations

import ipaddress
import json
import re
import time
from collections.abc import Iterator
from email.message import Message
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.parse import quote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from images import TARGET_SIZE, IconResult, decode_icon

GOOGLE_ICON_URL = "https://www.google.com/s2/favicons"
_REQUEST_TIMEOUT = 4
_LOOKUP_TIMEOUT = 18
_MAX_HTML_BYTES = 2 * 1024 * 1024
_MAX_MANIFEST_BYTES = 256 * 1024
_MAX_ICON_BYTES = 4 * 1024 * 1024
_MAX_ICONS_PER_PAGE = 12
_ICON_RELATIONS = {"icon", "apple-touch-icon", "apple-touch-icon-precomposed"}
_SCHEME_PREFIX = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_ICON_DIMENSIONS = re.compile(r"(\d{1,5})x(\d{1,5})", re.IGNORECASE)


def normalize_site(value: str) -> str:
    """Accept a domain or HTTP(S) URL and normalize its host and escaping."""
    url = value.strip()
    if not url or "\\" in url or any(ord(char) < 32 or ord(char) == 127 for char in url):
        raise ValueError("请输入有效的网站域名或网址。")
    if url.startswith("//"):
        url = "https:" + url
    elif not _SCHEME_PREFIX.match(url):
        url = "https://" + url

    try:
        parts = urlsplit(url)
        host = parts.hostname
        if parts.scheme not in {"http", "https"} or not host or "@" in parts.netloc:
            raise ValueError
        port = parts.port
        if port == 0:
            raise ValueError
        if ":" in host:
            host = f"[{ipaddress.IPv6Address(host).compressed}]"
        else:
            host = host.removesuffix(".").encode("idna").decode("ascii").lower()
            if len(host) > 253 or not all(_DNS_LABEL.fullmatch(label) for label in host.split(".")):
                raise ValueError
        if port is not None:
            host = f"{host}:{port}"
    except ValueError:
        raise ValueError("请输入有效的 HTTP 或 HTTPS 网站地址。") from None

    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
    query = quote(parts.query, safe="/?%:@!$&'()*+,;=-._~")
    return urlunsplit((parts.scheme, host, path, query, ""))


class _WebRedirects(HTTPRedirectHandler):
    max_redirections = 4
    max_repeats = 2

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        newurl = normalize_site(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = build_opener(_WebRedirects())


def _request(url: str, deadline: float, max_bytes: int) -> tuple[bytes, str, str]:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    request = Request(url, headers={"User-Agent": "QzzIco/1.0", "Accept": "*/*"})
    with _OPENER.open(request, timeout=min(_REQUEST_TIMEOUT, remaining)) as response:
        size = response.headers.get("Content-Length", "").strip()
        if size.isascii() and size.isdecimal() and int(size) > max_bytes:
            raise ValueError("资源文件过大。")
        data = bytearray()
        while len(data) <= max_bytes:
            if time.monotonic() >= deadline:
                raise TimeoutError
            chunk = response.read1(min(64 * 1024, max_bytes + 1 - len(data)))
            if not chunk:
                return bytes(data), response.geturl(), response.headers.get("Content-Type", "")
            data.extend(chunk)
        raise ValueError("资源文件过大。")


class _PageLinks(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.base: str | None = None
        self.icons: list[tuple[str, str, str]] = []
        self.manifests: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in {"base", "link"}:
            return
        attributes = dict(attrs)
        href = attributes.get("href")
        if not href or not href.strip():
            return
        if tag == "base":
            if self.base is None:
                self.base = href
            return

        rel = set((attributes.get("rel") or "").lower().split())
        if rel & _ICON_RELATIONS and len(self.icons) < 48:
            self.icons.append((href, attributes.get("sizes") or "", attributes.get("type") or ""))
        if "manifest" in rel and len(self.manifests) < 2:
            self.manifests.append(href)


def _resolve(base: str, href: str) -> str | None:
    try:
        return normalize_site(urljoin(base, href.strip()))
    except ValueError:
        return None


def _priority(url: str, sizes: str, media_type: str) -> int:
    if (
        media_type.lower().strip() == "image/svg+xml"
        or urlsplit(url).path.lower().endswith(".svg")
        or "any" in sizes.lower().split()
    ):
        return 65_536
    return max((min(int(width), int(height)) for width, height in _ICON_DIMENSIONS.findall(sizes)), default=0)


def _manifest_icons(url: str, deadline: float) -> list[tuple[str, int]]:
    try:
        body, final_url, _ = _request(url, deadline, _MAX_MANIFEST_BYTES)
        manifest = json.loads(body)
    except (OSError, HTTPException, ValueError, RecursionError):
        return []
    if not isinstance(manifest, dict) or not isinstance(manifest.get("icons"), list):
        return []

    candidates = []
    for icon in manifest["icons"][:48]:
        if not isinstance(icon, dict) or not isinstance(icon.get("src"), str):
            continue
        purpose = icon.get("purpose")
        if isinstance(purpose, str) and set(purpose.split()) == {"monochrome"}:
            continue
        resolved = _resolve(final_url, icon["src"])
        if resolved:
            sizes = icon.get("sizes")
            media_type = icon.get("type")
            candidates.append((resolved, _priority(
                resolved,
                sizes if isinstance(sizes, str) else "",
                media_type if isinstance(media_type, str) else "",
            )))
    return candidates


def _page_candidates(url: str, deadline: float) -> tuple[str, list[tuple[str, int]]]:
    try:
        body, final_url, content_type = _request(url, deadline, _MAX_HTML_BYTES)
    except (OSError, HTTPException, ValueError):
        return url, []

    headers = Message()
    if content_type:
        headers["Content-Type"] = content_type
    charset = headers.get_content_charset() or "utf-8-sig"
    try:
        html = body.decode(charset, errors="replace")
    except (LookupError, ValueError):
        html = body.decode("utf-8-sig", errors="replace")

    links = _PageLinks()
    try:
        links.feed(html)
        links.close()
    except AssertionError:
        # Keep links already read if the page has a malformed HTML declaration.
        pass
    base = (_resolve(final_url, links.base) if links.base else None) or final_url
    candidates = []
    for href, sizes, media_type in links.icons:
        resolved = _resolve(base, href)
        if resolved:
            candidates.append((resolved, _priority(resolved, sizes, media_type)))
    for href in links.manifests:
        manifest = _resolve(base, href)
        if manifest:
            candidates.extend(_manifest_icons(manifest, deadline))
    return final_url, candidates


def _try_icon(url: str, source: str, deadline: float) -> IconResult | None:
    try:
        data, final_url, content_type = _request(url, deadline, _MAX_ICON_BYTES)
        return decode_icon(data, source, final_url, content_type)
    except (OSError, HTTPException, ValueError):
        return None


def _home_url(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, "/", "", ""))


def _site_icons(page_url: str, deadline: float) -> Iterator[IconResult]:
    checked: set[str] = set()
    for _ in range(2):
        final_url, candidates = _page_candidates(page_url, deadline)
        home = _home_url(final_url)
        candidates = sorted(candidates, key=lambda item: item[1], reverse=True)
        urls = [url for url, _ in candidates]
        # Reserve space for the conventional icon even if a page lists many.
        urls = list(dict.fromkeys(urls))[:_MAX_ICONS_PER_PAGE]
        urls.extend((urljoin(home, "favicon.ico"), urljoin(home, "apple-touch-icon.png")))
        for url in urls:
            if time.monotonic() >= deadline:
                return
            if url in checked:
                continue
            checked.add(url)
            icon = _try_icon(url, "网站", deadline)
            if icon is not None:
                yield icon
        if final_url == home or page_url == home or time.monotonic() >= deadline:
            return
        page_url = home


def fetch_icon(value: str) -> IconResult:
    """Find the best available icon without enlarging a smaller raster source."""
    site = normalize_site(value)
    deadline = time.monotonic() + _LOOKUP_TIMEOUT
    google_query = urlencode({"domain": urlsplit(site).hostname, "sz": TARGET_SIZE, "alt": 404})
    google_deadline = min(deadline, time.monotonic() + _REQUEST_TIMEOUT)
    best = _try_icon(f"{GOOGLE_ICON_URL}?{google_query}", "Google", google_deadline)
    if best is not None and best.quality >= TARGET_SIZE:
        return best

    for candidate in _site_icons(site, deadline):
        if best is None or candidate.quality > best.quality:
            best = candidate
    if best is None:
        raise ValueError("没有找到可用的图标。请检查网址和网络连接。")
    return best
