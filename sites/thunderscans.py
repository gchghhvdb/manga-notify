"""Site adapter for Thunder Scans (en-thunderscans.com, Themesia/MangaReader)."""
import re
from urllib.parse import urlparse

from .common import (
    build_slug_chapter_url,
    decode_url_slug,
    extract_selector_images,
    extract_ts_reader_images,
    parse_modern_ssr_chapters,
    parse_themesia_chapters,
)

NAME = "thunderscans"
DOMAINS = ("thunderscans.",)
READER_SELECTORS = ("#readerarea", ".reading-content", ".chapter-content")


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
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
