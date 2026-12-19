"""Site adapter for Comic DAYS (comic-days.com — Hatena GigaViewer).

Resolves the exact series_id from any /episode/{id}, /volume/{id}, or /series/{id} URL
and fetches episodes strictly scoped to that series via GigaViewer's official
pagination_readable_products API and /rss/series/{id} + /atom/series/{id} feeds.

Alerts BOTH free and paid chapters, and never scrapes unrelated/recommended series links.
"""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import html as html_lib
import json
import re
import time
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .common import match_chapter_num, norm, to_ascii_digits

NAME = "comicdays"
DOMAINS = ("comic-days.",)
READER_SELECTORS = ()

_HTTP_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
}
_JSON_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
}

_SERIES_ID_PATH_RE = re.compile(r"/(?:(?:rss|atom)/)?series/(\d+)", re.I)
_EPISODE_ID_PATH_RE = re.compile(r"/episode/(\d+)", re.I)
_FEED_LINK_RE = re.compile(r"https?://comic-days\.com/(?:rss|atom)/series/(\d+)", re.I)
_JSON_SERIES_ID_RE = re.compile(r'"series"\s*:\s*\{[^{}]{0,400}"id"\s*:\s*"?(\d+)"?', re.I)
_HASH_NUM_RE = re.compile(r"(?:^|[\s【\[(#＃])(?:No\.?\s*|#\s*|＃\s*)(\d{1,5}(?:\.\d+)?)(?!\d)", re.I)
_LEADING_NUM_RE = re.compile(r"^\s*(\d{1,5}(?:\.\d+)?)(?:\s*[話章回.\-:\s]|$)")
_NOTICE_TITLE_RE = re.compile(r"お知らせ|休載|単行本.*発売|コミックス.*発売|PV公開")


def _normalize_url(url):
    raw = str(url or "").strip()
    if not raw:
        return ""
    p = urlparse(raw)
    scheme = (p.scheme or "https").lower()
    if scheme not in ("http", "https"):
        scheme = "https"
    netloc = (p.netloc or "").lower()
    if not netloc:
        return ""
    path = p.path or ""
    query = f"?{p.query}" if p.query else ""
    return f"{scheme}://{netloc}{path}{query}"


def _site_base(url):
    p = urlparse(_normalize_url(url))
    if not p.netloc:
        return "https://comic-days.com"
    return f"{p.scheme}://{p.netloc}"


def _http_get(url, headers, requests_mod=None, timeout=25):
    target = _normalize_url(url)
    if not target:
        return None
    try:
        from curl_cffi import requests as creq
    except Exception:
        creq = None

    if creq is not None:
        for fp in ("chrome131", "chrome124"):
            try:
                r = creq.get(target, headers=headers, impersonate=fp, timeout=timeout)
                if getattr(r, "status_code", 0) == 200:
                    return r
                if getattr(r, "status_code", 0) in (404, 410):
                    return r
            except Exception:
                continue

    if requests_mod is not None:
        try:
            return requests_mod.get(target, headers=headers, timeout=timeout)
        except Exception:
            return None
    return None


def _parse_ts(val):
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) / 1000.0 if val >= 10**12 else float(val)
    s = str(val).strip()
    if not s:
        return None
    if s.isdigit() and len(s) >= 10:
        try:
            iv = int(s)
            return iv / 1000.0 if iv >= 10**12 else float(iv)
        except Exception:
            return None
    # ISO-8601
    iso = s[:-1] + "+00:00" if s.endswith("Z") else s
    iso = re.sub(r"(\.\d{6})\d+", r"\1", iso)
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        pass
    # RFC-2822 (RSS pubDate)
    try:
        dt = parsedate_to_datetime(s)
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
    except Exception:
        pass
    return None


def _extract_episode_json_from_html(raw_html):
    if not raw_html:
        return None
    soup = BeautifulSoup(str(raw_html), "html.parser")
    sc = soup.find("script", id="episode-json")
    if sc:
        raw_val = sc.get("data-value") or sc.string or sc.get_text() or ""
        if raw_val:
            try:
                data = json.loads(html_lib.unescape(raw_val))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    return None


