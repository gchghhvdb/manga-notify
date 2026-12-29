"""Site adapter for Webtoons.com (www.webtoons.com / m.webtoons.com) -- Mihon implementation.

Implements Mihon's Webtoons.com protocol:
  - Uses ageGatePass=true, needGDPR=false, locale=<lang> cookies on webtoons.com.
  - Fetches free episode lists directly from the mobile JSON API:
      https://m.webtoons.com/api/v1/{webtoon|canvas}/{titleId}/episodes?pageSize=99999
    with automatic retry for m.webtoons.com transient socket/SSL errors.
  - Ports Mihon's exact episodeNoRegex + season-offset chapter numbering.
  - Extracts page URLs from desktop viewer pages (`div#_imageList > img[data-url]`)
    with MotionToon JSON fallback (`documentURL` + `motionToonPath`).
"""
import html as _html_mod
import re
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup

from .common import dedupe_keep_order, is_bad_image_url

NAME = "webtoons"
DOMAINS = ("webtoons.com",)
READER_SELECTORS = ("#_imageList", ".viewer_img", ".viewer_lst")

_DESKTOP_ORIGIN = "https://www.webtoons.com"
_MOBILE_ORIGIN = "https://m.webtoons.com"
_VALID_LANGS = {"en", "id", "th", "es", "fr", "zh-hant", "de"}

# Exact port of Mihon Webtoons.kt episodeNoRegex:
#   group 4  = season number
#   group 6  = bonus/mini/special marker
#   group 11 = episode/chapter number
_EPISODE_NO_RE = re.compile(
    r"(?:(s(eason)?|saison|part|vol(ume)?)\s*\.?\s*(\d+).*?)?"
    r"(.*?(mini|bonus|special).*?)?"
    r"(e(p(isode)?)?|ch(apter)?)\s*\.?\s*(\d+(\.\d+)?)",
    re.I,
)
_DOCUMENT_URL_RE = re.compile(r"documentURL\s*:.*?'(.*?)'", re.S)
_MOTION_TOON_PATH_RE = re.compile(r"jpg\s*:.*?'(.*?)\{", re.S)
_EPISODE_NO_PARAM_RE = re.compile(r"([?&]episode_no=)(\d+)", re.I)
_EP_SLUG_RE = re.compile(r"(/(?:episode|ep)-)(\d+)(?=/|$)", re.I)
_LOCKED_PATH_RE = re.compile(r"/(?:login|signin|sign-in|account|appDownload|downloadApp)", re.I)
_LOCKED_STATUSES = {"LOCKED", "PAID", "FAST_PASS", "DAILY_PASS", "CHARGE", "PREVIEW"}


def _normalize_url(url):
    raw = str(url or "").strip()
    if not raw:
        return ""
    p = urlparse(raw)
    scheme = (p.scheme or "https").lower()
    if scheme not in ("http", "https"):
        scheme = "https"
    netloc = (p.netloc or "").lower()
    if not netloc:
        return ""
    path = p.path or ""
    query = f"?{p.query}" if p.query else ""
    return f"{scheme}://{netloc}{path}{query}"


def _parse_webtoons_url(url):
    clean = _normalize_url(url)
    p = urlparse(clean)
    segs = [s for s in (p.path or "").split("/") if s]
    qs = parse_qs(p.query or "")

    title_id = (qs.get("title_no") or qs.get("titleNo") or [""])[0].strip()
    episode_no = (qs.get("episode_no") or qs.get("episodeNo") or [""])[0].strip()

    lang_code = "en"
    if segs and segs[0].lower() in _VALID_LANGS:
        lang_code = segs[0].lower()
    elif qs.get("readingLanguageCode"):
        cand = qs["readingLanguageCode"][0].strip().lower()
        if cand in _VALID_LANGS:
            lang_code = cand

    locale_cookie = "zh_TW" if lang_code == "zh-hant" else lang_code

    content_type = "webtoon"
    if "episodelist" in (p.path or "").lower():
        if segs and segs[0].lower() == "challenge":
            content_type = "canvas"
    elif len(segs) > 1 and segs[1].lower() in ("canvas", "challenge"):
        content_type = "canvas"

    return {
        "clean_url": clean,
        "lang_code": lang_code,
        "locale_cookie": locale_cookie,
        "title_id": title_id,
        "episode_no": episode_no,
        "content_type": content_type,
    }


