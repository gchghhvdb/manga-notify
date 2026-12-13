"""Site adapter for Naver Webtoon (comic.naver.com / m.comic.naver.com)."""
import re

from .common import (
    dedupe_keep_order,
    extract_selector_images,
    is_bad_image_url,
)

NAME = "naver"
DOMAINS = ("naver.com",)
READER_SELECTORS = ("#toonLayer", ".toon_view_lst", ".wt_viewer")
_PSTATIC_IMG_RE = re.compile(
    r"https?://image-comic\.pstatic\.net/webtoon/\d+/\d+/[^\"'\s<>\\]+\.(?:jpe?g|png|webp)(?:\?[^\"'\s<>\\]*)?",
    re.I,
)


def fetch_latest(series, requests_mod, timeout=30):
    m = re.search(r"titleId=(\d+)", str(series.get("url") or ""))
    if not m:
        return None
    title_id = m.group(1)
    r = requests_mod.get(
        f"https://comic.naver.com/api/article/list?titleId={title_id}&page=1",
        headers={"Accept": "application/json", "Accept-Language": "ko,en;q=0.9"},
        timeout=timeout,
    )
    if r.status_code != 200:
        return None
    try:
        payload = r.json()
    except ValueError:
        return None
    articles = payload.get("articleList", []) if isinstance(payload, dict) else []
    if not isinstance(articles, list) or not articles:
        return None
    free_only = series.get("free_only", True)
    valid_total = 0
    best = None
    for pos, article in enumerate(articles):
        if not isinstance(article, dict):
            continue
        no = article.get("no")
        if no is None:
            continue
        valid_total += 1
        if free_only and article.get("charge", True):
            continue
        try:
            sort_key = (1, float(no), -pos)
        except (TypeError, ValueError):
            sort_key = (0, 0.0, -pos)
        ch_url = f"https://m.comic.naver.com/webtoon/detail?titleId={title_id}&no={no}"
        cand = (sort_key, {"chapter": f"Chapter {no}", "url": ch_url})
        if best is None or cand[0] > best[0]:
            best = cand
    if best is not None:
        return best[1]
    if free_only and valid_total > 0:
        return {"_all_paid": True}
    return None


def extract_images(html, base_url):
    dom_imgs = extract_selector_images(html, base_url, READER_SELECTORS)
    script_imgs = dedupe_keep_order([
        u.replace(r"\/", "/")
        for u in _PSTATIC_IMG_RE.findall(str(html or "").replace(r"\/", "/"))
        if not is_bad_image_url(u)
    ])
    return script_imgs if len(script_imgs) >= len(dom_imgs) + 2 else (dom_imgs or script_imgs)


def build_chapter_url(base_url, ch_num):
    base_str = str(base_url or "")
    clean_num = str(ch_num).strip()
    if not base_str or not clean_num:
        return None
    if re.search(r"([?&]no=)(\d+)", base_str, re.I):
        return re.sub(
            r"([?&]no=)(\d+)",
            lambda m: f"{m.group(1)}{clean_num}",
            base_str,
            count=1,
            flags=re.I,
        )
    return None