def _extract_series_id_from_html(raw_html):
    if not raw_html:
        return None
    ep_json = _extract_episode_json_from_html(raw_html)
    if isinstance(ep_json, dict):
        rp = ep_json.get("readableProduct")
        if isinstance(rp, dict):
            series = rp.get("series")
            if isinstance(series, dict) and series.get("id"):
                sid = str(series["id"]).strip()
                if sid.isdigit():
                    return sid

    soup = BeautifulSoup(str(raw_html), "html.parser")
    for link in soup.find_all("link", rel=True):
        href = str(link.get("href") or "").strip()
        m = _SERIES_ID_PATH_RE.search(href)
        if m:
            return m.group(1)

    m2 = _FEED_LINK_RE.search(str(raw_html))
    if m2:
        return m2.group(1)

    m3 = _JSON_SERIES_ID_RE.search(str(raw_html))
    if m3:
        return m3.group(1)

    return None


def _resolve_series_id(url, requests_mod=None, timeout=25):
    clean_url = _normalize_url(url)
    if not clean_url:
        return None, None
    base = _site_base(clean_url)

    m_direct = _SERIES_ID_PATH_RE.search(clean_url)
    if m_direct:
        return m_direct.group(1), base

    # Fast path: GigaViewer /episode/{id}.json
    m_ep = _EPISODE_ID_PATH_RE.search(clean_url)
    if m_ep:
        ep_id = m_ep.group(1)
        json_ep = f"{base}/episode/{ep_id}.json"
        hdrs = dict(_JSON_HEADERS)
        hdrs["Referer"] = clean_url
        r = _http_get(json_ep, hdrs, requests_mod=requests_mod, timeout=timeout)
        if r is not None and getattr(r, "status_code", 0) == 200:
            try:
                payload = r.json()
                rp = payload.get("readableProduct") if isinstance(payload, dict) else None
                series = rp.get("series") if isinstance(rp, dict) else None
                if isinstance(series, dict) and series.get("id"):
                    sid = str(series["id"]).strip()
                    if sid.isdigit():
                        return sid, base
            except Exception:
                pass

    # Fallback: fetch the episode/page HTML and read #episode-json or <link rel="alternate">
    r_html = _http_get(clean_url, _HTTP_HEADERS, requests_mod=requests_mod, timeout=timeout)
    if r_html is not None and getattr(r_html, "status_code", 0) == 200:
        sid = _extract_series_id_from_html(getattr(r_html, "text", ""))
        if sid:
            return sid, base

    return None, base


def _format_chapter_label(raw_title):
    title = norm(raw_title).strip()
    if not title:
        return None, None
    ascii_t = to_ascii_digits(title)

    num_str = match_chapter_num(ascii_t)
    if not num_str:
        m_hash = _HASH_NUM_RE.search(ascii_t)
        if m_hash:
            num_str = m_hash.group(1)
    if not num_str:
        m_lead = _LEADING_NUM_RE.match(ascii_t)
        if m_lead:
            num_str = m_lead.group(1)

    if num_str:
        try:
            fval = float(num_str)
            clean_num = str(int(fval)) if fval.is_integer() else f"{fval:g}"
            return f"Chapter {clean_num}", fval
        except (TypeError, ValueError):
            pass

    return title[:80], None


def _is_unpublished_item(item, now_ts):
    if not isinstance(item, dict):
        return True
    item_type = str(item.get("type") or "").strip().lower()
    if item_type and item_type not in ("episode", "chapter"):
        return True
    if item.get("is_published") is False:
        return True
    status = item.get("status")
    status_label = ""
    if isinstance(status, dict):
        status_label = str(status.get("label") or "").strip().lower()
    elif isinstance(status, str):
        status_label = status.strip().lower()
    if status_label in ("unpublished", "draft", "scheduled", "coming_soon"):
        return True
    open_ts = _parse_ts(item.get("display_open_at") or item.get("open_at") or item.get("published_at"))
    if open_ts is not None and open_ts > now_ts + 300:
        return True
    return False


