"""Site adapter for Comix (comix.li / comix.to).

URL layout:
  Series:  https://comix.li/title/<hash_id>-<slug>
  Chapter: https://comix.li/title/<hash_id>-<slug>/<upload_id>-chapter-<num>

Because multiple scanlation groups upload rows with the same chapter number and rows include
numeric upvote counts (e.g. thumbs-up 77 / 161), bare-coin heuristics are intentionally disabled
here, chapter URL synthesis returns None (unique upload_id per release), and ties on the highest
chapter number are broken by newest release (smallest relative age, then highest upload_id).
"""
import html as html_lib
import re
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup

from .common import (
    JSON_FREE_FALSE_RE,
    JSON_LOCK_BOOL_RE,
    JSON_LOCK_PRICE_RE,
    JSON_OBJ_RE,
    JSON_UNLOCK_TS_RE,
    SHORTCUT_LINK_TEXT_RE,
    _parse_timestamp,
    climb_chapter_row,
    deep_unescape,
    extract_embedded_page_urls,
    extract_json_chapter_locks,
    extract_selector_images,
    extract_ts_reader_images,
    has_hard_paid_marker,
    is_dead_href,
    is_ignored_chapter_href,
    is_in_excluded_section,
    looks_paid,
    match_chapter_num,
    norm,
    to_ascii_digits,
)

NAME = "comix"
DOMAINS = ("comix.li", "comix.to")
READER_SELECTORS = (
    ".chapter-images",
    ".read-images",
    ".reader-images",
    ".images-container",
    "[class*='reader'] [class*='image']",
    "[class*='chapter-content']",
    "#readerarea",
    ".reading-content",
    "main",
)
# Slightly longer passive wait for JS SPA hydration, scoped strictly to Comix.
BROWSER_WAITS_MS = (6000, 6000, 7000, 8000, 8000, 10000)
BROWSER_CHALLENGE_RELOAD_STEP = 4
BROWSER_EMPTY_RELOAD_STEP = 3

_TITLE_SEGMENT_RE = re.compile(r"/title/(([a-z0-9]{3,12})(?:-[^/?#]*)?)", re.I)
_CHAPTER_PATH_RE = re.compile(
    r"/title/([^/?#]+)/(\d+)(?:-(?:chapter|chap|ch)[-_]?(\d{1,5}(?:[.-]\d{1,3})?))?(?=/|[?#]|$)",
    re.I,
)
_REL_AGE_RE = re.compile(
    r"\b(just\s+now|yesterday|today)\b"
    r"|\b(an?|\d+)\s*(mo(?:nths?|s)?|years?|yrs?|y|weeks?|wks?|w|days?|d|hours?|hrs?|h|min(?:ute)?s?|m|sec(?:ond)?s?|s)\s+ago\b",
    re.I,
)
_UNIT_SECONDS = {
    "s": 1,
    "m": 60,
    "h": 3600,
    "d": 86400,
    "w": 604800,
    "mo": 2592000,
    "y": 31536000,
}
_DISABLED_CLASS_RE = re.compile(r"(?:^|\s)(?:pointer-events-none|disabled|is-disabled|chapter-locked)(?:\s|$)", re.I)
_COMIX_JSON_OBJ_HINT_RE = re.compile(r'"chapter_id"\s*:', re.I)
_COMIX_JSON_ID_RE = re.compile(r'"chapter_id"\s*:\s*"?(\d+)"?', re.I)
_COMIX_JSON_NUM_RE = re.compile(r'"number"\s*:\s*"?(\d{1,5}(?:\.\d{1,3})?)"?(?=[,\s}])', re.I)
_COMIX_JSON_TS_RE = re.compile(r'"(?:updated_at|created_at|published_at)"\s*:\s*(?:"([^"\\]{8,40})"|(\d{10,13}))', re.I)


def extract_title_parts(url):
    path = unquote(html_lib.unescape(urlparse(str(url or "")).path or ""))
    m = _TITLE_SEGMENT_RE.search(path)
    if not m:
        return "", ""
    return m.group(1), m.group(2).lower()


def normalize_chapter_num(raw_num):
    s = to_ascii_digits(raw_num).strip().replace("-", ".")
    if not s:
        return None
    if re.fullmatch(r"\d{1,5}(?:\.\d{1,3})?", s):
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return s
    return None


def parse_relative_age_seconds(text):
    s = to_ascii_digits(text).lower()
    best = None
    for m in _REL_AGE_RE.finditer(s):
        word = m.group(1)
        if word:
            val = 0 if "now" in word else (43200 if word == "today" else 86400)
        else:
            qty_raw = m.group(2)
            qty = 1 if qty_raw in ("a", "an") else int(qty_raw)
            unit = m.group(3).lower()
            if unit.startswith("mo"):
                mult = _UNIT_SECONDS["mo"]
            else:
                mult = _UNIT_SECONDS.get(unit[0], 0)
            if not mult:
                continue
            val = qty * mult
        if best is None or val < best:
            best = val
    return best


