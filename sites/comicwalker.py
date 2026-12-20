"""Site adapter for ComicWalker / KadoComi (comic-walker.com).

Resolves the exact workCode (e.g. KC_004470_S) from any /detail/{workCode},
/detail/{workCode}/episodes/{episodeCode}, or legacy /contents/detail/KDCW_... URL
and fetches episodes strictly scoped to that work via KadoComi's official JSON API
and __NEXT_DATA__ payload. Never picks up recommended/unrelated works.
"""
from datetime import datetime, timezone
import json
import re
import time
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .common import match_chapter_num, norm, to_ascii_digits

NAME = "comicwalker"
DOMAINS = ("comic-walker.", "kadocomi.")
READER_SELECTORS = ()

# Track both free and paid/coin episodes on ComicWalker (set to False for free-only).
INCLUDE_PAID = True

_HTTP_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
}
_JSON_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ja,en-US;q=0.9,en;q=0.8",
}

_WORK_CODE_RE = re.compile(r"/detail/(KC_[A-Za-z0-9_]+)", re.I)
_EPISODE_CODE_RE = re.compile(r"/episodes/(KC_[A-Za-z0-9_]+)", re.I)
_WORK_STEM_RE = re.compile(r"^(KC_\d+)", re.I)
_EP_CODE_NUM_RE = re.compile(r"^KC_\d+?(\d+)_E$", re.I)
_CIRCLED_DIGITS = {
    "①": "1", "②": "2", "③": "3", "④": "4", "⑤": "5",
    "⑥": "6", "⑦": "7", "⑧": "8", "⑨": "9", "⑩": "10",
    "⑪": "11", "⑫": "12", "⑬": "13", "⑭": "14", "⑮": "15",
}
_CIRCLED_RE = re.compile("[" + "".join(_CIRCLED_DIGITS.keys()) + "]")
_SPLIT_JP_CH_RE = re.compile(
    r"(?:第\s*|#)(\d{1,5}(?:\.\d+)?)\s*(?:[話章回])?\s*"
    r"(?:[-‐‑–—・/]\s*(\d{1,3})|\(\s*(\d{1,3})\s*\)|([①-⑮])|\s*(前編|中編|後編|上|中|下)(?!\w))",
    re.I,
)
_HASH_NUM_RE = re.compile(r"(?:^|[\s【\[(#＃])(?:No\.?\s*|#\s*|＃\s*)(\d{1,5}(?:\.\d+)?)(?!\d)", re.I)
_LEADING_NUM_RE = re.compile(r"^\s*(\d{1,5}(?:\.\d+)?)(?:\s*[話章回.\-:\s]|$)")
_NOTICE_TITLE_RE = re.compile(r"お知らせ|休載|単行本.*発売|コミックス.*発売|PV公開|書店特典|重版")
_PART_WORD_MAP = {
    "前編": "1",
    "上": "1",
    "中編": "2",
    "中": "2",
    "後編": "3",
    "下": "3",
}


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


def _site_base(url):
    p = urlparse(_normalize_url(url))
    if not p.netloc:
        return "https://comic-walker.com"
    return f"{p.scheme}://{p.netloc}"


def _work_stem(work_code):
    m = _WORK_STEM_RE.match(str(work_code or "").strip())
    return m.group(1).upper() if m else str(work_code or "").strip().upper()


def _episode_belongs_to_work(ep_code, work_code):
    if not ep_code or not work_code:
        return False
    return str(ep_code).strip().upper().startswith(_work_stem(work_code))


def _episode_code_sort_num(ep_code, work_code):
    stem = _work_stem(work_code)
    up = str(ep_code or "").strip().upper()
    if up.startswith(stem):
        tail = up[len(stem):]
        digits = re.sub(r"\D+", "", tail)
        if digits:
            try:
                return int(digits)
            except ValueError:
                pass
    m = _EP_CODE_NUM_RE.match(up)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            pass
    return -1


def _http_get(url, headers, requests_mod=None, timeout=25):
    target = _normalize_url(url)
    if not target:
        return None
    try:
        from curl_cffi import requests as creq
    except Exception:
        creq = None

    if creq is not None:
        for fp in ("chrome131", "chrome124"):
            try:
                r = creq.get(target, headers=headers, impersonate=fp, timeout=timeout, allow_redirects=True)
                if getattr(r, "status_code", 0) in (200, 404, 410):
                    return r
            except Exception:
                continue

    if requests_mod is not None:
        try:
            return requests_mod.get(target, headers=headers, timeout=timeout, allow_redirects=True)
        except Exception:
            return None
    return None


