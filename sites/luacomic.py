"""Site adapter for Lua Comic (luacomic.org — HeanCMS API + SSR/Browser fallback).

Uses Mihon HeanCms JSON API (/series/{slug}, /chapter/query, /chapter/{series}/{slug})
for accurate free/paid filtering, and falls back to SSR/Browser parsing with bare-coin
price detection and sibling "Free"-badge contrast if the API is unavailable or blocked.

Optional proxy support:
Set environment variable `LUACOMIC_PROXY` (e.g. `http://user:pass@host:port` or
`socks5h://user:pass@host:port`) to route ONLY LuaComic API calls through a proxy.
"""
from datetime import datetime, timezone
import json
import os
import re
import time
from urllib.parse import quote, unquote, urljoin, urlparse

from .common import (
    BARE_NUM_RE,
    build_slug_chapter_url,
    extract_embedded_page_urls,
    extract_selector_images,
    match_chapter_num,
    parse_modern_ssr_chapters,
    slug_variants_for_url,
    to_ascii_digits,
)

NAME = "luacomic"
DOMAINS = ("luacomic.",)
READER_SELECTORS = ("#readerarea", ".chapter-content", ".reading-content", "p.flex.flex-col")
BROWSER_WAITS_MS = (5000, 6000, 7000, 8000, 8000, 8000, 12000)
BROWSER_CHALLENGE_RELOAD_STEP = 5
BROWSER_EMPTY_RELOAD_STEP = 4

_MANGA_SUBDIR = "series"
_PER_PAGE_CHAPTERS = 1000
_MAX_CHAPTER_PAGES = 15
_API_MIN_INTERVAL_SEC = 0.5
_LAST_API_CALL_MONO = 0.0

_API_HEADERS_BASE = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-site",
}


