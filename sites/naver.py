"""Site adapter for Naver Comic / Naver Webtoon (comic.naver.com / m.comic.naver.com).

Implements Mihon's NaverComic.kt protocol with accurate subtitle chapter numbering:
  - Supports webtoon, bestChallenge, and challenge URL types (`mType`).
  - Fetches free episode lists from `https://comic.naver.com/api/article/list?titleId=...&page=1`.
  - Extracts real chapter numbers from Korean/English `subtitle` strings (e.g. `205` from
    `205hwa : ...`) instead of blindly using the sequential `no` index, and assigns decimal
    increments (`205.1`, `205.2`, ...) to unnumbered afterwords/bonuses/side-stories.
  - Fetches page images directly via `fetch_images` using Mihon's exact desktop (`.wt_viewer img`)
    and mobile (`.toon_view_lst img.toon_image`) selectors with regex fallback.
"""
import html as _html_mod
import re
from urllib.parse import parse_qs, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup

from .common import (
    dedupe_keep_order,
    extract_selector_images,
    is_bad_image_url,
)

NAME = "naver"
DOMAINS = ("naver.com",)
READER_SELECTORS = (".wt_viewer", "#toonLayer", ".toon_view_lst")

_DESKTOP_ORIGIN = "https://comic.naver.com"
_MOBILE_ORIGIN = "https://m.comic.naver.com"
_VALID_MTYPES = {"webtoon", "bestChallenge", "challenge"}

_PSTATIC_IMG_RE = re.compile(
    r"https?://image-comic\.pstatic\.net/webtoon/\d+/\d+/[^\"'\s<>\\]+\.(?:jpe?g|png|webp)(?:\?[^\"'\s<>\\]*)?",
    re.I,
)
_NOISE_IMG_TOKENS = (
    "inst_thumbnail",
    "title_",
    "/bg_",
    "bg_transparency",
    "mobile_banner",
    "loading",
)
_LOCKED_HOST_RE = re.compile(r"(?:nid\.naver\.com|/nidlogin|/login)", re.I)

# Korean/English season, bonus/afterword, and chapter number patterns (strictly ASCII via \u escapes)
_SEASON_RE = re.compile(
    "(?:\uc2dc\uc98c|season|saison|part|vol(?:ume)?)\\s*\\.?\\s*(\\d+)"
    "|(\\d+)\\s*(?:\ubd80|\uae30)",
    re.I,
)
_BONUS_RE = re.compile(
    "(?:\uc678\uc804|\ud2b9\ubcc4|\ubc88\uc678|\ud6c4\uae30|\uacf5\uc9c0|"
    "\uc5d0\ud544\ub85c\uadf8|\ud504\ub864\ub85c\uadf8|\ud2b9\uc9d1|"
    "\uc2a4\ud398\uc15c|\ud734\uc7ac|\\b(?:mini|bonus|special|extra|epilogue|prologue|afterword|notice|hiatus)\\b)",
    re.I,
)
_KO_CHAPTER_RE = re.compile(
    "(?:\uc81c\\s*)?(\\d{1,5}(?:\\.\\d+)?)\\s*(?:\ud654|\u8a71)",
    re.I,
)
_EN_CHAPTER_RE = re.compile(
    r"(?<![a-z0-9])(?:chapter|chap|ch|episode|ep)\s*\.?\s*(\d{1,5}(?:\.\d+)?)",
    re.I,
)
_LEADING_NUM_RE = re.compile(r"^\s*(?:#|no\.?\s*)?(\d{1,5}(?:\.\d+)?)(?=\s*(?:[:.\-\)]|\s|$))", re.I)


def _detect_mtype(url):
    p = urlparse(str(url or "").strip())
    segs = [s for s in (p.path or "").split("/") if s]
    if segs:
        first = segs[0]
        for mt in _VALID_MTYPES:
            if first.lower() == mt.lower():
                return mt
    return "webtoon"


def _extract_title_id(url):
    raw = str(url or "").strip()
    qs = parse_qs(urlparse(raw).query or "")
    for key in ("titleId", "title_no", "titleNo"):
        vals = qs.get(key)
        if vals and vals[0].strip().isdigit():
            return vals[0].strip()
    m = re.search(r"titleId=(\d+)", raw, re.I)
    return m.group(1) if m else ""