def _parse_ts(val):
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
        except ValueError:
            return None
    iso = s.replace("/", "-")
    if iso.endswith("Z"):
        iso = iso[:-1] + "+00:00"
    iso = re.sub(r"(\.\d{6})\d+", r" ", iso)
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        pass
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", iso)
    if m:
        try:
            dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=timezone.utc)
            return dt.timestamp()
        except Exception:
            pass
    return None


def _format_chapter_label(raw_title, internal_no=None):
    raw_str = str(raw_title or "").strip()
    circled_match = _CIRCLED_RE.search(raw_str)
    pre_norm = _CIRCLED_RE.sub(lambda m: f"-{_CIRCLED_DIGITS[m.group(0)]}", raw_str)
    title = norm(pre_norm).strip()
    display_title = norm(raw_str).strip()
    if not title and internal_no is None:
        return None, None

    if title:
        ascii_t = to_ascii_digits(title)

        # Handle split chapters like 第4話①, 第4話(2), 第4話-1, 第4話 前編/後編
        m_split = _SPLIT_JP_CH_RE.search(ascii_t)
        if m_split:
            main_s = m_split.group(1)
            sub_s = (
                m_split.group(2)
                or m_split.group(3)
                or _CIRCLED_DIGITS.get(m_split.group(4) or "", "")
                or _PART_WORD_MAP.get(m_split.group(5) or "", "")
            )
            if main_s and sub_s and "." not in main_s:
                try:
                    combined = f"{int(main_s)}.{int(sub_s)}"
                    return f"Chapter {combined}", float(combined)
                except ValueError:
                    pass

        num_str = match_chapter_num(ascii_t)
        if not num_str:
            m_hash = _HASH_NUM_RE.search(ascii_t)
            if m_hash:
                num_str = m_hash.group(1)
        if not num_str:
            m_lead = _LEADING_NUM_RE.match(ascii_t)
            if m_lead:
                num_str = m_lead.group(1)

        if num_str:
            if "." not in num_str and circled_match:
                sub_d = _CIRCLED_DIGITS.get(circled_match.group(0))
                if sub_d:
                    try:
                        combined = f"{int(num_str)}.{int(sub_d)}"
                        return f"Chapter {combined}", float(combined)
                    except ValueError:
                        pass
            try:
                fval = float(num_str)
                clean_num = str(int(fval)) if fval.is_integer() else f"{fval:g}"
                return f"Chapter {clean_num}", fval
            except (TypeError, ValueError):
                pass

        return display_title[:80], None

    if internal_no is not None:
        try:
            fval = float(internal_no)
            clean_num = str(int(fval)) if fval.is_integer() else f"{fval:g}"
            return f"Chapter {clean_num}", fval
        except (TypeError, ValueError):
            pass
    return None, None


def _is_episode_paid(item):
    if not isinstance(item, dict):
        return False
    service = str(
        item.get("serviceStatus")
        or item.get("deliveryStatus")
        or item.get("status")
        or ""
    ).strip().upper()
    if service in ("PAID", "COIN", "RENTAL", "PURCHASE", "LOCKED", "POINT"):
        return True
    if item.get("isFree") is False or item.get("hasFree") is False:
        return True
    for k in ("point", "coin", "price", "requiredPoint"):
        v = item.get(k)
        if isinstance(v, (int, float)) and v > 0:
            return True
    return False


def _is_episode_unavailable(item, now_ts):
    if not isinstance(item, dict):
        return True
    if item.get("isActive") is False:
        return True
    if item.get("isPublished") is False:
        return True
    service = str(
        item.get("serviceStatus")
        or item.get("deliveryStatus")
        or item.get("status")
        or ""
    ).strip().lower()
    if service in ("unpublished", "draft", "scheduled", "coming_soon", "before_delivery", "closed", "expired"):
        return True
    open_ts = _parse_ts(
        item.get("deliveryStartDate")
        or item.get("openDate")
        or item.get("publishedAt")
        or item.get("updateDate")
    )
    if open_ts is not None and open_ts > now_ts + 300:
        return True
    return False


