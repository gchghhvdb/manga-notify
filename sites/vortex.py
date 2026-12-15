"""Site adapter for Vortex Scans (vortexscans.org) using Iken API + SSR fallback."""
from urllib.parse import quote, unquote, urlparse

from .common import (
    build_slug_chapter_url,
    extract_embedded_page_urls,
    extract_selector_images,
    match_chapter_num,
    parse_modern_ssr_chapters,
    slug_variants_for_url,
)

NAME = "vortex"
DOMAINS = ("vortexscans.",)
READER_SELECTORS = ("#readerarea", ".chapter-content", ".reading-content")


def _api_and_site_bases(url):
    parsed = urlparse(str(url or "").strip())
    scheme = parsed.scheme if parsed.scheme in ("http", "https") else "https"
    raw_host = (parsed.netloc or "").strip().lower()
    if not raw_host:
        return None, None
    bare_host = raw_host[4:] if raw_host.startswith("www.") else raw_host
    api_host = bare_host if bare_host.startswith("api.") else f"api.{bare_host}"
    return f"{scheme}://{api_host}", f"{scheme}://{raw_host}"


def _extract_series_slugs(url):
    parsed = urlparse(str(url or "").strip())
    segs = [unquote(s).strip() for s in (parsed.path or "").split("/") if s.strip()]
    if not segs:
        return []
    primary = segs[1] if (len(segs) >= 2 and segs[0].lower() in ("series", "manga", "comic", "comics")) else segs[-1]
    if not primary:
        return []
    out = [primary]
    # Handles apostrophes in Vortex slugs (e.g. a-demon's-life-from-birth vs stripped).
    no_apos = primary.replace("'", "").replace("’", "").replace("‘", "")
    if no_apos and no_apos != primary:
        out.append(no_apos)
    return out


def _is_truthy_flag(val):
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    if isinstance(val, str):
        return val.strip().lower() in ("true", "1", "yes")
    return False


def _parse_price(val):
    if val is None or isinstance(val, bool):
        return 0.0
    try:
        return float(str(val).strip())
    except (TypeError, ValueError):
        return 0.0


def _is_chapter_locked(ch):
    """Mirrors Mihon Iken Dto.kt: isLocked || isTimeLocked || (!chapterPurchased && price != 0)."""
    if not isinstance(ch, dict):
        return True
    if _is_truthy_flag(ch.get("isLocked")) or _is_truthy_flag(ch.get("locked")):
        return True
    if _is_truthy_flag(ch.get("isTimeLocked")) or _is_truthy_flag(ch.get("is_time_locked")):
        return True
    if _is_truthy_flag(ch.get("isLockedByCoins")) or _is_truthy_flag(ch.get("isPermanentlyLocked")):
        return True
    if _is_truthy_flag(ch.get("isPaid")) or _is_truthy_flag(ch.get("is_paid")):
        return True
    purchased = _is_truthy_flag(ch.get("chapterPurchased"))
    if (not purchased) and _parse_price(ch.get("price")) > 0:
        return True
    return False


def _format_chapter_num(raw_num, fallback_text=""):
    if raw_num is not None and not isinstance(raw_num, bool):
        s = str(raw_num).strip()
        if s:
            try:
                fval = float(s)
                num_str = str(int(fval)) if fval.is_integer() else f"{fval:g}"
                return fval, num_str
            except (TypeError, ValueError):
                pass
    matched = match_chapter_num(fallback_text)
    if matched:
        try:
            fval = float(matched)
            num_str = str(int(fval)) if fval.is_integer() else matched
            return fval, num_str
        except (TypeError, ValueError):
            pass
    return None, None


def _api_get_json(api_url, site_base, requests_mod=None, timeout=30):
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
        "Origin": site_base,
        "Referer": f"{site_base}/",
    }

    try:
        from curl_cffi import requests as creq
    except Exception:
        creq = None

    if creq is not None:
        for fp in ("chrome124", "chrome131"):
            try:
                r = creq.get(api_url, headers=headers, impersonate=fp, timeout=timeout)
            except Exception:
                continue
            if r.status_code in (403, 429, 503):
                continue
            if r.status_code != 200:
                return None
            try:
                payload = r.json()
                if isinstance(payload, dict):
                    return payload
            except Exception:
                return None
        return None

    if requests_mod is None:
        return None
    try:
        r = requests_mod.get(api_url, headers=headers, timeout=timeout)
        if r.status_code != 200:
            return None
        payload = r.json()
        return payload if isinstance(payload, dict) else None
    except Exception:
        return None