def _parse_subtitle_number(subtitle):
    """Extracts (chapter_float_or_None, season_int) from a Naver episode subtitle."""
    raw = _html_mod.unescape(str(subtitle or "")).strip()
    if not raw:
        return None, 1

    season_num = 1
    sm = _SEASON_RE.search(raw)
    if sm:
        s_tok = sm.group(1) or sm.group(2)
        if s_tok:
            try:
                season_num = int(s_tok)
            except ValueError:
                season_num = 1

    # Find an explicit chapter number (Korean N-hwa or English Ep./Ch. N)
    m = _KO_CHAPTER_RE.search(raw) or _EN_CHAPTER_RE.search(raw)
    if m is None:
        # Remove leading season prefix before checking bare leading number like "205. Title"
        stripped = _SEASON_RE.sub(" ", raw, count=1).strip() if sm else raw
        m = _LEADING_NUM_RE.search(stripped)
        if m is not None:
            if _BONUS_RE.search(raw):
                return None, season_num
            try:
                return float(m.group(1)), season_num
            except ValueError:
                return None, season_num
        return None, season_num

    # If a bonus/side-story/afterword keyword appears BEFORE the chapter number
    # (e.g. "waejeon 1-hwa", "special ep 1"), treat as unnumbered bonus so it won't reset numbering.
    prefix_before_num = raw[: m.start()]
    if _BONUS_RE.search(prefix_before_num):
        return None, season_num

    try:
        return float(m.group(1)), season_num
    except ValueError:
        return None, season_num


def _format_chapter_num(val):
    rounded = round(float(val) * 100.0) / 100.0
    if rounded.is_integer():
        return str(int(rounded))
    return f"{rounded:.2f}".rstrip("0").rstrip(".")


def _assign_chapter_numbers(ordered_articles):
    """Assigns monotonic chapter numbers across oldest->newest free articles on page 1."""
    parsed = []
    recognized = 0
    for item in ordered_articles:
        ch_num, season_num = _parse_subtitle_number(item.get("subtitle") or "")
        if ch_num is not None:
            recognized += 1
        parsed.append({"art": item, "ch": ch_num, "season": season_num})

    if recognized == 0:
        # Webtoon uses purely descriptive titles with no chapter numbers -> fall back to `no`
        for entry in parsed:
            entry["ch"] = float(entry["art"]["_no_int"])
        return parsed

    max_ch = 0.0
    cur_season = 1
    season_offset = 0.0
    bonus_step = 0

    for i, entry in enumerate(parsed):
        if entry["ch"] is not None:
            orig_num = entry["ch"]
            if entry["season"] > cur_season:
                cur_season = entry["season"]
                if orig_num <= max_ch:
                    season_offset = max_ch
            val = season_offset + orig_num
            entry["ch"] = val
            if val > max_ch:
                max_ch = val
            bonus_step = 0
        else:
            if i == 0:
                entry["ch"] = 0.1
            else:
                bonus_step += 1
                base_ch = max_ch if max_ch > 0 else float(parsed[i - 1]["ch"] or 0.0)
                if bonus_step <= 9:
                    entry["ch"] = round((base_ch + 0.1 * bonus_step) * 100.0) / 100.0
                else:
                    prev_val = float(parsed[i - 1]["ch"] or base_ch)
                    entry["ch"] = round((prev_val + 0.01) * 100.0) / 100.0

    return parsed


