"""Site adapter for GomuRaw (gomuraw.city -> gomuraw.space)."""
import html as html_lib
import json
import re
from urllib.parse import unquote, urljoin

from bs4 import BeautifulSoup

from .common import (
    BARE_NUM_RE,
    RAW_URL_NUM_RE,
    build_slug_chapter_url,
    climb_chapter_row,
    extract_embedded_page_urls,
    extract_json_chapter_locks,
    extract_selector_images,
    extract_ts_reader_images,
    finalize_candidates,
    has_hard_paid_marker,
    is_dead_href,
    is_ignored_chapter_href,
    looks_paid,
    match_chapter_num,
    norm,
    parse_modern_ssr_chapters,
    slug_variants_for_url,
    to_ascii_digits,
)

NAME = "gomuraw"
DOMAINS = ("gomuraw.",)
READER_SELECTORS = (
    "#readerarea",
    ".chapter-content",
    ".reading-content",
    ".read-content",
    ".comic-images",
    ".pages-list",
    ".chapter-images",
    ".reading-detail",
)
_SHORTCUT_TEXT_RE = re.compile(
    r"^(?:最初に読む|最初を読む|1話を読む|最新話を読む|最新を読む|read\s+first|read\s+latest|first\s+chapter|latest\s+chapter)$",
    re.I,
)


def _in_chap_head(el, stop_root):
    cur = el.parent
    while cur is not None and cur is not stop_root:
        cls = " ".join(str(c) for c in (cur.get("class") or [])).lower()
        if "chap-head" in cls or (cur.name or "").lower() in ("header", "footer", "nav", "aside"):
            return True
        cur = cur.parent
    return False


def _parse_chap_list(soup, base_url, variants, json_locked, series_title):
    containers = soup.select(".chap-area .chap-list") or soup.select(".chap-list")
    if not containers:
        return []
    by_num = {}
    for box in containers:
        for a in box.find_all("a"):
            if _in_chap_head(a, box):
                continue
            cls = " ".join(a.get("class") or []).lower()
            if "dload" in cls:
                continue
            href = (a.get("href") or "").strip()
            if is_ignored_chapter_href(href, base_url, DOMAINS):
                continue
            a_text = norm(a.get_text(" ", strip=True))
            if _SHORTCUT_TEXT_RE.match(a_text):
                continue

            dead = is_dead_href(href)
            decoded_href = unquote(html_lib.unescape(href))
            row_el = climb_chapter_row(a, box)
            row_text = norm(row_el.get_text(" ", strip=True))

            num = (
                match_chapter_num(a_text)
                or match_chapter_num(decoded_href)
                or match_chapter_num(row_text)
            )
            if not num:
                bm = BARE_NUM_RE.match(to_ascii_digits(a_text))
                if bm:
                    num = bm.group(1)
                elif not dead:
                    rm = RAW_URL_NUM_RE.search(decoded_href)
                    if rm:
                        num = rm.group(1)
            if not num:
                continue

            num_val = float(num)
            row_html = str(row_el)
            hard_paid = has_hard_paid_marker(href, row_html) or (num_val in json_locked)
            is_paid = hard_paid or looks_paid(
                row_html, series_title=series_title, series_url=base_url, extra_slugs=variants
            )
            full_url = urljoin(base_url, href) if not dead else base_url
            existing = by_num.get(num_val)
            if existing:
                existing[3] = existing[3] or is_paid
                existing[4] = existing[4] or hard_paid
                if existing[2] == base_url and full_url != base_url:
                    existing[2] = full_url
            else:
                by_num[num_val] = [num_val, num, full_url, is_paid, hard_paid]
    return [tuple(v) for v in by_num.values()]


def _iter_jsonld_nodes(obj):
    if isinstance(obj, list):
        for item in obj:
            yield from _iter_jsonld_nodes(item)
    elif isinstance(obj, dict):
        yield obj
        graph = obj.get("@graph")
        if graph:
            yield from _iter_jsonld_nodes(graph)


def _parse_jsonld_itemlist(soup, base_url, variants, json_locked, series_title):
    by_num = {}
    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        raw = (script.string or script.get_text() or "").strip()
        if not raw or "ItemList" not in raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        for node in _iter_jsonld_nodes(data):
            ntype = node.get("@type")
            is_item_list = ntype == "ItemList" or (isinstance(ntype, list) and "ItemList" in ntype)
            if not is_item_list:
                continue
            elements = node.get("itemListElement") or []
            if not isinstance(elements, list):
                continue
            for entry in elements:
                item_url = ""
                item_name = ""
                item_blob = ""
                if isinstance(entry, str):
                    item_url = entry.strip()
                elif isinstance(entry, dict):
                    inner = entry.get("item") if isinstance(entry.get("item"), dict) else {}
                    item_url = str(entry.get("url") or inner.get("url") or inner.get("@id") or "").strip()
                    item_name = norm(entry.get("name") or inner.get("name") or "").strip()
                    item_blob = json.dumps(entry, ensure_ascii=False)
                if not item_url or is_ignored_chapter_href(item_url, base_url, DOMAINS):
                    continue
                decoded_u = unquote(html_lib.unescape(item_url))
                num = match_chapter_num(decoded_u) or match_chapter_num(item_name)
                if not num:
                    rm = RAW_URL_NUM_RE.search(decoded_u)
                    if rm:
                        num = rm.group(1)
                if not num:
                    continue
                num_val = float(num)
                hard_paid = num_val in json_locked
                is_paid = hard_paid or (
                    bool(item_blob)
                    and looks_paid(item_blob, series_title=series_title, series_url=base_url, extra_slugs=variants)
                )
                full_url = urljoin(base_url, item_url)
                existing = by_num.get(num_val)
                if existing:
                    existing[3] = existing[3] or is_paid
                    existing[4] = existing[4] or hard_paid
                else:
                    by_num[num_val] = [num_val, num, full_url, is_paid, hard_paid]
    return [tuple(v) for v in by_num.values()]


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    soup = BeautifulSoup(norm(html), "html.parser")
    variants = slug_variants_for_url(base_url)
    json_locked = extract_json_chapter_locks(html)

    cands = _parse_chap_list(soup, base_url, variants, json_locked, series_title)
    if cands:
        return finalize_candidates(cands, free_only=free_only, allow_status=allow_status)

    ld_cands = _parse_jsonld_itemlist(soup, base_url, variants, json_locked, series_title)
    if ld_cands:
        return finalize_candidates(ld_cands, free_only=free_only, allow_status=allow_status)

    return parse_modern_ssr_chapters(
        html,
        base_url,
        slug_variants=variants,
        free_only=free_only,
        series_title=series_title,
        allow_status=allow_status,
        allowed_host_tokens=DOMAINS,
        container_selectors=(".chap-list", ".chap-area", "#chapterlist", ".list-chapters"),
        chapter_path_tokens=("/chapter-", "chapter-"),
    )


def extract_images(html, base_url):
    ts_imgs = extract_ts_reader_images(html)
    if len(ts_imgs) >= 2:
        return ts_imgs
    json_imgs = extract_embedded_page_urls(html)
    dom_imgs = extract_selector_images(html, base_url, READER_SELECTORS)
    return dom_imgs if len(dom_imgs) >= len(json_imgs) + 2 else (json_imgs or dom_imgs)


def build_chapter_url(base_url, ch_num):
    return build_slug_chapter_url(base_url, ch_num, sep="-")