def _webtoons_cookies(locale_cookie="en"):
    return {
        "ageGatePass": "true",
        "locale": locale_cookie or "en",
        "needGDPR": "false",
    }


def _to_desktop_url(url):
    clean = _normalize_url(url)
    if not clean:
        return ""
    p = urlparse(clean)
    host = p.netloc.lower()
    if host in ("m.webtoons.com", "webtoons.com"):
        return urlunparse(p._replace(scheme="https", netloc="www.webtoons.com"))
    return clean


def _http_get(url, headers=None, cookies=None, requests_mod=None, timeout=30):
    """Performs GET with curl_cffi (preferred) + requests fallback and retry for m.webtoons.com SSL hiccups."""
    hdrs = dict(headers or {})
    cks = dict(cookies or {})

    try:
        from curl_cffi import requests as creq
    except Exception:
        creq = None

    if creq is not None:
        for _ in range(2):
            try:
                r = creq.get(
                    url,
                    headers=hdrs,
                    cookies=cks,
                    impersonate="chrome124",
                    timeout=timeout,
                    allow_redirects=True,
                )
                if r.status_code in (200, 301, 302, 401, 402, 403, 404, 410):
                    return r
            except Exception:
                continue

    req_mod = requests_mod
    if req_mod is None:
        import requests as req_mod

    for _ in range(2):
        try:
            r = req_mod.get(
                url,
                headers=hdrs,
                cookies=cks,
                timeout=timeout,
                allow_redirects=True,
            )
            return r
        except Exception:
            continue

    return None


def _is_episode_locked(ep):
    if not isinstance(ep, dict):
        return True
    if not str(ep.get("viewerLink") or "").strip():
        return True
    for k in ("charge", "locked", "isLocked", "is_locked", "fastPass", "dailyPass", "isPaid", "paid"):
        if ep.get(k) is True:
            return True
    status = str(ep.get("serviceStatus") or ep.get("status") or "").strip().upper()
    if status in _LOCKED_STATUSES:
        return True
    return False


def _episode_no_from_item(ep, fallback_idx):
    raw_no = ep.get("episodeNo") or ep.get("episodeSeq")
    if raw_no is not None:
        try:
            return int(raw_no)
        except (TypeError, ValueError):
            pass
    vlink = str(ep.get("viewerLink") or "")
    m = _EPISODE_NO_PARAM_RE.search(vlink)
    if m:
        try:
            return int(m.group(2))
        except ValueError:
            pass
    return fallback_idx


def _format_chapter_num(val):
    rounded = round(float(val) * 100.0) / 100.0
    if rounded.is_integer():
        return str(int(rounded))
    return f"{rounded:.2f}".rstrip("0").rstrip(".")


def _compute_mihon_chapter_numbers(episodes):
    """Exact port of Mihon Webtoons.kt chapter numbering + season offset logic."""
    recognized = 0
    unrecognized = 0
    parsed = []

    for idx, ep in enumerate(episodes):
        title = _html_mod.unescape(str(ep.get("episodeTitle") or ""))
        m = _EPISODE_NO_RE.search(title)
        ch_num = -1.0
        season_num = 1
        if m and not m.group(6):
            try:
                ch_num = float(m.group(11))
            except (TypeError, ValueError):
                ch_num = -1.0
            if m.group(4):
                try:
                    season_num = int(m.group(4))
                except ValueError:
                    season_num = 1

        if ch_num == -1.0:
            unrecognized += 1
        else:
            recognized += 1
        parsed.append({"ep": ep, "ch": ch_num, "season": season_num, "idx": idx})

    if unrecognized > recognized:
        for i, item in enumerate(parsed):
            item["ch"] = float(i + 1)
    else:
        max_ch = 0.0
        cur_season = 1
        season_offset = 0.0
        for i, item in enumerate(parsed):
            if item["ch"] != -1.0:
                orig_num = item["ch"]
                if item["season"] > cur_season:
                    cur_season = item["season"]
                    if orig_num <= max_ch:
                        season_offset = max_ch
                item["ch"] = season_offset + orig_num
                if item["ch"] > max_ch:
                    max_ch = item["ch"]
            else:
                prev_ch = parsed[i - 1]["ch"] if i > 0 else 0.0
                item["ch"] = round((prev_ch + 0.01) * 100.0) / 100.0

    return parsed