def fetch_latest(series, requests_mod=None, timeout=30):
    raw_url = str((series or {}).get("url") or "").strip()
    title_id = _extract_title_id(raw_url)
    if not title_id:
        return None
    mtype = _detect_mtype(raw_url)

    req_mod = requests_mod
    if req_mod is None:
        import requests as req_mod

    r = req_mod.get(
        f"{_DESKTOP_ORIGIN}/api/article/list?titleId={title_id}&page=1",
        headers={
            "Accept": "application/json",
            "Accept-Language": "ko,en;q=0.9",
            "Referer": f"{_DESKTOP_ORIGIN}/{mtype}/list?titleId={title_id}",
        },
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

    free_only = bool((series or {}).get("free_only", True))
    valid_total = 0
    eligible = []

    for pos, article in enumerate(articles):
        if not isinstance(article, dict):
            continue
        no = article.get("no")
        if no is None:
            continue
        try:
            no_int = int(no)
        except (TypeError, ValueError):
            continue
        valid_total += 1
        if free_only and article.get("charge", False):
            continue
        art_copy = dict(article)
        art_copy["_no_int"] = no_int
        art_copy["_pos"] = pos
        eligible.append(art_copy)

    if not eligible:
        if free_only and valid_total > 0:
            return {"_all_paid": True}
        return None

    # Sort oldest -> newest by Naver episode `no` before computing chapter numbers
    eligible.sort(key=lambda a: (a["_no_int"], -a["_pos"]))
    numbered = _assign_chapter_numbers(eligible)
    latest = numbered[-1]
    latest_no = latest["art"]["_no_int"]
    ch_str = _format_chapter_num(latest["ch"])
    ch_url = f"{_MOBILE_ORIGIN}/{mtype}/detail?titleId={title_id}&no={latest_no}"
    return {
        "chapter": f"Chapter {ch_str}",
        "url": ch_url,
        "_api_verified": True,
    }


def _clean_naver_img_url(raw_val, base_url):
    val = str(raw_val or "").strip()
    if not val or val.startswith("data:"):
        return ""
    if val.startswith("//"):
        val = "https:" + val
    full = urljoin(base_url or _DESKTOP_ORIGIN, val)
    if not full.startswith("http"):
        return ""
    low = full.lower()
    if is_bad_image_url(full):
        return ""
    if any(tok in low for tok in _NOISE_IMG_TOKENS):
        return ""
    return full


def extract_images(html, base_url):
    """Exact port of Mihon NaverComic.kt `getPageList` selectors + pstatic regex fallback."""
    soup = BeautifulSoup(str(html or ""), "html.parser")
    urls = []

    # 1. Desktop selector from NaverComic.kt: `.wt_viewer img`
    for img in soup.select(".wt_viewer img"):
        full = _clean_naver_img_url(img.get("src") or img.get("data-src"), base_url)
        if full:
            urls.append(full)
    urls = dedupe_keep_order(urls)
    if len(urls) >= 2:
        return urls

    # 2. Mobile selector from NaverComic.kt: `.toon_view_lst img.toon_image`
    mob_urls = []
    for img in soup.select(".toon_view_lst img.toon_image"):
        full = _clean_naver_img_url(img.get("data-src") or img.get("src"), base_url)
        if full:
            mob_urls.append(full)
    mob_urls = dedupe_keep_order(mob_urls)
    if len(mob_urls) >= 2:
        return mob_urls

    # 3. Broader container fallback + pstatic regex
    dom_imgs = extract_selector_images(html, base_url, READER_SELECTORS)
    script_imgs = dedupe_keep_order([
        u.replace(r"\/", "/")
        for u in _PSTATIC_IMG_RE.findall(str(html or "").replace(r"\/", "/"))
        if not is_bad_image_url(u) and not any(tok in u.lower() for tok in _NOISE_IMG_TOKENS)
    ])
    return script_imgs if len(script_imgs) >= len(dom_imgs) + 2 else (dom_imgs or script_imgs)


def _swap_desktop_mobile(url):
    p = urlparse(str(url or "").strip())
    host = p.netloc.lower()
    if host == "m.comic.naver.com":
        return urlunparse(p._replace(scheme="https", netloc="comic.naver.com"))
    if host == "comic.naver.com":
        return urlunparse(p._replace(scheme="https", netloc="m.comic.naver.com"))
    return ""


def fetch_images(ch_url, requests_mod=None, timeout=30):
    """Fetches Naver episode page (trying desktop + mobile variants) and extracts ordered image URLs."""
    raw = str(ch_url or "").strip()
    if not raw.startswith("http"):
        return []

    alt = _swap_desktop_mobile(raw)
    # Prefer desktop first (matches Mihon NaverComic.kt), then mobile fallback
    candidates = [alt, raw] if "m.comic.naver.com" in raw.lower() and alt else ([raw, alt] if alt else [raw])

    try:
        from curl_cffi import requests as creq
    except Exception:
        creq = None

    req_mod = requests_mod
    if req_mod is None:
        import requests as req_mod

    for target in candidates:
        p = urlparse(target)
        ref = f"{p.scheme}://{p.netloc}/"
        headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
            "Referer": ref,
        }
        r = None
        if creq is not None:
            try:
                r = creq.get(target, headers=headers, impersonate="chrome124", timeout=timeout, allow_redirects=True)
            except Exception:
                r = None
        if r is None:
            try:
                r = req_mod.get(target, headers=headers, timeout=timeout, allow_redirects=True)
            except Exception:
                continue

        if r.status_code in (401, 402):
            return {"_locked": True}
        final_url = str(getattr(r, "url", "") or target)
        if _LOCKED_HOST_RE.search(final_url):
            return {"_locked": True}
        if r.status_code != 200 or not r.text:
            continue

        imgs = extract_images(r.text, final_url)
        if len(imgs) >= 2:
            return imgs

    return []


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
