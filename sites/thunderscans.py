"""Site adapter for Thunder Scans (en-thunderscans.com, Mihon MangaThemesiaAlt).

Matches Mihon ThunderScans.kt:
  - Uses standard MangaThemesia HTML chapter list (`#chapterlist li`, `div.bxcl li`, `div.cl li`).
  - Chapters with blank/missing `href` (or `#locked-*` / `data-id` without a real URL) are
    explicitly treated as paid/locked chapters when `free_only=True`.
  - Falls back to `parse_themesia_chapters` and `parse_modern_ssr_chapters` for full compatibility.
"""
import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .common import (
    build_slug_chapter_url,
    decode_url_slug,
    extract_selector_images,
    extract_ts_reader_images,
    has_hard_paid_marker,
    is_dead_href,
    looks_paid,
    match_chapter_num,
    norm,
    parse_modern_ssr_chapters,
    parse_themesia_chapters,
)

NAME = "thunderscans"
DOMAINS = ("thunderscans.",)
READER_SELECTORS = ("#readerarea", ".reading-content", ".chapter-content")

_THEMESIA_ROW_SELECTORS = (
    "#chapterlist li",
    "div.bxcl li",
    "div.cl li",
    "ul li div.chbox",
)
_LOCKED_CLASS_RE = re.compile(r"(?:^|\s)(?:paid|locked|premium|coin|vip)(?:\s|$)", re.I)


def _parse_mihon_thunderscans_dom(html, base_url, free_only=True, series_title="", allow_status=False):
    """Direct Mihon ThunderScans.kt / MangaThemesiaPaidChapterHelper chapter parser."""
    soup = BeautifulSoup(norm(html), "html.parser")
    rows = []
    for sel in _THEMESIA_ROW_SELECTORS:
        found = soup.select(sel)
        if found:
            rows = found
            break
    if not rows:
        return None

    best = None
    total_valid = 0
    for pos, row in enumerate(rows):
        a = row.select_one("a")
        if a is None:
            continue
        href = (a.get("href") or "").strip()
        text = norm(
            (row.select_one(".chapternum") or a).get_text(" ", strip=True)
        )
        num_str = match_chapter_num(text) or match_chapter_num(href)
        if not num_str:
            continue
        try:
            num_val = float(num_str)
        except (TypeError, ValueError):
            continue

        total_valid += 1
        row_html = str(row)
        row_cls = " ".join(str(c) for c in (row.get("class") or []))
        a_cls = " ".join(str(c) for c in (a.get("class") or []))

        # Mihon ThunderScans.kt: blank href (with data-id) or #locked- means paid/locked chapter.
        is_blank_locked = (not href) or href.startswith("#locked-") or is_dead_href(href)
        is_paid = (
            is_blank_locked
            or "🔒" in text
            or bool(_LOCKED_CLASS_RE.search(row_cls) or _LOCKED_CLASS_RE.search(a_cls))
            or has_hard_paid_marker(href, row_html)
            or looks_paid(row_html, series_title=series_title, series_url=base_url)
        )

        if free_only and is_paid:
            continue

        full_url = urljoin(base_url, href) if not is_blank_locked else base_url
        cand_key = (num_val, -pos)
        if best is None or cand_key > best[0]:
            best = (cand_key, {"chapter": f"Chapter {num_str}", "url": full_url})

    if best is not None:
        return best[1]
    if free_only and total_valid > 0:
        return {"_all_paid": True} if allow_status else None
    return None


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    mihon_res = _parse_mihon_thunderscans_dom(
        html,
        base_url,
        free_only=free_only,
        series_title=series_title,
        allow_status=True,
    )
    if mihon_res:
        if mihon_res.get("_all_paid"):
            return {"_all_paid": True} if allow_status else None
        return mihon_res

    res = parse_themesia_chapters(
        html,
        base_url,
        free_only=free_only,
        series_title=series_title,
        allow_status=True,
        check_bare_coin=True,
        allowed_host_tokens=DOMAINS,
    )
    if res:
        if res.get("_all_paid"):
            return {"_all_paid": True} if allow_status else None
        return res
    return parse_modern_ssr_chapters(
        html,
        base_url,
        free_only=free_only,
        series_title=series_title,
        allow_status=allow_status,
        allowed_host_tokens=DOMAINS,
        chapter_path_tokens=("-chapter-", "/chapter-"),
    )


def extract_images(html, base_url):
    ts_imgs = extract_ts_reader_images(html)
    dom_imgs = extract_selector_images(html, base_url, READER_SELECTORS)
    return dom_imgs if len(dom_imgs) >= len(ts_imgs) + 2 else (ts_imgs or dom_imgs)


def build_chapter_url(base_url, ch_num):
    base_str = str(base_url or "")
    clean_num = str(ch_num).strip()
    if not base_str or not clean_num:
        return None
    if re.search(r"(?<![a-z0-9])(chapter|ch|ep)([-_/])(\d+(?:[.-]\d+)?)", base_str, re.I):
        return build_slug_chapter_url(base_str, clean_num, sep="-")
    parsed = urlparse(base_str)
    slug = decode_url_slug(base_str)
    if parsed.scheme and parsed.netloc and slug:
        return f"{parsed.scheme}://{parsed.netloc}/{slug}-chapter-{clean_num}/"
    return None