def fetch_latest(series, requests_mod=None, timeout=30):
    """Fetch latest chapter via Vortex Scans / Iken JSON API (exact Mihon Iken.kt flow)."""
    series_url = str((series or {}).get("url") or "").strip()
    api_base, site_base = _api_and_site_bases(series_url)
    slugs = _extract_series_slugs(series_url)
    if not api_base or not site_base or not slugs:
        return None

    data = None
    matched_slug = slugs[0]
    for cand_slug in slugs:
        post_url = f"{api_base}/api/post?postSlug={quote(cand_slug, safe='')}"
        res = _api_get_json(post_url, site_base, requests_mod=requests_mod, timeout=timeout)
        if isinstance(res, dict) and isinstance(res.get("post"), dict):
            data = res
            matched_slug = cand_slug
            break

    if not isinstance(data, dict):
        return None

    post = data.get("post")
    if not isinstance(post, dict):
        return None

    if _is_truthy_flag(post.get("isNovel")) or str(post.get("seriesType") or "").strip().lower() == "novel":
        return None

    post_id = post.get("id")
    series_slug = str(post.get("slug") or matched_slug).strip() or matched_slug
    chapters = post.get("chapters")
    if not isinstance(chapters, list):
        chapters = []

    total_count = data.get("totalChapterCount")
    need_chapters_api = (
        post_id is not None
        and (
            len(chapters) == 0
            or (isinstance(total_count, int) and total_count > len(chapters))
        )
    )
    if need_chapters_api:
        ch_url_api = f"{api_base}/api/chapters?postId={quote(str(post_id), safe='')}"
        ch_data = _api_get_json(ch_url_api, site_base, requests_mod=requests_mod, timeout=timeout)
        if isinstance(ch_data, dict):
            ch_post = ch_data.get("post")
            extra = ch_post.get("chapters") if isinstance(ch_post, dict) else ch_data.get("chapters")
            if isinstance(extra, list) and len(extra) > len(chapters):
                chapters = extra

    if not chapters:
        return None

    free_only = bool((series or {}).get("free_only", True))
    valid_total = 0
    best = None

    for pos, ch in enumerate(chapters):
        if not isinstance(ch, dict):
            continue
        ch_slug = str(ch.get("slug") or "").strip()
        num_val, num_str = _format_chapter_num(
            ch.get("number"),
            fallback_text=f"{ch_slug} {ch.get('title') or ''}",
        )
        if num_val is None or not num_str:
            continue

        valid_total += 1
        if free_only and _is_chapter_locked(ch):
            continue

        manga_post = ch.get("mangaPost") if isinstance(ch.get("mangaPost"), dict) else {}
        final_series_slug = str(manga_post.get("slug") or series_slug).strip() or series_slug
        if ch_slug:
            ch_url = f"{site_base}/series/{final_series_slug}/{ch_slug}"
        else:
            ch_url = build_chapter_url(series_url, num_str) or series_url

        res_obj = {
            "chapter": f"Chapter {num_str}",
            "url": ch_url,
            "_api_verified": True,
        }
        if ch.get("id") is not None:
            res_obj["_chapter_id"] = ch.get("id")

        sort_key = (num_val, -pos)
        if best is None or sort_key > best[0]:
            best = (sort_key, res_obj)

    if best is not None:
        return best[1]
    if free_only and valid_total > 0:
        return {"_all_paid": True}
    return None


def verify_chapter_free(url, chapter_id=None, requests_mod=None, timeout=25):
    """API-level pre-broadcast check using /api/chapter?chapterId=... (Iken.kt getPageList)."""
    if chapter_id is None:
        return "unknown"
    api_base, site_base = _api_and_site_bases(url)
    if not api_base or not site_base:
        return "unknown"
    ep = f"{api_base}/api/chapter?chapterId={quote(str(chapter_id), safe='')}"
    data = _api_get_json(ep, site_base, requests_mod=requests_mod, timeout=timeout)
    if not isinstance(data, dict):
        return "unknown"
    ch = data.get("chapter")
    if not isinstance(ch, dict):
        return "unknown"
    if (
        _is_truthy_flag(ch.get("isLockedByCoins"))
        or _is_truthy_flag(ch.get("isPermanentlyLocked"))
        or _is_truthy_flag(ch.get("isLocked"))
        or _is_truthy_flag(ch.get("isTimeLocked"))
    ):
        return "locked"
    images = ch.get("images")
    if isinstance(images, list) and len(images) > 0:
        return "free"
    return "unknown"


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    # Handles apostrophes in slugs (e.g. a-demon's-life-from-birth vs %27 / stripped).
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
