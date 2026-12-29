"""Site adapter for Mgeko / MangaRawClub (mgeko.cc / mgeko.com) -- Mihon implementation.

Implements Mihon's MangaRawClub.kt protocol:
  - Fetches chapters from `<manga_url>/all-chapters/` (with base-page fallback).
  - Parses `ul.chapter-list > li` entries and strips the `-eng-li` suffix from chapter names.
  - Extracts page URLs from `#chapter-reader img` while filtering out `credits-mgeko.png`.
  - Provides both fast HTTP (`curl_cffi`) and Camoufox browser fallback hooks.
"""
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .common import dedupe_keep_order, is_bad_image_url

NAME = "mgeko"
DOMAINS = (
    "mgeko.cc",
    "mgeko.com",
    "mgeko.net",
    "mangageko.com",
    "mangageko.cc",
    "mangaraw.club",
)
READER_SELECTORS = ("#chapter-reader", ".chapter-reader", "#readerarea")

_CF_TITLE_RE = re.compile(
    r"(?:just a moment|attention required|checking your browser|verify you are human|security check|ddos-guard)",
    re.I,
)
_CF_HTML_RE = re.compile(
    r"(?:challenges\.cloudflare\.com|cf-turnstile|__cf_chl_|cf-browser-verification|challenge-platform)",
    re.I,
)
_NUM_EXTRACT_RE = re.compile(
    r"(?:chapter|chap|ch)[\s\-_.:#/]*(\d{1,5}(?:[.-]\d+)?)"
    r"|^\s*(\d{1,5}(?:[.-]\d+)?)\b",
    re.I,
)
_URL_CH_RE = re.compile(
    r"(?<![a-z0-9])(chapter|ch|ep)([-_/])(\d+(?:[.-]\d+)?)",
    re.I,
)
_PLACEHOLDER_SRC_RE = re.compile(
    r"(?:loading|spinner|placeholder|blank|transparent|spacer|pixel)",
    re.I,
)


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
    path = p.path or "/"
    query = f"?{p.query}" if p.query else ""
    return f"{scheme}://{netloc}{path}{query}"


def _all_chapters_url(series_url):
    clean = _normalize_url(series_url)
    if not clean:
        return ""
    p = urlparse(clean)
    path = (p.path or "/").rstrip("/")
    if path.lower().endswith("/all-chapters"):
        return f"{p.scheme}://{p.netloc}{path}/"
    return f"{p.scheme}://{p.netloc}{path}/all-chapters/"


def _is_cf_page(html_text):
    raw = str(html_text or "")
    if not raw:
        return True
    head = raw[:8000]
    m = re.search(r"<title[^>]*>(.*?)</title>", head, re.I | re.S)
    title = m.group(1).strip() if m else ""
    if _CF_TITLE_RE.search(title):
        return True
    if len(raw) < 45000 and _CF_HTML_RE.search(head):
        return True
    return False


def _http_get(url, referer="", requests_mod=None, timeout=30):
    base_headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if referer:
        base_headers["Referer"] = referer

    try:
        from curl_cffi import requests as creq
    except Exception:
        creq = None

    if creq is not None:
        for fp in ("chrome124", "chrome131", "safari17_0"):
            try:
                r = creq.get(
                    url,
                    headers=base_headers,
                    impersonate=fp,
                    timeout=timeout,
                    allow_redirects=True,
                )
                if r.status_code in (404, 410):
                    return r
                if r.status_code == 200 and r.text and not _is_cf_page(r.text):
                    return r
            except Exception:
                continue

    req_mod = requests_mod
    if req_mod is None:
        import requests as req_mod
    try:
        r = req_mod.get(
            url,
            headers=base_headers,
            timeout=timeout,
            allow_redirects=True,
        )
        if r.status_code == 200 and r.text and not _is_cf_page(r.text):
            return r
    except Exception:
        pass
    return None


def _own_text(el):
    if el is None:
        return ""
    direct = "".join(
        str(node) for node in el.find_all(string=True, recursive=False)
    ).strip()
    return direct or el.get_text(" ", strip=True)


def _clean_chapter_label(raw_title, href=""):
    txt = str(raw_title or "").strip()
    txt = re.sub(r"-eng-li\s*$", "", txt, flags=re.I).strip()
    txt = re.sub(r"^(?:chapter|chap|ch\.?)\s*[-_:#]?\s*", "", txt, flags=re.I).strip()

    num_token = ""
    m = _NUM_EXTRACT_RE.search(txt)
    if m:
        num_token = m.group(1) or m.group(2) or ""
    if not num_token and href:
        m2 = _URL_CH_RE.search(href)
        if m2:
            num_token = m2.group(3)

    if not num_token:
        return None, None

    norm_num = num_token.replace("-", ".")
    try:
        num_val = float(norm_num)
    except ValueError:
        return None, None

    # Clean trailing zeroes only if they came from float formatting; preserve original like 205 or 205.1
    return num_val, f"Chapter {norm_num}"


