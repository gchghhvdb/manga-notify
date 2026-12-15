"""Site adapter for Temple Toons / Temple Comic (templetoons.com / templecomic.com) using Mihon DOM rules."""
import re
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup

from .common import (
    BARE_NUM_RE,
    build_slug_chapter_url,
    dedupe_keep_order,
    extract_embedded_page_urls,
    extract_json_chapter_locks,
    extract_selector_images,
    finalize_candidates,
    has_hard_paid_marker,
    is_bad_image_url,
    is_dead_href,
    is_ignored_chapter_href,
    LAZY_IMG_ATTRS,
    looks_paid,
    match_chapter_num,
    norm,
    parse_modern_ssr_chapters,
    slug_variants_for_url,
    to_ascii_digits,
)

NAME = "templetoons"
DOMAINS = ("templetoons.", "templecomic.")
READER_SELECTORS = ("#readerarea", ".chapter-content", ".reading-content", "main")

# Mirrors Mihon SitePages.kt (~30s check wait for Cloudflare / site verification before reload).
BROWSER_WAITS_MS = (5000, 5000, 5000, 5000, 5000, 6000, 6000)
BROWSER_CHALLENGE_RELOAD_STEP = 5
BROWSER_EMPTY_RELOAD_STEP = 4

_CHAPTER_LINK_ID_RE = re.compile(r"^chapter-link-", re.I)


def _has_exact_premium_span(row):
    """Mirrors Mihon TempleScan.kt: row.selectFirst("span:matchesOwn(^Premium$)") != null."""
    for sp in row.find_all("span"):
        contents = getattr(sp, "contents", None)
        if contents is not None:
            own_text = "".join(str(ch) for ch in contents if isinstance(ch, str)).strip()
            if own_text.lower() == "premium":
                return True
        if norm(sp.get_text(" ", strip=True)).lower() == "premium":
            return True
    return False


def _extract_row_chapter_num(row, href):
    label_spans = []
    for sp in row.find_all("span"):
        if sp.find("time") is not None:
            continue
        txt = norm(sp.get_text(" ", strip=True))
        if not txt or txt.lower() == "premium":
            continue
        label_spans.append(txt)

    for txt in label_spans:
        num = match_chapter_num(txt)
        if num:
            return num

    if label_spans:
        bm = BARE_NUM_RE.match(to_ascii_digits(label_spans[0]))
        if bm:
            return bm.group(1)

    row_text = norm(row.get_text(" ", strip=True))
    return match_chapter_num(row_text) or match_chapter_num(unquote(href))


def _parse_mihon_chapter_links(html, base_url, free_only=True, series_title="", allow_status=False):
    """Exact Mihon TempleScan.kt selector: a[id^=chapter-link-] + exact Premium badge detection."""
    soup = BeautifulSoup(norm(html), "html.parser")
    rows = [
        a for a in soup.find_all("a")
        if _CHAPTER_LINK_ID_RE.match(str(a.get("id") or "").strip())
    ]
    if not rows:
        return None

    variants = slug_variants_for_url(base_url)
    json_locked = extract_json_chapter_locks(html)
    cands = []

    for row in rows:
        href = (row.get("href") or "").strip()
        if is_ignored_chapter_href(href, base_url, DOMAINS):
            continue

        num = _extract_row_chapter_num(row, href)
        if not num:
            continue

        try:
            num_val = float(num)
        except (TypeError, ValueError):
            continue

        row_html = str(row)
        premium_badge = _has_exact_premium_span(row)
        hard_paid = premium_badge or has_hard_paid_marker(href, row_html) or (num_val in json_locked)
        paid = hard_paid or looks_paid(
            row_html,
            series_title=series_title,
            series_url=base_url,
            extra_slugs=variants,
        )

        full_url = urljoin(base_url, href) if not is_dead_href(href) else base_url
        cands.append((num_val, num, full_url, paid, hard_paid))

    return finalize_candidates(cands, free_only=free_only, allow_status=allow_status)


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    if "/challenge" in (urlparse(str(base_url or "")).path or "").lower():
        return None

    mihon_res = _parse_mihon_chapter_links(
        html,
        base_url,
        free_only=free_only,
        series_title=series_title,
        allow_status=allow_status,
    )
    if mihon_res is not None:
        return mihon_res

    variants = slug_variants_for_url(base_url)
    return parse_modern_ssr_chapters(
        html,
        base_url,
        slug_variants=variants,
        free_only=free_only,
        series_title=series_title,
        allow_status=allow_status,
        allowed_host_tokens=DOMAINS,
        chapter_path_tokens=("/chapter-", "chapter-", "/comic/"),
    )


def _extract_media_subdomain_images(html, base_url):
    """Fallback matching Mihon TempleScan.kt: reader page images hosted on .<siteHost>."""
    parsed_base = urlparse(str(base_url or ""))
    base_host = (parsed_base.netloc or "").lower()
    if base_host.startswith("www."):
        base_host = base_host[4:]
    if not base_host:
        return []
    media_suffix = f".{base_host}"

    soup = BeautifulSoup(str(html or ""), "html.parser")
    for tag in soup.find_all(["header", "footer", "nav", "aside", "script", "style"]):
        tag.decompose()

    found = []
    for img in soup.find_all("img"):
        if img.find_parent("a"):
            continue
        for attr in LAZY_IMG_ATTRS:
            raw = (img.get(attr) or "").strip()
            if not raw or raw.startswith("data:"):
                continue
            full = urljoin(base_url, raw)
            img_host = (urlparse(full).netloc or "").lower()
            if full.startswith("http") and img_host.endswith(media_suffix) and not is_bad_image_url(full):
                found.append(full)
                break
    return dedupe_keep_order(found)


def extract_images(html, base_url):
    json_imgs = extract_embedded_page_urls(html)
    dom_imgs = extract_selector_images(html, base_url, READER_SELECTORS)
    best = dom_imgs if len(dom_imgs) >= len(json_imgs) + 2 else (json_imgs or dom_imgs)
    if len(best) >= 2:
        return best
    media_imgs = _extract_media_subdomain_images(html, base_url)
    return media_imgs if len(media_imgs) > len(best) else best


def build_chapter_url(base_url, ch_num):
    return build_slug_chapter_url(base_url, ch_num, sep="-")
