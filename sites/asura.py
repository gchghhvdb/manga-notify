"""Site adapter for Asura Scans (asurascans.com / asuracomic.net) using Mihon Astro-props + SSR fallback."""
from datetime import datetime, timezone
import html as html_lib
import json
import re
import time
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup

from .common import (
    build_slug_chapter_url,
    dedupe_keep_order,
    extract_embedded_page_urls,
    extract_selector_images,
    is_bad_image_url,
    match_chapter_num,
    norm,
    parse_modern_ssr_chapters,
    slug_variants_for_url,
)

NAME = "asura"
DOMAINS = ("asurascans.", "asuracomic.")
READER_SELECTORS = ("div.w-full.mx-auto.center", "#readerarea", ".reading-content", "main")

_URL_RANDOM_PART_RE = re.compile(r"-[a-z0-9]{8}$", re.I)
_CF_BLOCK_RE = re.compile(
    r"(?:just a moment|attention required|checking your browser|verify you are human|"
    r"security check|ddos-guard|cf-turnstile|challenges\.cloudflare\.com|__cf_chl_)",
    re.I,
)
_REQ_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def _is_astro_tag(val):
    return isinstance(val, int) and not isinstance(val, bool)


def _unwrap_astro(val):
    """Mirrors Mihon AsuraScans.kt JsonElement.unwrapAstro()."""
    if isinstance(val, list):
        if not val:
            return None
        if len(val) == 1 and _is_astro_tag(val[0]):
            return None
        if len(val) == 2 and _is_astro_tag(val[0]):
            return _unwrap_astro(val[1])
        return [_unwrap_astro(item) for item in val]
    if isinstance(val, dict):
        return {k: _unwrap_astro(v) for k, v in val.items()}
    return val


def _iter_astro_props(soup):
    for el in soup.find_all(attrs={"props": True}):
        raw = el.get("props")
        if not isinstance(raw, str):
            continue
        s = raw.strip()
        if not s:
            continue
        if s.startswith("&"):
            s = html_lib.unescape(s)
        if not s.startswith("{"):
            continue
        try:
            parsed = json.loads(s)
        except Exception:
            try:
                parsed = json.loads(html_lib.unescape(s))
            except Exception:
                continue
        if isinstance(parsed, dict):
            yield parsed


def _extract_astro_chapters_and_url(html):
    """Extract unwrapped `chapters` list and `publicUrl` from Astro island props."""
    if not html or "props=" not in html:
        return None, None
    soup = BeautifulSoup(norm(html), "html.parser")
    chapters = None
    public_url = None

    for raw_dict in _iter_astro_props(soup):
        if chapters is None and "chapters" in raw_dict:
            unwrapped = _unwrap_astro(raw_dict)
            if isinstance(unwrapped, dict) and isinstance(unwrapped.get("chapters"), list):
                chapters = unwrapped.get("chapters")
        if public_url is None and ("publicUrl" in raw_dict or "public_url" in raw_dict):
            unwrapped = _unwrap_astro(raw_dict)
            if isinstance(unwrapped, dict):
                cand = unwrapped.get("publicUrl") or unwrapped.get("public_url")
                if isinstance(cand, str) and cand.strip():
                    public_url = cand.strip()
        if chapters is not None and public_url is not None:
            break

    return chapters, public_url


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


def _parse_timestamp(val):
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) / 1000.0 if val >= 10**12 else float(val)
    s = str(val).strip()
    if not s:
        return None
    if s.isdigit() and len(s) >= 10:
        try:
            iv = int(s)
            return iv / 1000.0 if iv >= 10**12 else float(iv)
        except Exception:
            return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    s = re.sub(r"(\.\d{6})\d+", r" ", s)
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


