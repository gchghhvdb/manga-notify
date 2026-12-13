"""Site adapter for Rawkuma (rawkuma.net).

Guards against two real-world Rawkuma pitfalls:
1. Off-domain download buttons (e.g. drive.google.com/uc?id=...9eP671...) must never be treated as chapters.
2. Chapter URLs include a trailing 5+-digit WordPress post ID (e.g. chapter-46.442003/), so the
   post ID is stripped from the parsed chapter number while preserving the full clickable URL,
   and arbitrary chapter URL synthesis is explicitly disabled (returns None).
"""
import html as html_lib
import re
from urllib.parse import unquote, urljoin

from bs4 import BeautifulSoup

from .common import (
    climb_chapter_row,
    extract_embedded_page_urls,
    extract_json_chapter_locks,
    extract_selector_images,
    extract_ts_reader_images,
    finalize_candidates,
    find_best_container,
    has_hard_paid_marker,
    is_dead_href,
    is_ignored_chapter_href,
    is_in_excluded_section,
    looks_paid,
    match_chapter_num,
    norm,
    slug_variants_for_url,
)

NAME = "rawkuma"
DOMAINS = ("rawkuma.",)
READER_SELECTORS = ("#readerarea", ".reading-content", ".chapter-content")
LIST_SELECTORS = (
    "#chapterlist",
    ".eplister",
    "ul.clstyle",
    "[id*='chapter-list']",
    "[class*='chapter-list']",
    ".list-chapters",
)
_POST_ID_SUFFIX_RE = re.compile(r"^(\d{1,5}(?:\.\d{1,3})?)\.\d{5,}$")


def strip_post_id(num_str):
    s = str(num_str or "").strip()
    m = _POST_ID_SUFFIX_RE.match(s)
    return m.group(1) if m else s


def _extract_rawkuma_num(text, href, data_num=""):
    dn = (data_num or "").strip()
    if dn and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]+)?", dn):
        return strip_post_id(dn)
    num = match_chapter_num(text)
    if num:
        return strip_post_id(num)
    decoded = unquote(html_lib.unescape(href or ""))
    # Handle hyphenated decimal chapter before post ID, e.g. chapter-46-5.442004/
    m_dec = re.search(r"(?<![a-z0-9])chapter[-_](\d{1,5})[-_](\d{1,2})\.\d{5,}(?=/|[?#]|$)", decoded, re.I)
    if m_dec:
        return f"{m_dec.group(1)}.{m_dec.group(2)}"
    num_url = match_chapter_num(decoded)
    return strip_post_id(num_url) if num_url else None


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    soup = BeautifulSoup(norm(html), "html.parser")
    variants = slug_variants_for_url(base_url)
    json_locked = {float(strip_post_id(f"{v:g}")) for v in extract_json_chapter_locks(html)}

    container = find_best_container(soup, LIST_SELECTORS)
    roots = [(container, True)] if container is not None else []
    roots.append((soup, False))

    for root, is_dedicated in roots:
        by_key = {}
        for a in root.find_all("a"):
            cls = " ".join(a.get("class") or []).lower()
            if "dload" in cls or "download" in cls:
                continue
            if is_in_excluded_section(a, root):
                continue
            href = (a.get("href") or "").strip()
            if is_ignored_chapter_href(href, base_url, DOMAINS):
                continue
            dead = is_dead_href(href)
            decoded_low = unquote(html_lib.unescape(href)).lower()
            if not dead and "chapter" not in decoded_low and not is_dedicated:
                continue

            row_el = a.find_parent("li") if (a.find_parent("li") and root.find("li")) else climb_chapter_row(a, root)
            if row_el is None:
                row_el = a
            chap_el = row_el.select_one(".chapternum")
            chap_text = norm(chap_el.get_text(" ", strip=True)) if chap_el else norm(a.get_text(" ", strip=True))
            data_num = (row_el.get("data-num") or a.get("data-num") or "").strip()
            num = _extract_rawkuma_num(chap_text, href, data_num=data_num)
            if not num:
                continue

            slug_match = any(v in decoded_low for v in variants)
            num_val = float(num)
            row_html = str(row_el)
            hard_paid = has_hard_paid_marker(href, row_html) or (num_val in json_locked)
            is_paid = hard_paid or looks_paid(
                row_html, series_title=series_title, series_url=base_url, extra_slugs=variants
            )
            full_url = urljoin(base_url, href) if not dead else base_url
            key = (slug_match, num_val)
            existing = by_key.get(key)
            if existing:
                existing[3] = existing[3] or is_paid
                existing[4] = existing[4] or hard_paid
                if existing[2] == base_url and full_url != base_url:
                    existing[2] = full_url
            else:
                by_key[key] = [num_val, num, full_url, is_paid, hard_paid]

        if by_key:
            has_slug = any(k[0] for k in by_key)
            cands = [tuple(v) for (is_m, _), v in by_key.items() if (not has_slug or is_m)]
            return finalize_candidates(cands, free_only=free_only, allow_status=allow_status)

    return None


def extract_images(html, base_url):
    ts_imgs = extract_ts_reader_images(html)
    if len(ts_imgs) >= 2:
        return ts_imgs
    json_imgs = extract_embedded_page_urls(html)
    dom_imgs = extract_selector_images(html, base_url, READER_SELECTORS)
    return dom_imgs if len(dom_imgs) >= len(json_imgs) + 2 else (json_imgs or dom_imgs)


def build_chapter_url(base_url, ch_num):
    # Cannot synthesize Rawkuma URLs because each chapter carries a unique WordPress post ID suffix.
    return None