def _fetch_pagination_episodes(series_id, site_base, referer, requests_mod=None, timeout=25):
    """Queries GigaViewer pagination_readable_products strictly for aggregate_id=series_id."""
    ep_url = (
        f"{site_base}/api/viewer/pagination_readable_products"
        f"?type=episode&aggregate_id={series_id}&sort_order=desc&offset=0&limit=50"
    )
    hdrs = dict(_JSON_HEADERS)
    hdrs["Referer"] = referer or f"{site_base}/"
    r = _http_get(ep_url, hdrs, requests_mod=requests_mod, timeout=timeout)
    if r is None or getattr(r, "status_code", 0) != 200:
        return []
    try:
        payload = r.json()
    except Exception:
        return []

    if isinstance(payload, list):
        raw_items = payload
    elif isinstance(payload, dict):
        raw_items = (
            payload.get("readable_products")
            or payload.get("readableProducts")
            or payload.get("episodes")
            or payload.get("data")
            or []
        )
    else:
        return []

    if not isinstance(raw_items, list) or not raw_items:
        return []

    now_ts = time.time()
    parsed = []
    for pos, item in enumerate(raw_items):
        if _is_unpublished_item(item, now_ts):
            continue
        title = norm(item.get("title") or "").strip()
        viewer_uri = str(item.get("viewer_uri") or item.get("viewerUri") or item.get("url") or "").strip()
        ep_id = str(item.get("readable_product_id") or item.get("id") or "").strip()
        if viewer_uri:
            ep_link = urljoin(f"{site_base}/", viewer_uri)
        elif ep_id:
            ep_link = f"{site_base}/episode/{ep_id}"
        else:
            continue
        if not title:
            continue
        ts = _parse_ts(item.get("display_open_at") or item.get("open_at") or item.get("published_at"))
        label, num_val = _format_chapter_label(title)
        if not label:
            continue
        is_notice = bool(num_val is None and _NOTICE_TITLE_RE.search(title))
        parsed.append({
            "chapter": label,
            "num_val": num_val,
            "url": ep_link,
            "ts": ts,
            "pos": pos,
            "is_notice": is_notice,
            "source": "api",
        })

    # Guard against ascending-truncated pagination (if API ignored sort_order=desc and returned oldest 50).
    if len(parsed) >= 40:
        first_ts = parsed[0].get("ts")
        last_ts = parsed[-1].get("ts")
        if first_ts is not None and last_ts is not None and first_ts < last_ts:
            return []

    return parsed


def _parse_feed_xml(xml_bytes, site_base):
    if not xml_bytes:
        return []
    try:
        root = ET.fromstring(xml_bytes)
    except Exception:
        return []

    def _local(tag):
        return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""

    entries = []
    root_name = _local(root.tag)

    if root_name == "rss" or root.find(".//item") is not None:
        items = [el for el in root.iter() if _local(el.tag) == "item"]
        for pos, item in enumerate(items[:40]):
            title = ""
            link = ""
            pub = ""
            for ch in item:
                cname = _local(ch.tag)
                if cname == "title" and ch.text:
                    title = ch.text.strip()
                elif cname == "link" and ch.text:
                    link = ch.text.strip()
                elif cname in ("pubdate", "date", "updated") and ch.text:
                    pub = ch.text.strip()
            if not title or not link:
                continue
            full_link = urljoin(f"{site_base}/", link)
            label, num_val = _format_chapter_label(title)
            if not label:
                continue
            entries.append({
                "chapter": label,
                "num_val": num_val,
                "url": full_link,
                "ts": _parse_ts(pub),
                "pos": pos,
                "is_notice": bool(num_val is None and _NOTICE_TITLE_RE.search(title)),
                "source": "feed",
            })
    elif root_name == "feed":
        items = [el for el in root if _local(el.tag) == "entry"]
        for pos, entry in enumerate(items[:40]):
            title = ""
            link = ""
            pub = ""
            for ch in entry:
                cname = _local(ch.tag)
                if cname == "title" and ch.text:
                    title = ch.text.strip()
                elif cname == "link":
                    href = (ch.attrib.get("href") or "").strip()
                    rel = (ch.attrib.get("rel") or "alternate").strip().lower()
                    if href and (not link or rel == "alternate"):
                        link = href
                elif cname in ("updated", "published") and ch.text:
                    if not pub or cname == "published":
                        pub = ch.text.strip()
            if not title or not link:
                continue
            full_link = urljoin(f"{site_base}/", link)
            label, num_val = _format_chapter_label(title)
            if not label:
                continue
            entries.append({
                "chapter": label,
                "num_val": num_val,
                "url": full_link,
                "ts": _parse_ts(pub),
                "pos": pos,
                "is_notice": bool(num_val is None and _NOTICE_TITLE_RE.search(title)),
                "source": "feed",
            })

    return entries