def _is_chapter_locked(ch, now_ts=None):
    """Mirrors Mihon AsuraScans Dto.kt: is_premium || is_locked || early_access_until > now."""
    if not isinstance(ch, dict):
        return True
    if (
        _is_truthy_flag(ch.get("is_premium"))
        or _is_truthy_flag(ch.get("isPremium"))
        or _is_truthy_flag(ch.get("is_locked"))
        or _is_truthy_flag(ch.get("isLocked"))
    ):
        return True
    purchased = _is_truthy_flag(ch.get("chapter_purchased")) or _is_truthy_flag(ch.get("chapterPurchased"))
    if not purchased:
        for pkey in ("price", "coin_price", "coinPrice"):
            if _parse_price(ch.get(pkey)) > 0:
                return True
    now = float(time.time() if now_ts is None else now_ts)
    for tkey in ("early_access_until", "earlyAccessUntil", "unlock_at", "unlockAt", "free_at", "freeAt"):
        ts = _parse_timestamp(ch.get(tkey))
        if ts is not None and ts > now:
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


def _build_astro_chapter_url(base_url, public_url, ch, num_str):
    parsed = urlparse(str(base_url or "").strip())
    origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else "https://asurascans.com"

    if public_url:
        full_series = urljoin(f"{origin}/", public_url)
        return f"{full_series.rstrip('/')}/chapter/{num_str}"

    raw_href = ch.get("url") or ch.get("href")
    if isinstance(raw_href, str) and raw_href.strip():
        return urljoin(base_url, raw_href.strip())

    segs = [s for s in (parsed.path or "").split("/") if s]
    if len(segs) >= 2 and segs[0].lower() in ("comics", "series"):
        return f"{origin}/{segs[0]}/{segs[1]}/chapter/{num_str}"

    series_slug = str(ch.get("series_slug") or ch.get("seriesSlug") or "").strip()
    if series_slug:
        return f"{origin}/comics/{series_slug}/chapter/{num_str}"

    return build_chapter_url(base_url, num_str) or base_url


def _parse_astro_chapters(html, base_url, free_only=True, allow_status=False, now_ts=None):
    chapters, public_url = _extract_astro_chapters_and_url(html)
    if not chapters:
        return None

    now = float(time.time() if now_ts is None else now_ts)
    valid_total = 0
    best = None

    for pos, ch in enumerate(chapters):
        if not isinstance(ch, dict):
            continue
        fallback_txt = f"{ch.get('slug') or ''} {ch.get('title') or ''} {ch.get('name') or ''}"
        num_val, num_str = _format_chapter_num(
            ch.get("number") if ch.get("number") is not None else ch.get("chapter_number"),
            fallback_text=fallback_txt,
        )
        if num_val is None or not num_str:
            continue

        valid_total += 1
        if free_only and _is_chapter_locked(ch, now_ts=now):
            continue

        ch_url = _build_astro_chapter_url(base_url, public_url, ch, num_str)
        res_obj = {
            "chapter": f"Chapter {num_str}",
            "url": ch_url,
            "_api_verified": True,
        }
        sort_key = (num_val, -pos)
        if best is None or sort_key > best[0]:
            best = (sort_key, res_obj)

    if best is not None:
        return best[1]
    if free_only and valid_total > 0:
        return {"_all_paid": True} if allow_status else None
    return None


def _is_cf_challenge(html_text):
    if not html_text:
        return False
    return len(html_text) < 45000 and bool(_CF_BLOCK_RE.search(html_text[:8000]))