def _extract_dom_candidates(soup, base_url, title_id, series_title, json_locked):
    cands = []
    pos = 0
    for a in soup.find_all("a"):
        if is_in_excluded_section(a, soup):
            continue
        href = (a.get("href") or "").strip()
        if is_ignored_chapter_href(href, base_url, DOMAINS):
            continue
        dead = is_dead_href(href)
        decoded_href = unquote(html_lib.unescape(href))
        row_el = climb_chapter_row(a, soup)
        a_text = norm(a.get_text(" ", strip=True))
        row_text = norm(row_el.get_text(" ", strip=True))

        if SHORTCUT_LINK_TEXT_RE.match(a_text) or SHORTCUT_LINK_TEXT_RE.match(row_text):
            continue

        upload_id = 0
        num = None
        if not dead:
            pm = _CHAPTER_PATH_RE.search(urlparse(urljoin(base_url, decoded_href)).path)
            if not pm:
                continue
            seg_slug = pm.group(1).lower()
            if title_id and not (seg_slug == title_id or seg_slug.startswith(title_id + "-")):
                continue
            upload_id = int(pm.group(2))
            if pm.group(3):
                num = normalize_chapter_num(pm.group(3))
        if not num:
            matched = match_chapter_num(a_text) or match_chapter_num(row_text)
            num = normalize_chapter_num(matched) if matched else None
        if not num:
            continue
        if dead and not (a_text or row_text):
            continue

        num_val = float(num)
        row_html = str(row_el)
        a_cls = " ".join(str(c) for c in (a.get("class") or []))
        row_cls = " ".join(str(c) for c in (row_el.get("class") or []))
        is_disabled = bool(
            a.has_attr("disabled")
            or row_el.has_attr("disabled")
            or _DISABLED_CLASS_RE.search(a_cls)
            or _DISABLED_CLASS_RE.search(row_cls)
        )
        hard_paid = has_hard_paid_marker(href, row_html) or is_disabled or (num_val in json_locked)
        is_paid = hard_paid or looks_paid(
            row_html, series_title=series_title, series_url=base_url
        )
        age = parse_relative_age_seconds(row_text)
        sort_age = -age if age is not None else float("-inf")
        full_url = urljoin(base_url, href) if not dead else base_url
        cands.append((num_val, sort_age, upload_id, -pos, num, full_url, is_paid, hard_paid))
        pos += 1
    return cands


def _extract_embedded_candidates(raw_html, base_url, full_slug, title_id, json_locked):
    if not raw_html:
        return []
    parsed = urlparse(str(base_url or ""))
    origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else "https://comix.li"
    blob = deep_unescape(raw_html)
    cands = []
    pos = 0

    if title_id:
        for m in re.finditer(
            r"(/title/" + re.escape(title_id) + r"(?:-[^\"'\s<>\\/]*)?/(\d+)-(?:chapter|chap|ch)[-_]?(\d{1,5}(?:[.-]\d{1,3})?))",
            blob,
            re.I,
        ):
            rel_path, cid_str, raw_num = m.group(1), m.group(2), m.group(3)
            num = normalize_chapter_num(raw_num)
            if not num:
                continue
            num_val = float(num)
            is_locked = num_val in json_locked
            cands.append((num_val, float("-inf"), int(cid_str), -pos, num, urljoin(origin, rel_path), is_locked, is_locked))
            pos += 1
    if cands:
        return cands

    if full_slug and "chapter_id" in blob:
        import time

        now = time.time()
        for m in JSON_OBJ_RE.finditer(blob):
            obj = m.group(0)
            if not _COMIX_JSON_OBJ_HINT_RE.search(obj):
                continue
            id_m = _COMIX_JSON_ID_RE.search(obj)
            num_m = _COMIX_JSON_NUM_RE.search(obj)
            if not id_m or not num_m:
                continue
            num = normalize_chapter_num(num_m.group(1))
            if not num:
                continue
            num_val = float(num)
            cid = int(id_m.group(1))
            is_locked = bool(
                num_val in json_locked
                or JSON_LOCK_BOOL_RE.search(obj)
                or JSON_FREE_FALSE_RE.search(obj)
                or JSON_LOCK_PRICE_RE.search(obj)
            )
            if not is_locked:
                for um in JSON_UNLOCK_TS_RE.finditer(obj):
                    uts = _parse_timestamp(um.group(1), um.group(2))
                    if uts is not None and uts > now + 60:
                        is_locked = True
                        break
            ts_val = float("-inf")
            ts_m = _COMIX_JSON_TS_RE.search(obj)
            if ts_m:
                parsed_ts = _parse_timestamp(ts_m.group(1), ts_m.group(2))
                if parsed_ts is not None:
                    ts_val = parsed_ts
            ch_url = f"{origin}/title/{full_slug}/{cid}-chapter-{num}"
            cands.append((num_val, ts_val, cid, -pos, num, ch_url, is_locked, is_locked))
            pos += 1
    return cands


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    full_slug, title_id = extract_title_parts(base_url)
    soup = BeautifulSoup(norm(html), "html.parser")
    json_locked = extract_json_chapter_locks(html)

    cands = _extract_dom_candidates(soup, base_url, title_id, series_title, json_locked)
    if not cands:
        cands = _extract_embedded_candidates(html, base_url, full_slug, title_id, json_locked)
    if not cands:
        return None

    if free_only:
        free_cands = [c for c in cands if not c[6]]
        if free_cands:
            cands = free_cands
        elif all(c[7] for c in cands) or len(cands) <= 8:
            return {"_all_paid": True} if allow_status else None

    # Sort by highest chapter number, then newest upload time, then highest upload_id, then DOM order.
    best = max(cands, key=lambda c: (c[0], c[1], c[2], c[3]))
    return {"chapter": f"Chapter {best[4]}", "url": best[5]}


def extract_images(html, base_url):
    ts_imgs = extract_ts_reader_images(html)
    if len(ts_imgs) >= 2:
        return ts_imgs
    json_imgs = extract_embedded_page_urls(html)
    dom_imgs = extract_selector_images(html, base_url, READER_SELECTORS)
    return dom_imgs if len(dom_imgs) >= len(json_imgs) + 2 else (json_imgs or dom_imgs)


def build_chapter_url(base_url, ch_num):
    # Each Comix chapter upload carries a unique numeric upload_id (e.g. 12007497-chapter-22).
    return None