def _collect_episodes_from_json(obj, work_code, site_base, free_only=False):
    """Recursively extracts episode records belonging strictly to work_code from KadoComi API / __NEXT_DATA__ JSON."""
    now_ts = time.time()
    by_code = {}
    pos_counter = [0]

    def _record_list(items, source_tag):
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            ep_code = str(item.get("code") or item.get("episodeCode") or "").strip()
            if not ep_code or not _episode_belongs_to_work(ep_code, work_code):
                continue
            if _is_episode_unavailable(item, now_ts):
                continue
            if free_only and _is_episode_paid(item):
                continue

            raw_title = str(item.get("title") or "").strip()
            sub_title = str(item.get("subTitle") or "").strip()
            internal = item.get("internal") if isinstance(item.get("internal"), dict) else {}
            internal_no = internal.get("episodeNo") or item.get("episodeNo")
            label, num_val = _format_chapter_label(raw_title or sub_title, internal_no=internal_no)
            if not label:
                continue

            ep_type = str(item.get("type") or item.get("episodeType") or "").strip().lower()
            is_notice = bool(
                ep_type in ("notice", "info", "information", "advertisement")
                or (num_val is None and _NOTICE_TITLE_RE.search(f"{raw_title} {sub_title}"))
            )
            ts = _parse_ts(
                item.get("updateDate")
                or item.get("publishedAt")
                or item.get("deliveryStartDate")
                or item.get("openDate")
            )
            ep_url = f"{site_base}/detail/{work_code}/episodes/{ep_code}"
            pos = pos_counter[0]
            pos_counter[0] += 1

            cand = {
                "code": ep_code,
                "code_num": _episode_code_sort_num(ep_code, work_code),
                "chapter": label,
                "num_val": num_val,
                "url": ep_url,
                "ts": ts,
                "pos": pos,
                "is_notice": is_notice,
                "source": source_tag,
            }
            prev = by_code.get(ep_code)
            if prev is None or (prev.get("ts") is None and ts is not None):
                by_code[ep_code] = cand

    def _walk(node, depth=0):
        if depth > 12 or node is None:
            return
        if isinstance(node, dict):
            # Prioritize explicit KadoComi episode containers first
            for container_key in ("latestEpisodes", "firstEpisodes", "episodes"):
                sub = node.get(container_key)
                if isinstance(sub, dict) and isinstance(sub.get("result"), list):
                    _record_list(sub["result"], container_key)
                elif isinstance(sub, list):
                    _record_list(sub, container_key)
            if isinstance(node.get("episode"), dict):
                _record_list([node["episode"]], "episode")
            for k, v in node.items():
                if k in ("latestEpisodes", "firstEpisodes", "episodes", "episode"):
                    continue
                if isinstance(v, (dict, list)):
                    _walk(v, depth + 1)
        elif isinstance(node, list):
            # Check if this list itself looks like a list of episode dicts
            if node and isinstance(node[0], dict) and ("code" in node[0] or "episodeCode" in node[0]):
                _record_list(node, "list")
            else:
                for el in node[:80]:
                    if isinstance(el, (dict, list)):
                        _walk(el, depth + 1)

    _walk(obj)
    return list(by_code.values())


def _extract_next_data(raw_html):
    if not raw_html:
        return None
    soup = BeautifulSoup(str(raw_html), "html.parser")
    sc = soup.find("script", id="__NEXT_DATA__")
    if sc:
        raw_json = sc.string or sc.get_text() or ""
        if raw_json.strip():
            try:
                data = json.loads(raw_json)
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
    return None


def _extract_work_code_from_url_or_html(url, raw_html=""):
    m = _WORK_CODE_RE.search(str(url or ""))
    if m:
        return m.group(1)
    if raw_html:
        m2 = _WORK_CODE_RE.search(str(raw_html))
        if m2:
            return m2.group(1)
        m3 = re.search(r'"workCode"\s*:\s*"(KC_[A-Za-z0-9_]+)"', str(raw_html))
        if m3:
            return m3.group(1)
    return None


def _pick_best_episode(candidates):
    if not candidates:
        return None
    non_notice = [c for c in candidates if not c.get("is_notice")]
    pool = non_notice if non_notice else candidates

    with_ts = [c for c in pool if c.get("ts") is not None]
    if with_ts:
        return max(
            with_ts,
            key=lambda c: (
                c["ts"],
                c["num_val"] if c.get("num_val") is not None else -1.0,
                c.get("code_num", -1),
                -c.get("pos", 0),
            ),
        )

    with_num = [c for c in pool if c.get("num_val") is not None]
    if with_num:
        return max(
            with_num,
            key=lambda c: (c["num_val"], c.get("code_num", -1), -c.get("pos", 0)),
        )

    return max(pool, key=lambda c: (c.get("code_num", -1), -c.get("pos", 0)))


