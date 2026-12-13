"""Site adapter for Lua Comic (luacomic.org — Next.js / Iken CMS).

Lua Comic marks free rows explicitly with "Free" and locked rows with a coin-stack icon
plus a bare integer price (e.g. "100") without the word "coins", so both bare-coin price
detection and sibling "Free"-badge contrast are enabled here.
"""
from .common import (
    build_slug_chapter_url,
    extract_embedded_page_urls,
    extract_selector_images,
    parse_modern_ssr_chapters,
    slug_variants_for_url,
)

NAME = "luacomic"
DOMAINS = ("luacomic.",)
READER_SELECTORS = ("#readerarea", ".chapter-content", ".reading-content")
BROWSER_WAITS_MS = (5000, 6000, 7000, 8000, 8000, 8000, 12000)
BROWSER_CHALLENGE_RELOAD_STEP = 5
BROWSER_EMPTY_RELOAD_STEP = 4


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