def fetch_latest(series, requests_mod=None, timeout=30):
    """Fetches latest free episode from Webtoons mobile JSON API (exact Mihon flow)."""
    info = _parse_webtoons_url((series or {}).get("url") or "")
    title_id = info["title_id"]
    if not title_id:
        return None

    params = {"pageSize": "99999"}
    if info["content_type"] == "canvas":
        params["readingLanguageCode"] = info["lang_code"]

    api_url = (
        f"{_MOBILE_ORIGIN}/api/v1/{info['content_type']}/{title_id}/episodes?"
        f"{urlencode(params)}"
    )
    headers = {
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": f"{_MOBILE_ORIGIN}/",
        "X-Requested-With": "XMLHttpRequest",
    }
    r = _http_get(
        api_url,
        headers=headers,
        cookies=_webtoons_cookies(info["locale_cookie"]),
        requests_mod=requests_mod,
        timeout=timeout,
    )
    if r is None or r.status_code != 200:
        return None

    try:
        payload = r.json()
    except ValueError:
        return None

    ep_list = ((payload.get("result") or {}).get("episodeList")) if isinstance(payload, dict) else None
    if not isinstance(ep_list, list) or not ep_list:
        return None

    free_only = bool((series or {}).get("free_only", True))
    eligible = []
    any_locked = False
    for pos, ep in enumerate(ep_list):
        if not isinstance(ep, dict):
            continue
        if _is_episode_locked(ep):
            any_locked = True
            if free_only:
                continue
        eligible.append((_episode_no_from_item(ep, pos + 1), pos, ep))

    if not eligible:
        return {"_all_paid": True} if (free_only and any_locked) else None

    # Sort chronologically (oldest -> newest) before applying Mihon's season-offset numbering
    eligible.sort(key=lambda t: (t[0], t[1]))
    ordered_eps = [t[2] for t in eligible]
    numbered = _compute_mihon_chapter_numbers(ordered_eps)
    latest = numbered[-1]

    vlink = str(latest["ep"].get("viewerLink") or "").strip()
    ch_url = _to_desktop_url(urljoin(_DESKTOP_ORIGIN, vlink))
    ch_str = _format_chapter_num(latest["ch"])
    return {
        "chapter": f"Chapter {ch_str}",
        "url": ch_url,
        "_api_verified": True,
    }


def _extract_dom_images(html_text, base_url):
    soup = BeautifulSoup(str(html_text or ""), "html.parser")
    imgs = soup.select("div#_imageList > img")
    if len(imgs) < 2:
        imgs = soup.select("#_imageList img, .viewer_img img, .viewer_lst img")

    urls = []
    for img in imgs:
        picked = ""
        for attr in ("data-url", "data-src", "data-original", "src"):
            val = (img.get(attr) or "").strip()
            if not val or val.startswith("data:"):
                continue
            if "bg_transparency" in val.lower():
                continue
            picked = val
            break
        if not picked:
            continue
        if picked.startswith("//"):
            picked = "https:" + picked
        full = urljoin(base_url or _DESKTOP_ORIGIN, picked)
        if full.startswith("http") and not is_bad_image_url(full):
            urls.append(full)

    return dedupe_keep_order(urls)


def extract_images(html_text, base_url):
    return _extract_dom_images(html_text, base_url)


def _fetch_motion_toon_images(html_text, locale_cookie, requests_mod=None, timeout=30):
    m_doc = _DOCUMENT_URL_RE.search(html_text or "")
    m_path = _MOTION_TOON_PATH_RE.search(html_text or "")
    if not m_doc or not m_path:
        return []
    doc_url = m_doc.group(1).strip()
    motion_path = m_path.group(1).strip()
    if not doc_url.startswith("http") or not motion_path:
        return []

    r = _http_get(
        doc_url,
        headers={"Accept": "application/json", "Referer": f"{_DESKTOP_ORIGIN}/"},
        cookies=_webtoons_cookies(locale_cookie),
        requests_mod=requests_mod,
        timeout=timeout,
    )
    if r is None or r.status_code != 200:
        return []
    try:
        data = r.json()
    except ValueError:
        return []

    assets_imgs = ((data.get("assets") or {}).get("images")) if isinstance(data, dict) else None
    if not isinstance(assets_imgs, dict):
        return []

    out = []
    for k, val in assets_imgs.items():
        if "layer" in str(k).lower() and isinstance(val, str) and val.strip():
            full = motion_path + val.strip()
            if full.startswith("http") and not is_bad_image_url(full):
                out.append(full)
    return dedupe_keep_order(out)


