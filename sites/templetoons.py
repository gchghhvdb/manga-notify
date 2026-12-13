"""Site adapter for Temple Toons / Temple Comic (templetoons.com -> templecomic.com)."""
from urllib.parse import urlparse

from .common import (
    build_slug_chapter_url,
    extract_embedded_page_urls,
    extract_selector_images,
    parse_modern_ssr_chapters,
    slug_variants_for_url,
)

NAME = "templetoons"
DOMAINS = ("templetoons.", "templecomic.")
READER_SELECTORS = ("#readerarea", ".chapter-content", ".reading-content")


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    if "/challenge" in (urlparse(str(base_url or "")).path or "").lower():
        return None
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
    )


def extract_images(html, base_url):
    json_imgs = extract_embedded_page_urls(html)
    dom_imgs = extract_selector_images(html, base_url, READER_SELECTORS)
    return dom_imgs if len(dom_imgs) >= len(json_imgs) + 2 else (json_imgs or dom_imgs)


def build_chapter_url(base_url, ch_num):
    return build_slug_chapter_url(base_url, ch_num, sep="-")