def _candidate_series_urls(series_url):
    raw = str(series_url or "").strip()
    if not raw:
        return []
    out = [raw]
    parsed = urlparse(raw)
    clean_path = (parsed.path or "").rstrip("/")
    segs = [unquote(s).strip() for s in clean_path.split("/") if s.strip()]

    # Mihon AsuraScans.kt: retry without trailing 8-char random suffix so site redirects to new slug.
    if clean_path and _URL_RANDOM_PART_RE.search(clean_path):
        stripped_path = _URL_RANDOM_PART_RE.sub("", clean_path)
        stripped_url = f"{parsed.scheme}://{parsed.netloc}{stripped_path}"
        if stripped_url not in out:
            out.append(stripped_url)

    # Also recover legacy asuracomic.net / /series/<slug> links if they return 404.
    if segs:
        slug = segs[1] if (len(segs) >= 2 and segs[0].lower() in ("comics", "series", "manga")) else segs[-1]
        base_slug = _URL_RANDOM_PART_RE.sub("", slug)
        if base_slug:
            migrated = f"https://asurascans.com/comics/{base_slug}"
            if migrated not in out:
                out.append(migrated)

    return out


def fetch_latest(series, requests_mod=None, timeout=30):
    """Fetch Asura series page with Mihon's random-suffix 404 retry + Astro props parsing."""
    series_url = str((series or {}).get("url") or "").strip()
    candidates = _candidate_series_urls(series_url)
    if not candidates:
        return None

    try:
        from curl_cffi import requests as creq
    except Exception:
        creq = None

    free_only = bool((series or {}).get("free_only", True))
    series_title = str((series or {}).get("title") or "")

    for cand_url in candidates:
        parsed = urlparse(cand_url)
        origin = f"{parsed.scheme}://{parsed.netloc}/" if parsed.scheme and parsed.netloc else ""
        hit_cf = False
        got_html = None
        final_url = cand_url

        if creq is not None:
            for idx, fp in enumerate(("chrome124", "chrome131", "safari17_0")):
                headers = dict(_REQ_HEADERS)
                if idx > 0 and origin:
                    headers["Referer"] = origin
                try:
                    r = creq.get(cand_url, headers=headers, impersonate=fp, timeout=timeout, allow_redirects=True)
                except Exception:
                    continue
                if r.status_code in (404, 410):
                    break
                if r.status_code in (403, 429, 503):
                    hit_cf = True
                    continue
                if r.status_code != 200 or not r.text:
                    break
                raw_final = getattr(r, "url", None)
                final_url = raw_final if isinstance(raw_final, str) and raw_final.startswith("http") else cand_url
                if "/challenge" in (urlparse(final_url).path or "").lower() or _is_cf_challenge(r.text):
                    hit_cf = True
                    continue
                got_html = r.text
                break
        elif requests_mod is not None:
            try:
                r = requests_mod.get(cand_url, headers=_REQ_HEADERS, timeout=timeout, allow_redirects=True)
                if r.status_code == 200 and r.text and not _is_cf_challenge(r.text):
                    raw_final = getattr(r, "url", None)
                    final_url = raw_final if isinstance(raw_final, str) and raw_final.startswith("http") else cand_url
                    got_html = r.text
                elif r.status_code in (403, 429, 503):
                    hit_cf = True
            except Exception:
                pass

        if got_html:
            res = parse_chapters(
                got_html,
                final_url,
                free_only=free_only,
                series_title=series_title,
                allow_status=True,
            )
            if res:
                return res

        # If Cloudflare blocked the primary URL, stop immediately so main.py falls back to Camoufox browser.
        if hit_cf:
            return None

    return None


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    astro_res = _parse_astro_chapters(
        html,
        base_url,
        free_only=free_only,
        allow_status=allow_status,
    )
    if astro_res is not None:
        return astro_res

    # Fallback for older layouts or pages without Astro island props.
    variants = slug_variants_for_url(base_url, strip_hex_suffix=True)
    return parse_modern_ssr_chapters(
        html,
        base_url,
        slug_variants=variants,
        free_only=free_only,
        series_title=series_title,
        allow_status=allow_status,
        allowed_host_tokens=DOMAINS,
        chapter_path_tokens=("/chapter/", "chapter/"),
    )