def fetch_latest(series, requests_mod=None, timeout=30):
    """Fetch latest episode strictly for this ComicWalker / KadoComi work."""
    series_url = _normalize_url((series or {}).get("url") or "")
    if not series_url:
        return None

    site_base = _site_base(series_url)
    work_code = _extract_work_code_from_url_or_html(series_url)
    ep_code_in_url = None
    m_ep = _EPISODE_CODE_RE.search(series_url)
    if m_ep:
        ep_code_in_url = m_ep.group(1)

    # Resolve legacy /contents/detail/KDCW_... URLs via redirect or HTML
    if not work_code:
        r_redir = _http_get(series_url, _HTTP_HEADERS, requests_mod=requests_mod, timeout=timeout)
        if r_redir is not None and getattr(r_redir, "status_code", 0) == 200:
            final_u = getattr(r_redir, "url", "") or series_url
            site_base = _site_base(final_u)
            work_code = _extract_work_code_from_url_or_html(final_u, getattr(r_redir, "text", ""))
        if not work_code:
            return None

    free_only = False if INCLUDE_PAID else bool((series or {}).get("free_only", True))
    detail_url = f"{site_base}/detail/{work_code}"
    api_hdrs = dict(_JSON_HEADERS)
    api_hdrs["Referer"] = detail_url

    candidates = []

    # Layer 1: Official KadoComi work details API (latest episodes)
    api_urls = [
        f"{site_base}/api/contents/details/work?workCode={work_code}&episodeType=latest",
    ]
    if ep_code_in_url:
        api_urls.append(
            f"{site_base}/api/contents/details/episode?workCode={work_code}&episodeCode={ep_code_in_url}&episodeType=latest"
        )
    api_urls.append(
        f"{site_base}/api/contents/details/work?workCode={work_code}&episodeType=first"
    )

    for api_u in api_urls:
        r = _http_get(api_u, api_hdrs, requests_mod=requests_mod, timeout=timeout)
        if r is None or getattr(r, "status_code", 0) != 200:
            continue
        try:
            payload = r.json()
        except Exception:
            continue
        found = _collect_episodes_from_json(payload, work_code, site_base, free_only=free_only)
        if found:
            candidates.extend(found)
            if "episodeType=latest" in api_u:
                break

    # Layer 2: Fallback to /detail/{workCode} HTML (__NEXT_DATA__ & strict workCode links)
    if not candidates:
        r_html = _http_get(detail_url, _HTTP_HEADERS, requests_mod=requests_mod, timeout=timeout)
        if r_html is not None and getattr(r_html, "status_code", 0) == 200:
            raw_html = getattr(r_html, "text", "")
            next_data = _extract_next_data(raw_html)
            if next_data:
                candidates = _collect_episodes_from_json(next_data, work_code, site_base, free_only=free_only)
            if not candidates:
                parsed = parse_chapters(raw_html, detail_url, free_only=free_only)
                if parsed and parsed.get("chapter"):
                    parsed["_api_verified"] = True
                    return parsed

    best = _pick_best_episode(candidates)
    if not best:
        return None

    return {
        "chapter": best["chapter"],
        "url": best["url"],
        "_api_verified": True,
    }


def verify_chapter_free(url, chapter_id=None, requests_mod=None, timeout=25):
    """Avoid suppressing ComicWalker alerts on secondary paywall probes when INCLUDE_PAID is enabled."""
    return "free" if INCLUDE_PAID else None


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    """Strict HTML fallback: reads only __NEXT_DATA__ or links scoped strictly to this workCode."""
    clean_base = _normalize_url(base_url) or "https://comic-walker.com"
    site_base = _site_base(clean_base)
    work_code = _extract_work_code_from_url_or_html(clean_base, html)
    if not work_code:
        return None

    eff_free_only = False if INCLUDE_PAID else bool(free_only)
    next_data = _extract_next_data(html)
    if next_data:
        cands = _collect_episodes_from_json(next_data, work_code, site_base, free_only=eff_free_only)
        best = _pick_best_episode(cands)
        if best:
            return {"chapter": best["chapter"], "url": best["url"]}

    soup = BeautifulSoup(str(html or ""), "html.parser")
    prefix = f"/detail/{work_code}/episodes/"
    link_cands = []
    seen = set()
    for pos, a in enumerate(soup.find_all("a", href=True)):
        href = str(a.get("href") or "").strip()
        if prefix.lower() not in href.lower():
            continue
        m_ep = _EPISODE_CODE_RE.search(href)
        if not m_ep:
            continue
        ep_code = m_ep.group(1)
        if ep_code in seen or not _episode_belongs_to_work(ep_code, work_code):
            continue
        seen.add(ep_code)
        raw_txt = str(a.get_text(" ", strip=True) or "").strip()
        label, num_val = _format_chapter_label(raw_txt)
        if not label:
            continue
        link_cands.append({
            "code": ep_code,
            "code_num": _episode_code_sort_num(ep_code, work_code),
            "chapter": label,
            "num_val": num_val,
            "url": f"{site_base}/detail/{work_code}/episodes/{ep_code}",
            "ts": None,
            "pos": pos,
            "is_notice": bool(num_val is None and _NOTICE_TITLE_RE.search(raw_txt)),
        })

    best = _pick_best_episode(link_cands)
    if best:
        return {"chapter": best["chapter"], "url": best["url"]}
    return None


def extract_images(html, base_url):
    return []


def build_chapter_url(base_url, ch_num):
    return None
