"""Site adapter for official RSS feeds (Shonen Jump+, Comic Days, Webtoons, and generic RSS).

Preserves exact verbatim RSS entry titles so tracked state entries never trigger duplicate alerts.
"""
import re
from urllib.parse import urlparse

from .common import looks_paid, norm

NAME = "rss_feeds"
DOMAINS = ("shonenjumpplus.", "comic-days.", "webtoons.")
_GIGAVIEWER_HOSTS = ("shonenjumpplus.",)
_GIGAVIEWER_PAID_RE = re.compile(
    r"先読み|有料|コイン|ポイント(?:で読む|消費|必要)|購入(?:して読む|が必要)|レンタル|鍵で読む"
)
_WEBTOONS_PAID_RE = re.compile(
    r"fast[\s_-]*pass|daily[\s_-]*pass|\bcoins?\b|early[\s_-]*access|\blocked\b|unlock\s+(?:with|for)",
    re.I,
)


def matches_url(url):
    parsed = urlparse(str(url or ""))
    host = (parsed.netloc or "").lower()
    tail = f"{parsed.path or ''}?{parsed.query or ''}".lower()
    return any(d in host for d in DOMAINS) and ("rss" in tail or "feed" in tail)


def _is_entry_paid(url, combined, series_title=""):
    host = (urlparse(str(url or "")).netloc or "").lower()
    if "comic-days." in host:
        return False
    if any(h in host for h in _GIGAVIEWER_HOSTS) and _GIGAVIEWER_PAID_RE.search(combined):
        return True
    if "webtoons." in host and _WEBTOONS_PAID_RE.search(combined):
        return True
    return looks_paid(combined, series_title=series_title, series_url=url)


def fetch_latest(url, requests_mod, feedparser_mod, headers, free_only=True, series_title="", timeout=25):
    r = requests_mod.get(url, headers=headers, timeout=timeout)
    if r.status_code != 200 or not r.content:
        return None
    feed = feedparser_mod.parse(r.content)
    entries = getattr(feed, "entries", None)
    if not entries:
        return None
    for entry in entries[:20]:
        chapter = norm(entry.get("title") or "").strip()
        link = norm(entry.get("link") or "").strip()
        if not chapter or not link:
            continue
        if free_only:
            tags_txt = " ".join(
                str(t.get("term") or t.get("label") or "")
                for t in (entry.get("tags") or [])
                if isinstance(t, dict)
            )
            summary_txt = norm(entry.get("summary") or entry.get("description") or "")
            combined = f"{chapter} {tags_txt} {summary_txt[:300]}"
            if _is_entry_paid(url, combined, series_title=series_title):
                continue
        return {"chapter": chapter, "url": link}
    return None