def _extract_astro_page_urls(html, base_url):
    if not html or "props=" not in html:
        return []
    soup = BeautifulSoup(norm(html), "html.parser")
    for raw_dict in _iter_astro_props(soup):
        if "pages" not in raw_dict:
            continue
        unwrapped = _unwrap_astro(raw_dict)
        pages = unwrapped.get("pages") if isinstance(unwrapped, dict) else None
        if not isinstance(pages, list) or not pages:
            continue
        urls = []
        for item in pages:
            if isinstance(item, dict):
                u = item.get("url")
                if isinstance(u, str) and u.strip():
                    full = urljoin(base_url, u.strip())
                    if full.startswith("http") and not is_bad_image_url(full):
                        urls.append(full)
        urls = dedupe_keep_order(urls)
        if len(urls) >= 2:
            return urls
    return []


def extract_images(html, base_url):
    astro_imgs = _extract_astro_page_urls(html, base_url)
    if len(astro_imgs) >= 2:
        return astro_imgs
    json_imgs = extract_embedded_page_urls(html)
    dom_imgs = extract_selector_images(html, base_url, READER_SELECTORS)
    return dom_imgs if len(dom_imgs) >= len(json_imgs) + 2 else (json_imgs or dom_imgs)


def build_chapter_url(base_url, ch_num):
    return build_slug_chapter_url(base_url, ch_num, sep="/")
def _candidate_chapter_urls(chapter_url):
    raw = str(chapter_url or "").strip()
    if not raw:
        return []
    out = [raw]
    parsed = urlparse(raw)
    segs = [unquote(s).strip() for s in (parsed.path or "").split("/") if s.strip()]
    # Retry without trailing 8-char random suffix on the series slug (Mihon AsuraScans.kt).
    if len(segs) >= 4 and segs[0].lower() in ("comics", "series", "manga") and segs[2].lower() == "chapter":
        slug = segs[1]
        ch_part = segs[3]
        base_slug = _URL_RANDOM_PART_RE.sub("", slug)
        if base_slug and base_slug != slug:
            stripped = f"{parsed.scheme}://{parsed.netloc}/{segs[0]}/{base_slug}/chapter/{ch_part}"
            if stripped not in out:
                out.append(stripped)
        migrated = f"https://asurascans.com/comics/{base_slug or slug}/chapter/{ch_part}"
        if migrated not in out:
            out.append(migrated)
    return out


def _extract_astro_page_entries(html, base_url):
    """Extracts page URLs (with optional tile-scramble fragment) from Asura Astro props."""
    if not html or "props=" not in html:
        return [], False
    soup = BeautifulSoup(norm(html), "html.parser")
    is_locked = False
    for raw_dict in _iter_astro_props(soup):
        if "pages" not in raw_dict:
            continue
        unwrapped = _unwrap_astro(raw_dict)
        if not isinstance(unwrapped, dict):
            continue
        if _is_chapter_locked(unwrapped):
            is_locked = True
        pages = unwrapped.get("pages")
        if not isinstance(pages, list) or not pages:
            continue
        urls = []
        for item in pages:
            if not isinstance(item, dict):
                continue
            u = item.get("url")
            if not isinstance(u, str) or not u.strip():
                continue
            full = urljoin(base_url, u.strip())
            if not full.startswith("http") or is_bad_image_url(full):
                continue
            tiles = item.get("tiles")
            if isinstance(tiles, list) and tiles:
                tile_cols = int(item.get("tileCols") or item.get("tile_cols") or 4)
                tile_rows = int(item.get("tileRows") or item.get("tile_rows") or 5)
                frag = json.dumps(
                    {"tiles": tiles, "tileCols": tile_cols, "tileRows": tile_rows},
                    separators=(",", ":"),
                )
                full = f"{full.split('#', 1)[0]}#{frag}"
            urls.append(full)
        urls = dedupe_keep_order(urls)
        if len(urls) >= 2:
            return urls, False
    return [], is_locked