def _get_proxy_dict():
    raw = (os.environ.get("LUACOMIC_PROXY") or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = f"http://{raw}"
    return {"http": raw, "https": raw}


def _api_and_site_bases(url):
    parsed = urlparse(str(url or "").strip())
    scheme = parsed.scheme if parsed.scheme in ("http", "https") else "https"
    raw_host = (parsed.netloc or "").strip().lower()
    if not raw_host:
        return None, None
    bare_host = raw_host[4:] if raw_host.startswith("www.") else raw_host
    api_host = bare_host if bare_host.startswith("api.") else f"api.{bare_host}"
    return f"{scheme}://{api_host}", f"{scheme}://{raw_host}"


def _extract_series_slugs(url):
    parsed = urlparse(str(url or "").strip())
    segs = [unquote(s).strip() for s in (parsed.path or "").split("/") if s.strip()]
    if not segs:
        return []
    primary = segs[1] if (len(segs) >= 2 and segs[0].lower() in ("series", "comics", "comic", "manga")) else segs[-1]
    if not primary:
        return []
    out = [primary]
    no_apos = primary.replace("'", "").replace("’", "").replace("‘", "")
    if no_apos and no_apos != primary:
        out.append(no_apos)
    return out


def _extract_chapter_path_parts(url):
    parsed = urlparse(str(url or "").strip())
    segs = [unquote(s).strip() for s in (parsed.path or "").split("/") if s.strip()]
    if len(segs) >= 3 and segs[0].lower() in ("series", "comics", "comic", "manga"):
        return segs[1], segs[2]
    return "", ""


def _is_truthy_flag(val):
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        return val.strip().lower() in ("true", "1", "yes")
    return False


def _parse_price(val):
    if val is None:
        return None
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    try:
        return float(str(val).strip())
    except (TypeError, ValueError):
        return None


def _parse_timestamp(val):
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
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    s = re.sub(r"(\.\d{6})\d+", r" ", s)
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


def _is_chapter_locked(ch, now_ts=None):
    """Mirrors Mihon HeanCms.kt: price == 0 and created_at <= currentTimestamp."""
    if not isinstance(ch, dict):
        return True
    if (
        _is_truthy_flag(ch.get("is_locked"))
        or _is_truthy_flag(ch.get("isLocked"))
        or _is_truthy_flag(ch.get("is_paid"))
        or _is_truthy_flag(ch.get("isPaid"))
        or _is_truthy_flag(ch.get("paywall"))
    ):
        return True

    price_val = _parse_price(ch.get("price"))
    if price_val is None or price_val != 0.0:
        return True

    now = float(time.time() if now_ts is None else now_ts)
    created_ts = _parse_timestamp(ch.get("created_at") or ch.get("createdAt"))
    if created_ts is not None and created_ts > now + 60:
        return True

    return False


def _extract_chapter_num(ch):
    name = str(ch.get("chapter_name") or ch.get("name") or "").strip()
    slug = str(ch.get("chapter_slug") or ch.get("slug") or "").strip()
    title = str(ch.get("chapter_title") or ch.get("title") or "").strip()

    matched = match_chapter_num(name)
    if not matched and name:
        bm = BARE_NUM_RE.match(to_ascii_digits(name))
        if bm:
            matched = bm.group(1)
    if not matched:
        matched = match_chapter_num(slug) or match_chapter_num(title)
    if not matched:
        return None, None
    try:
        fval = float(matched)
        num_str = str(int(fval)) if fval.is_integer() else f"{fval:g}"
        return fval, num_str
    except (TypeError, ValueError):
        return None, None


def _throttle_api():
    global _LAST_API_CALL_MONO
    if _API_MIN_INTERVAL_SEC <= 0:
        return
    now = time.monotonic()
    elapsed = now - _LAST_API_CALL_MONO
    if _LAST_API_CALL_MONO > 0 and elapsed < _API_MIN_INTERVAL_SEC:
        time.sleep(_API_MIN_INTERVAL_SEC - elapsed)
    _LAST_API_CALL_MONO = time.monotonic()


def _parse_json_obj(resp):
    try:
        payload = resp.json()
        if isinstance(payload, dict):
            return payload
    except Exception:
        pass
    txt = getattr(resp, "text", None)
    if isinstance(txt, str) and txt.strip().startswith("{"):
        try:
            payload = json.loads(txt)
            if isinstance(payload, dict):
                return payload
        except Exception:
            pass
    return None


def _api_get_json(api_url, site_base, requests_mod=None, timeout=30):
    headers = dict(_API_HEADERS_BASE)
    headers["Origin"] = site_base
    headers["Referer"] = f"{site_base}/"
    proxies = _get_proxy_dict()

    try:
        from curl_cffi import requests as creq
    except Exception:
        creq = None

    if creq is not None:
        session_cls = getattr(creq, "Session", None)
        for fp in ("chrome131", "chrome124", "safari17_0"):
            _throttle_api()
            req_kwargs = {"headers": headers, "timeout": timeout}
            if proxies:
                req_kwargs["proxies"] = proxies
            try:
                if callable(session_cls):
                    with session_cls(impersonate=fp) as s:
                        r = s.get(api_url, **req_kwargs)
                else:
                    r = creq.get(api_url, impersonate=fp, **req_kwargs)
            except Exception:
                continue
            status = getattr(r, "status_code", 0)
            if status in (403, 429, 503):
                if status == 429:
                    time.sleep(max(_API_MIN_INTERVAL_SEC, 1.5))
                continue
            if status != 200:
                return None
            payload = _parse_json_obj(r)
            if payload is not None:
                return payload
            return None

    if requests_mod is None:
        return None
    for attempt in range(2):
        _throttle_api()
        req_kwargs = {"headers": headers, "timeout": timeout}
        if proxies:
            req_kwargs["proxies"] = proxies
        try:
            r = requests_mod.get(api_url, **req_kwargs)
            status = getattr(r, "status_code", 0)
            if status == 429 and attempt == 0:
                time.sleep(max(_API_MIN_INTERVAL_SEC, 1.5))
                continue
            if status != 200:
                return None
            return _parse_json_obj(r)
        except Exception:
            return None
    return None


def fetch_latest(series, requests_mod=None, timeout=30):
    """Fetch latest chapter via Lua Comic / HeanCMS JSON API (exact Mihon HeanCms.kt flow)."""
    series_url = str((series or {}).get("url") or "").strip()
    api_base, site_base = _api_and_site_bases(series_url)
    slugs = _extract_series_slugs(series_url)
    if not api_base or not site_base or not slugs:
        return None

    series_data = None
    matched_slug = slugs[0]
    for cand_slug in slugs:
        series_ep = f"{api_base}/series/{quote(cand_slug, safe='')}"
        res = _api_get_json(series_ep, site_base, requests_mod=requests_mod, timeout=timeout)
        if isinstance(res, dict) and res.get("id") is not None:
            series_data = res
            matched_slug = cand_slug
            break

    if not isinstance(series_data, dict):
        return None

    series_id = series_data.get("id")
    if series_id is None:
        return None

    series_slug = str(series_data.get("series_slug") or series_data.get("slug") or matched_slug).strip() or matched_slug

    chapter_list = []
    page = 1
    while page <= _MAX_CHAPTER_PAGES:
        ch_ep = (
            f"{api_base}/chapter/query"
            f"?page={page}&perPage={_PER_PAGE_CHAPTERS}&series_id={quote(str(series_id), safe='')}"
        )
        ch_payload = _api_get_json(ch_ep, site_base, requests_mod=requests_mod, timeout=timeout)
        if not isinstance(ch_payload, dict):
            break
        batch = ch_payload.get("data")
        if not isinstance(batch, list) or not batch:
            break
        chapter_list.extend(batch)

        meta = ch_payload.get("meta") if isinstance(ch_payload.get("meta"), dict) else {}
        cur_page = meta.get("current_page")
        last_page = meta.get("last_page")
        if isinstance(cur_page, int) and isinstance(last_page, int) and cur_page < last_page:
            page += 1
        else:
            break

    if not chapter_list:
        return None

    free_only = bool((series or {}).get("free_only", True))
    now_ts = time.time()
    valid_total = 0
    best = None

    for pos, ch in enumerate(chapter_list):
        if not isinstance(ch, dict):
            continue
        num_val, num_str = _extract_chapter_num(ch)
        if num_val is None or not num_str:
            continue

        # Mihon HeanCms.kt hides future-scheduled chapters; paid chapters filtered when free_only=True.
        created_ts = _parse_timestamp(ch.get("created_at") or ch.get("createdAt"))
        if created_ts is not None and created_ts > now_ts + 60:
            valid_total += 1
            continue

        valid_total += 1
        if free_only and _is_chapter_locked(ch, now_ts=now_ts):
            continue

        ch_slug = str(ch.get("chapter_slug") or ch.get("slug") or "").strip()
        if ch_slug:
            ch_url = f"{site_base}/{_MANGA_SUBDIR}/{series_slug}/{ch_slug}"
        else:
            ch_url = build_chapter_url(series_url, num_str) or series_url

        res_obj = {
            "chapter": f"Chapter {num_str}",
            "url": ch_url,
            "_api_verified": True,
        }
        if ch.get("id") is not None:
            res_obj["_chapter_id"] = ch.get("id")

        sort_key = (num_val, -pos)
        if best is None or sort_key > best[0]:
            best = (sort_key, res_obj)

    if best is not None:
        return best[1]
    if free_only and valid_total > 0:
        return {"_all_paid": True}
    return None


def verify_chapter_free(url, chapter_id=None, requests_mod=None, timeout=25):
    """API-level pre-broadcast check using /chapter/{seriesSlug}/{chapterSlug} (HeanCms.kt getPageList)."""
    api_base, site_base = _api_and_site_bases(url)
    series_slug, ch_slug = _extract_chapter_path_parts(url)
    if not api_base or not site_base or not series_slug or not ch_slug:
        return "unknown"

    ep = f"{api_base}/chapter/{quote(series_slug, safe='')}/{quote(ch_slug, safe='')}"
    data = _api_get_json(ep, site_base, requests_mod=requests_mod, timeout=timeout)
    if not isinstance(data, dict):
        return "unknown"

    paywall = _is_truthy_flag(data.get("paywall"))
    chapter_obj = data.get("chapter") if isinstance(data.get("chapter"), dict) else {}
    chapter_data = chapter_obj.get("chapter_data") if isinstance(chapter_obj.get("chapter_data"), dict) else None
    images = chapter_data.get("images") if isinstance(chapter_data, dict) else None
    has_images = isinstance(images, list) and len(images) > 0

    if paywall and not has_images:
        return "locked"
    if (not paywall) and has_images:
        return "free"
    return "unknown"


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    variants = slug_variants_for_url(base_url)
    return parse_modern_ssr_chapters(
        html,
        base_url,
        slug_variants=variants,
        free_only=free_only,
        series_title=series_title,
        allow_status=allow_status,
        allowed_host_tokens=DOMAINS,
        chapter_path_tokens=("/chapter-", "chapter-"),
        check_bare_coin=True,
        free_label_contrast=True,
    )


def extract_images(html, base_url):
    json_imgs = extract_embedded_page_urls(html)
    dom_imgs = extract_selector_images(html, base_url, READER_SELECTORS)
    return dom_imgs if len(dom_imgs) >= len(json_imgs) + 2 else (json_imgs or dom_imgs)


def build_chapter_url(base_url, ch_num):
    return build_slug_chapter_url(base_url, ch_num, sep="-")
def fetch_images(chapter_url, requests_mod=None, timeout=30):
    """Fetch chapter page URLs via Lua Comic / HeanCMS API (/chapter/{series}/{chapter}).

    Automatically routes through `LUACOMIC_PROXY` when configured.
    Returns `{"_locked": True}` if paywalled, or a list of absolute image URLs.
    """
    api_base, site_base = _api_and_site_bases(chapter_url)
    series_slug, ch_slug = _extract_chapter_path_parts(chapter_url)
    if not api_base or not site_base or not series_slug or not ch_slug:
        return []

    ep = f"{api_base}/chapter/{quote(series_slug, safe='')}/{quote(ch_slug, safe='')}"
    data = _api_get_json(ep, site_base, requests_mod=requests_mod, timeout=timeout)
    if not isinstance(data, dict):
        return []

    paywall = _is_truthy_flag(data.get("paywall"))
    chapter_obj = data.get("chapter") if isinstance(data.get("chapter"), dict) else {}
    chapter_data = chapter_obj.get("chapter_data") if isinstance(chapter_obj.get("chapter_data"), dict) else {}
    raw_images = chapter_data.get("images") if isinstance(chapter_data, dict) else None

    if paywall and not (isinstance(raw_images, list) and len(raw_images) > 0):
        print(f"[luacomic-api] chapter {series_slug}/{ch_slug} is locked (paywall=True).")
        return {"_locked": True}

    if not isinstance(raw_images, list) or not raw_images:
        return []

    urls = []
    seen = set()
    for item in raw_images:
        if isinstance(item, dict):
            raw_u = str(item.get("url") or item.get("src") or item.get("image") or "").strip()
        else:
            raw_u = str(item or "").strip()
        if not raw_u:
            continue
        if raw_u.startswith("//"):
            full_u = f"https:{raw_u}"
        elif raw_u.startswith("http://") or raw_u.startswith("https://"):
            full_u = raw_u
        else:
            full_u = urljoin(f"{api_base}/", raw_u.lstrip("/"))
        if full_u.startswith("http") and full_u not in seen:
            seen.add(full_u)
            urls.append(full_u)

    print(f"[luacomic-api] {series_slug}/{ch_slug}: fetched {len(urls)} page URLs via HeanCMS API.")
    return urls