def _fetch_series_feed_episodes(series_id, site_base, requests_mod=None, timeout=25):
    for feed_kind in ("rss", "atom"):
        feed_url = f"{site_base}/{feed_kind}/series/{series_id}"
        r = _http_get(feed_url, _HTTP_HEADERS, requests_mod=requests_mod, timeout=timeout)
        if r is None or getattr(r, "status_code", 0) != 200:
            continue
        raw_bytes = getattr(r, "content", None)
        if not raw_bytes:
            txt = getattr(r, "text", "")
            raw_bytes = txt.encode("utf-8", errors="ignore") if txt else b""
        parsed = _parse_feed_xml(raw_bytes, site_base)
        if parsed:
            return parsed
    return []


def _pick_best_episode(candidates):
    if not candidates:
        return None
    non_notice = [c for c in candidates if not c.get("is_notice")]
    pool = non_notice if non_notice else candidates

    # Prefer newest published timestamp when available; break ties by chapter number then feed order.
    with_ts = [c for c in pool if c.get("ts") is not None]
    if with_ts:
        best = max(
            with_ts,
            key=lambda c: (
                c["ts"],
                c["num_val"] if c.get("num_val") is not None else -1.0,
                1 if c.get("source") == "api" else 0,
                -c.get("pos", 0),
            ),
        )
        return best

    with_num = [c for c in pool if c.get("num_val") is not None]
    if with_num:
        return max(with_num, key=lambda c: (c["num_val"], -c.get("pos", 0)))

    return pool[0]


def fetch_latest(series, requests_mod=None, timeout=30):
    """Fetch latest episode (both free and paid) strictly for this Comic DAYS series."""
    series_url = _normalize_url((series or {}).get("url") or "")
    if not series_url:
        return None

    series_id, site_base = _resolve_series_id(series_url, requests_mod=requests_mod, timeout=timeout)
    if not series_id:
        return None

    api_eps = _fetch_pagination_episodes(series_id, site_base, series_url, requests_mod=requests_mod, timeout=timeout)
    feed_eps = _fetch_series_feed_episodes(series_id, site_base, requests_mod=requests_mod, timeout=timeout)

    combined = api_eps + feed_eps
    best = _pick_best_episode(combined)
    if not best:
        return None

    return {
        "chapter": best["chapter"],
        "url": best["url"],
        "_api_verified": True,
    }


def verify_chapter_free(url, chapter_id=None, requests_mod=None, timeout=25):
    """Comic DAYS tracks both free and paid episodes, so never suppress alerts on paywall check."""
    return "free"


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    """Strict HTML fallback: reads only #episode-json and the series' own episode list (never recommendations)."""
    clean_base = _normalize_url(base_url) or "https://comic-days.com"
    ep_json = _extract_episode_json_from_html(html)
    if isinstance(ep_json, dict):
        rp = ep_json.get("readableProduct")
        if isinstance(rp, dict):
            title = norm(rp.get("title") or "").strip()
            ep_id = str(rp.get("id") or "").strip()
            label, _ = _format_chapter_label(title)
            if label:
                ep_url = f"{_site_base(clean_base)}/episode/{ep_id}" if ep_id else clean_base
                return {"chapter": label, "url": ep_url}
    return None


def extract_images(html, base_url):
    return []


def build_chapter_url(base_url, ch_num):
    return None