def unscramble_image_bytes(raw_bytes, tile_data):
    """Exact Pillow port of Mihon AsuraScans.kt scrambledImageInterceptor."""
    if not raw_bytes or not isinstance(tile_data, dict):
        return raw_bytes
    tiles = tile_data.get("tiles")
    if not isinstance(tiles, list) or not tiles:
        return raw_bytes
    tile_cols = int(tile_data.get("tileCols") or 4)
    tile_rows = int(tile_data.get("tileRows") or 5)
    if tile_cols <= 0 or tile_rows <= 0:
        return raw_bytes

    import io
    from PIL import Image

    with Image.open(io.BytesIO(raw_bytes)) as source:
        src_rgb = source.convert("RGB")
        tile_w = src_rgb.width // tile_cols
        tile_h = src_rgb.height // tile_rows
        if tile_w <= 0 or tile_h <= 0:
            return raw_bytes
        output = Image.new("RGB", (tile_w * tile_cols, tile_h * tile_rows))
        for w_idx, j_idx in enumerate(tiles):
            src_col = w_idx % tile_cols
            src_row = w_idx // tile_cols
            dst_col = int(j_idx) % tile_cols
            dst_row = int(j_idx) // tile_cols
            crop = src_rgb.crop((
                src_col * tile_w,
                src_row * tile_h,
                (src_col + 1) * tile_w,
                (src_row + 1) * tile_h,
            ))
            output.paste(crop, (dst_col * tile_w, dst_row * tile_h))
        buf = io.BytesIO()
        output.save(buf, format="WEBP", quality=95)
        return buf.getvalue()


def fetch_images(chapter_url, requests_mod=None, timeout=30):
    """Fetch chapter page URLs via Mihon AsuraScans.kt getPageList (Astro props + 404 slug retry)."""
    candidates = _candidate_chapter_urls(chapter_url)
    if not candidates:
        return []

    try:
        from curl_cffi import requests as creq
    except Exception:
        creq = None

    for cand_url in candidates:
        parsed = urlparse(cand_url)
        origin = f"{parsed.scheme}://{parsed.netloc}/" if parsed.scheme and parsed.netloc else ""
        hit_cf = False
        got_html = None
        final_url = cand_url

        if creq is not None:
            for idx, fp in enumerate(("chrome124", "chrome131", "safari17_0")):
                headers = dict(_REQ_HEADERS)
                if idx > 0 and origin:
                    headers["Referer"] = origin
                try:
                    r = creq.get(cand_url, headers=headers, impersonate=fp, timeout=timeout, allow_redirects=True)
                except Exception:
                    continue
                if r.status_code in (404, 410):
                    break
                if r.status_code in (403, 429, 503):
                    hit_cf = True
                    continue
                if r.status_code != 200 or not r.text:
                    break
                raw_final = getattr(r, "url", None)
                final_url = raw_final if isinstance(raw_final, str) and raw_final.startswith("http") else cand_url
                if "/challenge" in (urlparse(final_url).path or "").lower() or _is_cf_challenge(r.text):
                    hit_cf = True
                    continue
                got_html = r.text
                break
        elif requests_mod is not None:
            try:
                r = requests_mod.get(cand_url, headers=_REQ_HEADERS, timeout=timeout, allow_redirects=True)
                if r.status_code == 200 and r.text and not _is_cf_challenge(r.text):
                    raw_final = getattr(r, "url", None)
                    final_url = raw_final if isinstance(raw_final, str) and raw_final.startswith("http") else cand_url
                    got_html = r.text
                elif r.status_code in (403, 429, 503):
                    hit_cf = True
            except Exception:
                pass

        if got_html:
            astro_urls, is_locked = _extract_astro_page_entries(got_html, final_url)
            if len(astro_urls) >= 2:
                return astro_urls
            if is_locked:
                return {"_locked": True}
            fallback_urls = extract_images(got_html, final_url)
            if len(fallback_urls) >= 2:
                return fallback_urls

        if hit_cf:
            return []

    return []