def parse_chapters(html_text, base_url, free_only=True, series_title="", allow_status=False):
    """Exact port of Mihon MangaRawClub.kt chapter list parsing (`ul.chapter-list > li`)."""
    soup = BeautifulSoup(str(html_text or ""), "html.parser")
    items = soup.select("ul.chapter-list > li")
    if not items:
        items = soup.select("ul.chapter-list li")
    if not items:
        return None

    clean_base = _normalize_url(base_url) or "https://www.mgeko.cc/"
    cands = []
    for pos, li in enumerate(items):
        a = li.select_one("a[href]")
        if not a:
            continue
        href = (a.get("href") or "").strip()
        if not href or href == "#" or href.lower().startswith("javascript:"):
            continue
        full_url = _normalize_url(urljoin(clean_base, href))
        if not full_url:
            continue

        title_el = li.select_one(".chapter-title, .chapter-number")
        raw_name = _own_text(title_el) if title_el is not None else _own_text(a)
        num_val, label = _clean_chapter_label(raw_name, href=full_url)
        if num_val is None or not label:
            continue

        cands.append((num_val, -pos, label, full_url))

    if not cands:
        return None

    best = max(cands, key=lambda x: (x[0], x[1]))
    return {
        "chapter": best[2],
        "url": best[3],
        "_api_verified": True,
    }


def fetch_latest(series, requests_mod=None, timeout=30):
    """Fetches latest chapter from `<manga_url>/all-chapters/` (with base-page fallback)."""
    raw_url = (series or {}).get("url") or ""
    clean_base = _normalize_url(raw_url)
    if not clean_base:
        return None

    all_url = _all_chapters_url(clean_base)
    candidates = [all_url]
    if clean_base.rstrip("/") != all_url.rstrip("/"):
        candidates.append(clean_base)

    free_only = bool((series or {}).get("free_only", True))
    series_title = str((series or {}).get("title") or "")

    for target_url in candidates:
        r = _http_get(target_url, referer=clean_base, requests_mod=requests_mod, timeout=timeout)
        if r is None or r.status_code != 200 or not r.text:
            continue
        final_url = str(getattr(r, "url", "") or target_url)
        res = parse_chapters(
            r.text,
            final_url,
            free_only=free_only,
            series_title=series_title,
            allow_status=True,
        )
        if res:
            return res

    return None


def fetch_latest_with_browser(series, page):
    """Camoufox fallback for Mgeko: opens `<manga_url>/all-chapters/` directly when CF blocks fast HTTP."""
    raw_url = (series or {}).get("url") or ""
    clean_base = _normalize_url(raw_url)
    if not clean_base:
        return None

    target_url = _all_chapters_url(clean_base)
    free_only = bool((series or {}).get("free_only", True))
    series_title = str((series or {}).get("title") or "")

    try:
        page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
    except Exception:
        return None

    for wait_ms in (4000, 4500, 5000, 5000):
        page.wait_for_timeout(wait_ms)
        html_text = page.content() or ""
        if _is_cf_page(html_text):
            continue
        cur_url = str(getattr(page, "url", "") or target_url)
        res = parse_chapters(
            html_text,
            cur_url,
            free_only=free_only,
            series_title=series_title,
            allow_status=True,
        )
        if res:
            return res

    return None


def _pick_img_url(img, base_url):
    src = (img.get("src") or "").strip()
    if src and not src.startswith("data:") and not _PLACEHOLDER_SRC_RE.search(src.rsplit("/", 1)[-1]):
        picked = src
    else:
        picked = ""
        for attr in ("data-src", "data-lazy-src", "data-original", "data-url", "src"):
            val = (img.get(attr) or "").strip()
            if val and not val.startswith("data:"):
                picked = val
                break
    if not picked:
        return ""
    if picked.startswith("//"):
        picked = "https:" + picked
    full = urljoin(base_url or "https://www.mgeko.cc/", picked)
    if not full.startswith("http"):
        return ""
    if "credits-mgeko" in full.lower():
        return ""
    if is_bad_image_url(full):
        return ""
    return full


def extract_images(html_text, base_url):
    """Exact port of Mihon MangaRawClub.kt `getPageList` (`#chapter-reader img` excluding `credits-mgeko.png`)."""
    soup = BeautifulSoup(str(html_text or ""), "html.parser")
    imgs = soup.select("#chapter-reader img")
    if len(imgs) < 2:
        imgs = soup.select(".chapter-reader img, #readerarea img, .reading-content img")

    clean_base = _normalize_url(base_url) or "https://www.mgeko.cc/"
    urls = []
    for img in imgs:
        full = _pick_img_url(img, clean_base)
        if full:
            urls.append(full)
    return dedupe_keep_order(urls)


def fetch_images(ch_url, requests_mod=None, timeout=30):
    """Fetches exact ordered chapter page URLs from Mgeko chapter reader page."""
    clean_url = _normalize_url(ch_url)
    if not clean_url:
        return []

    p = urlparse(clean_url)
    referer = f"{p.scheme}://{p.netloc}/"
    r = _http_get(clean_url, referer=referer, requests_mod=requests_mod, timeout=timeout)
    if r is None or r.status_code != 200 or not r.text:
        return []

    final_url = str(getattr(r, "url", "") or clean_url)
    return extract_images(r.text, final_url)


def build_chapter_url(base_url, ch_num):
    base_str = _normalize_url(base_url)
    clean_num = str(ch_num or "").strip().replace(".", "-")
    if not base_str or not clean_num:
        return None
    matches = list(_URL_CH_RE.finditer(base_str))
    if not matches:
        return None
    m = matches[-1]
    return base_str[:m.start()] + m.group(1) + m.group(2) + clean_num + base_str[m.end():]
