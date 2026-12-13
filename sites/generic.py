"""Generic fallback adapter for sites without a dedicated file in sites/."""
import re

from .common import (
    extract_embedded_page_urls,
    extract_selector_images,
    parse_modern_ssr_chapters,
)

NAME = "generic"
DOMAINS = ()
READER_SELECTORS = (
    "#readerarea",
    ".reading-content",
    ".chapter-content",
    ".read-content",
    ".container-chapter-reader",
    ".vung-doc",
    ".page-break",
)


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    return parse_modern_ssr_chapters(
        html,
        base_url,
        free_only=free_only,
        series_title=series_title,
        allow_status=allow_status,
        chapter_path_tokens=("chapter", "chap", "episode"),
    )


def extract_images(html, base_url):
    json_imgs = extract_embedded_page_urls(html)
    dom_imgs = extract_selector_images(html, base_url, READER_SELECTORS)
    return dom_imgs if len(dom_imgs) >= len(json_imgs) + 2 else (json_imgs or dom_imgs)


def build_chapter_url(base_url, ch_num):
    base_str = str(base_url or "")
    clean_num = str(ch_num).strip()
    if not base_str or not clean_num:
        return None
    matches = list(re.finditer(r"(?<![a-z0-9])(chapter|ch|ep)([-_/])(\d+(?:[.-]\d+)?)", base_str, re.I))
    if matches:
        last = matches[-1]
        return f"{base_str[:last.start()]}{last.group(1)}{last.group(2)}{clean_num}{base_str[last.end():]}"
    if re.search(r"/(\d+(?:[.-]\d+)?)(/?)(?=$|[?#])", base_str):
        return re.sub(
            r"/(\d+(?:[.-]\d+)?)(/?)(?=$|[?#])",
            lambda m: f"/{clean_num}{m.group(2)}",
            base_str,
            count=1,
        )
    return None