def fetch_images(ch_url, requests_mod=None, timeout=30):
    """Fetches exact ordered page URLs from a Webtoons viewer page (with MotionToon fallback)."""
    info = _parse_webtoons_url(ch_url)
    target_url = _to_desktop_url(info["clean_url"])
    if not target_url:
        return []

    headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": f"{_DESKTOP_ORIGIN}/",
    }
    r = _http_get(
        target_url,
        headers=headers,
        cookies=_webtoons_cookies(info["locale_cookie"]),
        requests_mod=requests_mod,
        timeout=timeout,
    )
    if r is None:
        return []
    if r.status_code in (401, 402):
        return {"_locked": True}
    final_url = str(getattr(r, "url", "") or target_url)
    if _LOCKED_PATH_RE.search(urlparse(final_url).path or ""):
        return {"_locked": True}
    if r.status_code != 200 or not r.text:
        return []

    imgs = _extract_dom_images(r.text, final_url)
    if len(imgs) >= 2:
        return imgs

    motion_imgs = _fetch_motion_toon_images(
        r.text, info["locale_cookie"], requests_mod=requests_mod, timeout=timeout
    )
    if len(motion_imgs) >= 2:
        return motion_imgs

    return imgs


def verify_chapter_free(url, chapter_id=None, requests_mod=None, timeout=25):
    res = fetch_images(url, requests_mod=requests_mod, timeout=timeout)
    if isinstance(res, dict) and res.get("_locked"):
        return "locked"
    if isinstance(res, list) and len(res) >= 2:
        return "free"
    return "unknown"


def parse_chapters(html_text, base_url, free_only=True, series_title="", allow_status=False):
    """HTML fallback parser for Webtoons episode list pages."""
    soup = BeautifulSoup(str(html_text or ""), "html.parser")
    links = soup.select("#_listUl li a, ul#_episodeList li a, .episode_lst li a")
    if not links:
        return None

    cands = []
    any_locked = False
    for pos, a in enumerate(links):
        li = a.parent if getattr(a.parent, "name", None) == "li" else a
        li_html = str(li).lower()
        href = (a.get("href") or "").strip()
        is_locked = (
            not href
            or href == "#"
            or href.lower().startswith("javascript:")
            or "ico_lock" in li_html
            or "fastpass" in li_html
            or "fast_pass" in li_html
            or "daily_pass" in li_html
            or "dailypass" in li_html
        )
        if is_locked:
            any_locked = True
            if free_only:
                continue

        full_url = _to_desktop_url(urljoin(base_url or _DESKTOP_ORIGIN, href))
        ep_no = None
        m_no = _EPISODE_NO_PARAM_RE.search(full_url)
        if m_no:
            try:
                ep_no = int(m_no.group(2))
            except ValueError:
                ep_no = None

        subj_el = li.select_one(".subj span, .subj")
        ep_title = subj_el.get_text(" ", strip=True) if subj_el else a.get_text(" ", strip=True)
        m_title = _EPISODE_NO_RE.search(ep_title)
        if m_title and not m_title.group(6):
            ch_val = float(m_title.group(11))
        elif ep_no is not None:
            ch_val = float(ep_no)
        else:
            continue

        cands.append((ch_val, ep_no or 0, -pos, full_url))

    if not cands:
        return {"_all_paid": True} if (free_only and any_locked and allow_status) else None

    best = max(cands, key=lambda x: (x[0], x[1], x[2]))
    return {
        "chapter": f"Chapter {_format_chapter_num(best[0])}",
        "url": best[3],
    }


def build_chapter_url(base_url, ch_num):
    base_str = str(base_url or "").strip()
    clean_num = str(ch_num or "").strip()
    if not base_str or not clean_num:
        return None
    if not _EPISODE_NO_PARAM_RE.search(base_str):
        return None
    out = _EPISODE_NO_PARAM_RE.sub(lambda m: f"{m.group(1)}{clean_num}", base_str, count=1)
    out = _EP_SLUG_RE.sub(lambda m: f"{m.group(1)}{clean_num}", out, count=1)
    return out
