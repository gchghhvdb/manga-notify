"""Registry routing each tracked manga site URL to its dedicated adapter module."""
from urllib.parse import urlparse

from . import (
    asterscans,
    asura,
    comicdays,
    comicwalker,
    comix,
    generic,
    gomuraw,
    hivetoons,
    kingofshojo,
    luacomic,
    mangafire,
    mgeko,
    naver,
    omega,
    rawkuma,
    rss_feeds,
    templetoons,
    thunderscans,
    vortex,
    webtoons,
)

ADAPTERS = (
    asura,
    vortex,
    omega,
    luacomic,
    hivetoons,
    templetoons,
    thunderscans,
    asterscans,
    kingofshojo,
    rawkuma,
    gomuraw,
    comix,
    comicdays,
    comicwalker,
    mangafire,
    mgeko,
    naver,
    webtoons,
    rss_feeds,
)


def get_adapter(url):
    raw = str(url or "")
    host = (urlparse(raw).netloc or "").lower()
    if rss_feeds.matches_url(raw):
        return rss_feeds
    for mod in ADAPTERS:
        if mod is rss_feeds:
            continue
        if any(tok in host for tok in mod.DOMAINS):
            return mod
    return generic


def fetch_latest_for_url(series, requests_mod=None, timeout=30):
    url = series.get("url") if isinstance(series, dict) else ""
    adapter = get_adapter(url)
    if adapter in (generic, rss_feeds, naver):
        return None
    fn = getattr(adapter, "fetch_latest", None)
    if callable(fn):
        return fn(series, requests_mod=requests_mod, timeout=timeout)
    return None


def parse_chapters_for_url(html, base_url, free_only=True, series_title="", allow_status=False):
    adapter = get_adapter(base_url)
    fn = getattr(adapter, "parse_chapters", None)
    if callable(fn):
        return fn(
            html,
            base_url,
            free_only=free_only,
            series_title=series_title,
            allow_status=allow_status,
        )
    return generic.parse_chapters(
        html,
        base_url,
        free_only=free_only,
        series_title=series_title,
        allow_status=allow_status,
    )


def extract_images_for_url(html, base_url):
    adapter = get_adapter(base_url)
    fn = getattr(adapter, "extract_images", None)
    if callable(fn):
        return fn(html, base_url)
    return generic.extract_images(html, base_url)


def build_chapter_url_for_url(base_url, ch_num):
    """Return (handled, url). When a matched site explicitly returns None (e.g. rawkuma), callers stop."""
    adapter = get_adapter(base_url)
    fn = getattr(adapter, "build_chapter_url", None)
    if adapter is not generic and callable(fn):
        return True, fn(base_url, ch_num)
    return False, generic.build_chapter_url(base_url, ch_num)


__all__ = [
    "ADAPTERS",
    "generic",
    "rss_feeds",
    "naver",
    "get_adapter",
    "fetch_latest_for_url",
    "parse_chapters_for_url",
    "extract_images_for_url",
    "build_chapter_url_for_url",
]
