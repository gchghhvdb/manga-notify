import os
import re
import json
import time
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse, unquote

import requests
import feedparser
from bs4 import BeautifulSoup

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
ADMIN_CHAT_ID = str(os.environ["ADMIN_CHAT_ID"])
GIST_ID = os.environ["GIST_ID"]
GIST_TOKEN = os.environ["GIST_TOKEN"]

STATE_FILE = "state.json"
GIST_API = f"https://api.github.com/gists/{GIST_ID}"
GIST_HEADERS = {
    "Authorization": f"token {GIST_TOKEN}",
    "Accept": "application/vnd.github+json",
    "User-Agent": "manga-notify-bot",
}
TG_BASE = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

SITE_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

CHAPTER_RE = re.compile(
    r"(?<![a-z])(?:chapter|chap|ch|episode|ep)[\s\-_.:#/]*(\d{1,5}(?:\.\d+)?)(?!\d)",
    re.I,
)
_DIGIT_TRANS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
INTL_CHAPTER_RE = re.compile(
    r"(?:第\s*(\d{1,5}(?:\.\d+)?)\s*[話章回]"
    r"|(?<![\d.])(\d{1,5}(?:\.\d+)?)\s*[話章回]"
    r"|제?\s*(\d{1,5}(?:\.\d+)?)\s*화"
    r"|الفصل[\s\-_.:#/]*(\d{1,5}(?:\.\d+)?)"
    r"|(?:چپتر|قسمت|فصل)[\s\-_.:#/]*(\d{1,5}(?:\.\d+)?))",
    re.I,
)
RAW_URL_NUM_RE = re.compile(
    r"(?:/raw[-_]?|[-_]raw[-_]|/)(\d{1,5}(?:\.\d+)?)(?:[-_]?raw)?/?(?:$|[?#])",
    re.I,
)
BARE_NUM_RE = re.compile(
    r"^\s*(?:no\.?\s*|#\s*)?(\d{1,5}(?:\.\d+)?)(?:\s*(?:raw|無料|new|話|화))?\s*$",
    re.I,
)


def _to_ascii_digits(text):
    return norm(text).translate(_DIGIT_TRANS)


def _match_chapter_num(text):
    s = _to_ascii_digits(text)
    m = CHAPTER_RE.search(s)
    if m:
        return m.group(1)
    m2 = INTL_CHAPTER_RE.search(s)
    if m2:
        for g in m2.groups():
            if g:
                return g
    return None

PAID_RE = re.compile(
    r"(?<![a-z])(?:lock(?:ed|s)?|padlock|coins?|coin[\s_-]*locked|premium|paywall|"
    r"early[\s_-]*access|fast[\s_-]*pass|daily[\s_-]*pass|wait[\s_-]*until[\s_-]*free|"
    r"members?[\s_-]*only|subscribers?[\s_-]*only|supporters?[\s_-]*only|"
    r"membership|vip|paid)(?![a-z])"
    r"|\b(?:unlocks?|free|public|available|releases?|opens?)\s+in\s+\d"
    r"|\bunlock\s+(?:for|with|now)\b"
    r"|\b(?:buy|purchase)\s+(?:for|with|chapter|episode|coins?)\b"
    r"|\bcoming[\s_-]*soon\b"
    r"|\b\d+\s*(?:coins?|keys?|tickets?|tokens?|points?|credits?|gems?|ink|쿠키)\b"
    r"|data-(?:locked|paid|premium|vip|is-locked|is-paid|is-premium)\s*=\s*[\"'](?:true|1|yes)[\"']"
    r"|data-(?:price|cost|coins?)\s*=\s*[\"']0*[1-9]"
    r"|data-(?:status|access|state)\s*=\s*[\"'](?:locked|paid|premium|vip|coins?|early[_-]?access|subscribers?)[\"']"
    r"|asura\+|lucide-lock|fa-lock(?!-open)|bi-lock|bi-coin|fa-coins?"
    r"|ri-lock|mdi-lock|bx-lock|ti-lock|chapter-locked|paid-chapter"
    r"|قفل(?:[\u200c\s]?شده)?|پولی|سکه|اشتراک\s*ویژه|مدفوع|مقفل|عملات|حصري"
    r"|유료|대여|소장|쿠키|미리보기|先読み|コイン|有料|鍵|berbayar|terkunci|koin"
    r"|\U0001F512|\U0001F50F|\U0001F510|\U0001FA99|\U0001F4B0|\U0001F48E|\U0001F451",
    re.I,
)

CAMEL_PAID_RE = re.compile(
    r"(?:is|chapter|chap|ep)(?:Locked|Paid|Premium|Vip)"
    r"|(?:lock|coin|padlock|crown|premium)(?:Icon|Badge|Svg|Img)"
)

OPEN_RE = re.compile(
    r"[\w-]*(?:unlocked|lock[\w-]*open|open[\w-]*lock|fa-unlock|lucide-unlock|bi-unlock)[\w-]*"
    r"|(?:scroll|body|pointer|caps|focus|grid|line|aspect|orientation)[\s_-]*lock"
    r"|data-(?:locked|paid|premium|vip|is-locked|is-paid|is-premium)\s*=\s*[\"'](?:false|0|no)[\"']"
    r"|data-(?:price|cost|coins?)\s*=\s*[\"']0+(?:\.0+)?[\"']"
    r"|aria-disabled\s*=\s*[\"']false[\"']",
    re.I,
)

HREF_RE = re.compile(r'\bhref\s*=\s*["\'][^"\']*["\']', re.I)
FULL_DATETIME_RE = re.compile(
    r"\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}[\sT]+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[A-Z]{2,4})?"
    r"|\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}[\sT]+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[A-Z]{2,4})?"
    r"|\b\d+\s*(?:sec(?:ond)?s?|min(?:ute)?s?|hours?|hrs?|days?|weeks?|months?|years?)\s+ago\b",
    re.I,
)
COUNTDOWN_RE = re.compile(
    r"(?:\b\d{1,2}\s*d(?:ays?)?\s+\d{1,2}\s*h(?:ours?|rs?)?\b"
    r"|\b\d{1,2}\s*h(?:ours?|rs?)?\s+\d{1,2}\s*m(?:in(?:ute)?s?)?\b"
    r"|\b\d{1,2}\s*:\s*\d{2}\s*:\s*\d{2}\b)(?!\s*ago\b)",
    re.I,
)
SVG_BLOCK_RE = re.compile(r"<svg\b[^>]*>.*?</svg>", re.I | re.S)
LOCK_SVG_PATH_RE = re.compile(
    r"M7\s*11V7a5\s*5\s*0\s*0[\s,]*1\s*10\s*0v4"
    r"|M16\.5\s*10\.5V6\.75a4\.5\s*4\.5\s*0\s*1[\s,]*0[\s,]*-9\s*0v3\.75"
    r"|M12\s*1\.5a5\.25\s*5\.25\s*0\s*0[\s,]*0[\s,]*-5\.25\s*5\.25v3"
    r"|M5\s*9V7a5\s*5\s*0\s*0[\s,]*1\s*10\s*0v2"
    r"|M400\s*224h-24v-72"
    r"|M144\s*144v48H304V144"
    r"|M80\s*192V144C80\s*64\.5"
    r"|M18\s*8h-1V6c0-2\.76",
    re.I,
)
SVG_OPEN_HINT_RE = re.compile(r"unlock|lock[\w-]*open|open[\w-]*lock", re.I)

CHAPTER_LIST_SELECTORS = (
    "#chapterlist",
    ".eplister",
    "ul.clstyle",
    "ul.main.version-chap",
    ".version-chap",
    ".listing-chapters_wrap",
    ".page-content-listing.single-page",
    ".list-chapters",
    ".list-chap",
    "#list-chapter",
    ".box-list-chapter",
    "ul.row-content-chapter",
    ".chapter_list",
    "#chapter_list",
    "[id*='chapter-list']",
    "[id*='chapterlist']",
    "[class*='chapter-list']",
    "[class*='chapterlist']",
    "[class*='chapters-list']",
    "[class*='episodes-list']",
)
SHORTCUT_EXCLUDE_RE = re.compile(
    r"(?:lastend|epcur|epcurlast|epcurfirst|btn-read-last|btn-read-first|"
    r"read-first|read-last|first-chapter|last-chapter|latest-btn|continue-reading|"
    r"related-series|recommendations?|popular-series|sidebar)",
    re.I,
)
CF_BLOCK_RE = re.compile(
    r"(?:just a moment|attention required|checking your browser|verify you are human|"
    r"security check|ddos-guard|cf-turnstile|challenges\.cloudflare\.com|__cf_chl_)",
    re.I,
)
PAYWALL_URL_RE = re.compile(
    r"/(?:login|log-in|signin|sign-in|auth|register|signup|subscribe|subscription|"
    r"membership|pricing|coins?|shop|store|checkout|buy|paywall|unlock|upgrade)(?:/|$)",
    re.I,
)
CHAPTER_PAYWALL_TEXT_RE = re.compile(
    r"(?:unlock this (?:chapter|episode)"
    r"|purchase this (?:chapter|episode)"
    r"|buy this (?:chapter|episode)"
    r"|buy coins? to (?:read|unlock)"
    r"|need \d+ (?:more )?(?:coins?|keys?|tickets?|tokens?|points?)"
    r"|requires? \d+ (?:coins?|keys?|tickets?|tokens?|points?)"
    r"|insufficient (?:coins?|balance|credits?)"
    r"|this (?:chapter|episode) is (?:currently )?(?:locked|paid|premium|vip|early[\s-]*access|for (?:members|subscribers|vip))"
    r"|early[\s-]*access (?:chapter|episode)"
    r"|(?:subscribers?|members?|supporters?|vip)[\s-]*only (?:chapter|episode|content)"
    r"|(?:log\s*in|sign\s*in|subscribe|upgrade) to (?:read|unlock|view|access) this (?:chapter|episode)"
    r"|you do(?:n't| not) have access to this (?:chapter|episode)"
    r"|available for free in \d"
    r"|free release in \d"
    r"|هذا الفصل (?:مقفل|مدفوع|للمشتركين)"
    r"|افتح (?:هذا )?الفصل"
    r"|این (?:چپتر|قسمت|فصل) (?:قفل|پولی|ویژه)"
    r"|برای (?:خواندن|مشاهده|باز کردن).{0,25}(?:سکه|اشتراک))",
    re.I,
)
VERIFY_BAD_IMG_RE = re.compile(
    r"(?:logo|avatar|icon|favicon|discord|patreon|ko-?fi|paypal|banner|spinner|loading|placeholder|badge|emoji|widget|\.svg(?:\?|$)|\.gif(?:\?|$)|\.ico(?:\?|$))",
    re.I,
)
JSON_OBJ_RE = re.compile(r"\{[^{}]{10,1600}\}")
JSON_CHAPTER_DOMAIN_RE = re.compile(
    r'"(?:chapter|chapter_number|chapterNumber|chap_num|chapNum|chapter_no|episode_number|'
    r'is_locked|isLocked|is_paid|isPaid|is_premium|isPremium|coin_locked|coinLocked|'
    r'coin_price|coinPrice|unlock_at|unlockAt|free_at|freeAt|public_at|publicAt|'
    r'free_release_at|freeReleaseAt|early_access_until|earlyAccessUntil|published_at|'
    r'series_id|seriesId|comic_id|comicId|manga_id|mangaId)"\s*:',
    re.I,
)
JSON_NUM_FIELD_RE = re.compile(
    r'"(?:number|chapter_number|chapterNumber|chap_num|chapNum|chapter_no|episode_number|no|num|name)"\s*:\s*"?(\d{1,5}(?:\.\d+)?)"?(?=[,\s}])'
)
JSON_TITLE_NUM_RE = re.compile(
    r'"(?:name|title|slug)"\s*:\s*"[^"]{0,80}(?:chapter|chap|ch|episode|ep)[\s\-_.:#]*(\d{1,5}(?:\.\d+)?)(?!\d)[^"]*"',
    re.I,
)
JSON_LOCK_BOOL_RE = re.compile(
    r'"(?:is_locked|locked|isLocked|is_paid|paid|isPaid|is_premium|premium|isPremium|'
    r'coin_locked|coinLocked|early_access|earlyAccess|vip_only|vipOnly|requires_coins|need_coin)"'
    r'\s*:\s*(?:true|1|"true"|"1")(?=\s*[,}])',
    re.I,
)
JSON_LOCK_PRICE_RE = re.compile(
    r'"(?:price|coin_price|coinPrice|coins|coin_cost|coinCost|cost|unlock_price|unlockPrice)"'
    r'\s*:\s*"?0*[1-9]\d*(?:\.\d+)?"?(?=\s*[,}])',
    re.I,
)
JSON_UNLOCK_TS_RE = re.compile(
    r'"(?:unlock_at|unlockAt|free_at|freeAt|public_at|publicAt|free_release_at|freeReleaseAt|'
    r'early_access_until|earlyAccessUntil|available_at|availableAt|scheduled_at|scheduledAt)"'
    r'\s*:\s*(?:"([^"\\]{8,40})"|(\d{10,13}))',
    re.I,
)
HTML_TAG_RE = re.compile(r"<[^>]+>")

THUNDER_PAID_RE = PAID_RE

THUNDER_OPEN_RE = re.compile(r"[\w-]*(?:unlocked|lock[\w-]*open)[\w-]*", re.I)
THUNDER_HREF_RE = re.compile(r'\bhref\s*=\s*["\'][^"\']*["\']', re.I)
THUNDER_DATE_RE = re.compile(
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?)\s+\d{1,2},?\s+\d{2,4}"
    r"|\b\d{1,2}\s+(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?),?\s+\d{2,4}\b"
    r"|\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}\b"
    r"|\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b"
    r"|\b\d+\s+(?:sec(?:ond)?s?|min(?:ute)?s?|hours?|days?|weeks?|months?|years?)\s+ago\b",
    re.I,
)

DOWNLOAD_SITES = (
    "asura",
    "omega",
    "vortex",
    "templetoons",
    "templecomic",
    "naver.com",
    "thunderscans",
    "rawkuma",
    "asterscans",
    "kingofshojo",
    "gomuraw",
)


def norm(s):
    return unicodedata.normalize("NFKC", str(s or ""))


HARD_PAID_ATTR_RE = re.compile(
    r'data-(?:locked|paid|premium|vip|is-locked|is-paid|is-premium)\s*=\s*["\'](?:true|1|yes)["\']'
    r'|data-(?:price|cost|coins?)\s*=\s*["\']0*[1-9]\d*(?:\.\d+)?["\']'
    r'|data-(?:status|access|state)\s*=\s*["\'](?:locked|paid|premium|vip|coins?|early[_-]?access|subscribers?)["\']'
    r'|aria-disabled\s*=\s*["\']true["\']',
    re.I,
)


def is_http_url(url):
    return isinstance(url, str) and bool(re.match(r"^https?://", url.strip(), re.I))


def _strip_series_title(text, series_title="", series_url=""):
    title = norm(series_title).strip()
    variants = []
    if len(title) >= 3:
        variants.append(title)
        slug_from_title = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        if len(slug_from_title) >= 3:
            variants.extend([slug_from_title, slug_from_title.replace("-", "_")])
    if series_url:
        try:
            url_slug = unquote(urlparse(str(series_url)).path).rstrip("/").split("/")[-1].strip()
        except Exception:
            url_slug = ""
        if len(url_slug) >= 4:
            variants.extend([url_slug, url_slug.replace("-", " "), url_slug.replace("-", "_")])
    seen = set()
    for v in sorted(variants, key=len, reverse=True):
        vl = v.lower()
        if vl in seen:
            continue
        seen.add(vl)
        text = re.sub(re.escape(v), " ", text, flags=re.I)
    return text


def _has_lock_svg(html_fragment):
    for m in SVG_BLOCK_RE.finditer(html_fragment):
        svg = m.group(0)
        if SVG_OPEN_HINT_RE.search(svg):
            continue
        if LOCK_SVG_PATH_RE.search(svg):
            return True
    return False


def _has_visible_countdown(html_or_text):
    visible = norm(HTML_TAG_RE.sub(" ", str(html_or_text)))
    visible = FULL_DATETIME_RE.sub(" ", visible)
    return bool(COUNTDOWN_RE.search(visible))


def looks_paid(text, series_title="", series_url=""):
    raw = str(text or "")
    cleaned = HREF_RE.sub("", raw)
    cleaned = _strip_series_title(cleaned, series_title=series_title, series_url=series_url)
    cleaned = OPEN_RE.sub(" ", cleaned)
    if PAID_RE.search(cleaned):
        return True
    if CAMEL_PAID_RE.search(cleaned):
        return True
    if "<svg" in raw.lower() and _has_lock_svg(raw):
        return True
    if _has_visible_countdown(cleaned):
        return True
    return False


def _unescape_embedded_json(text):
    s = str(text or "")
    s = (
        s.replace(r"\u002F", "/")
        .replace(r"\u002f", "/")
        .replace(r"\u0026", "&")
        .replace(r"\u003d", "=")
        .replace(r"\u003D", "=")
    )
    for _ in range(3):
        prev = s
        s = s.replace(r'\\"', '"').replace(r'\"', '"').replace(r"\/", "/")
        if s == prev:
            break
    return s

def _parse_timestamp(iso_str=None, epoch_str=None):
    if epoch_str:
        try:
            val = int(epoch_str)
            return val / 1000.0 if val >= 10**12 else float(val)
        except Exception:
            return None
    if iso_str:
        s = iso_str.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        s = re.sub(r"(\.\d{6})\d+", r"\1", s)
        try:
            dt = datetime.fromisoformat(s)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except Exception:
            return None
    return None


def _extract_json_chapter_locks(html, now_ts=None):
    """Extract chapter numbers marked locked/paid/coin-priced/future-unlock inside embedded JSON or Next.js RSC scripts."""
    if not html or "{" not in html:
        return set()
    now = float(time.time() if now_ts is None else now_ts)
    scripts = re.findall(r"<script\b[^>]*>(.*?)</script>", str(html), flags=re.I | re.S)
    blob = _unescape_embedded_json("\n".join(scripts) if scripts else str(html))
    locked = set()
    for m in JSON_OBJ_RE.finditer(blob):
        obj = m.group(0)
        if not JSON_CHAPTER_DOMAIN_RE.search(obj):
            continue
        is_locked = bool(JSON_LOCK_BOOL_RE.search(obj) or JSON_LOCK_PRICE_RE.search(obj))
        if not is_locked:
            for tm in JSON_UNLOCK_TS_RE.finditer(obj):
                ts = _parse_timestamp(tm.group(1), tm.group(2))
                if ts is not None and ts > now + 60:
                    is_locked = True
                    break
        if not is_locked:
            continue
        nm = JSON_NUM_FIELD_RE.search(obj) or JSON_TITLE_NUM_RE.search(obj)
        if not nm:
            continue
        try:
            locked.add(float(nm.group(1)))
        except Exception:
            continue
    return locked


def _is_in_excluded_section(el, root):
    cur = el.parent
    while cur is not None and cur is not root and getattr(cur, "name", None) not in ("body", "html", "main", "[document]"):
        tag_name = (cur.name or "").lower()
        cls_id = " ".join(
            [str(cur.get("id") or "")] + [str(c) for c in (cur.get("class") or [])]
        )
        if tag_name in ("header", "footer", "nav", "aside") or (cls_id and SHORTCUT_EXCLUDE_RE.search(cls_id)):
            if len(cur.find_all("a")) < 4 or tag_name in ("header", "footer", "nav", "aside"):
                return True
        cur = cur.parent
    return False


def _find_chapter_list_container(soup):
    best = None
    best_score = -1
    for sel in CHAPTER_LIST_SELECTORS:
        try:
            matches = soup.select(sel)
        except Exception:
            matches = []
        for found in matches:
            a_count = len(found.find_all("a"))
            has_text_ch = bool(_match_chapter_num(found.get_text(" ", strip=True)[:800]))
            if a_count == 0 and not has_text_ch:
                continue
            score = a_count * 10 + (1 if has_text_ch else 0)
            if score > best_score:
                best = found
                best_score = score
        if best is not None and best_score >= 20:
            return best
    return best


def has_hard_paid_marker(href, row_html):
    low = (href or "").strip().lower()
    if not low or low == "#" or low.startswith("javascript:"):
        return True
    cleaned = HREF_RE.sub("", str(row_html))
    return bool(HARD_PAID_ATTR_RE.search(cleaned))


def extract_chapter_number(label):
    num = _match_chapter_num(label)
    if not num:
        return None
    try:
        return float(num)
    except Exception:
        return None


def build_chapter_url(base_url, ch_num):
    base_str = str(base_url or "")
    clean_num = str(ch_num).strip()
    if not base_str or not clean_num:
        return None
    low = base_str.lower()
    if "rawkuma" in low:
        return None
    if "naver.com" in low and re.search(r"([?&]no=)(\d+)", base_str, re.I):
        return re.sub(
            r"([?&]no=)(\d+)",
            lambda m: f"{m.group(1)}{clean_num}",
            base_str,
            count=1,
            flags=re.I,
        )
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


def load_state():
    r = requests.get(GIST_API, headers=GIST_HEADERS, timeout=30)
    r.raise_for_status()
    payload = r.json()
    files = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(files, dict):
        raise ValueError("Gist response missing files object")

    file_obj = files.get(STATE_FILE)
    if not isinstance(file_obj, dict):
        return {"series": {}, "subscribers": []}

    if file_obj.get("truncated") and file_obj.get("raw_url"):
        raw_r = requests.get(file_obj["raw_url"], headers=GIST_HEADERS, timeout=30)
        raw_r.raise_for_status()
        raw_text = raw_r.text
    else:
        raw_text = file_obj.get("content") or ""

    if not raw_text.strip():
        return {"series": {}, "subscribers": []}

    state = json.loads(raw_text)
    if not isinstance(state, dict):
        raise ValueError("Invalid state.json payload")
    if not isinstance(state.get("series"), dict):
        state["series"] = {}
    if not isinstance(state.get("subscribers"), list):
        state["subscribers"] = []
    state["subscribers"] = [str(x) for x in state["subscribers"]]
    return state


def save_state(state):
    body = {
        "files": {
            STATE_FILE: {
                "content": json.dumps(state, ensure_ascii=False, indent=2)
            }
        }
    }
    r = requests.patch(GIST_API, headers=GIST_HEADERS, json=body, timeout=30)
    r.raise_for_status()


def merge_and_save_state(series_updates, dead_subscribers):
    """
    Reloads the latest state.json from Gist right before saving and merges ONLY
    chapter-check updates + dead subscriber removals so concurrent edits from
    worker.js (folders, edits, member approvals, notify prefs) are never lost.
    """
    if not series_updates and not dead_subscribers:
        return

    fresh = load_state()
    fresh_series = fresh.get("series")
    if not isinstance(fresh_series, dict):
        fresh_series = {}
        fresh["series"] = fresh_series

    changed = False

    for key, upd in (series_updates or {}).items():
        if key not in fresh_series or not isinstance(fresh_series[key], dict):
            continue
        cur = fresh_series[key]
        if cur.get("url") != upd.get("expected_url"):
            # Admin changed this series URL while check_manga was running; keep admin's edit intact.
            continue
        for field, val in (upd.get("fields") or {}).items():
            if cur.get(field) != val:
                cur[field] = val
                changed = True

    if dead_subscribers:
        dead_set = {str(x) for x in dead_subscribers}
        old_subs = [str(x) for x in fresh.get("subscribers", [])]
        new_subs = [c for c in old_subs if c not in dead_set]
        if len(new_subs) != len(old_subs):
            fresh["subscribers"] = new_subs
            changed = True

    if changed:
        save_state(fresh)


def tg_post(method, payload):
    body = dict(payload)
    if method == "sendMessage" and isinstance(body.get("text"), str) and len(body["text"]) > 4096:
        body["text"] = body["text"][:4093] + "..."
    for attempt in range(2):
        try:
            r = requests.post(f"{TG_BASE}/{method}", json=body, timeout=30)
            data = r.json()
        except Exception as e:
            print(f"[tg] {method} request error: {e}")
            return "error"
        if not isinstance(data, dict):
            return "error"
        if data.get("ok"):
            return "ok"
        code = data.get("error_code")
        if code == 429 and attempt == 0:
            retry_after = (data.get("parameters") or {}).get("retry_after", 2)
            try:
                wait_s = min(max(float(retry_after), 1.0), 30.0)
            except Exception:
                wait_s = 2.0
            time.sleep(wait_s)
            continue
        desc = str(data.get("description", "")).lower()
        if (
            code == 403
            or "chat not found" in desc
            or "bot was blocked" in desc
            or "user is deactivated" in desc
        ):
            return "remove"
        print(f"[tg] {method} failed ({code}): {data.get('description', '')}")
        return "error"
    return "error"


def send_message(chat_id, text):
    return tg_post(
        "sendMessage",
        {"chat_id": str(chat_id), "text": text, "disable_web_page_preview": True},
    )


def send_long(chat_id, text):
    limit = 3500
    while text:
        part = text[:limit]
        text = text[limit:]
        send_message(chat_id, part)
        time.sleep(0.2)


def chapter_buttons(url):
    if not is_http_url(url):
        return None
    rows = [
        [{"text": "📖 مطالعه", "url": url}]
    ]
    host = urlparse(url).netloc.lower()
    if any(site in host for site in DOWNLOAD_SITES):
        action_row = [{"text": "📥 دانلود چپتر", "callback_data": "dl:asura"}]
        if build_chapter_url(url, "1"):
            action_row.append({"text": "🔍 سرچ چپتر", "callback_data": "search:ch"})
        rows.append(action_row)
    else:
        rows.append([
            {"text": "📩 درخواست آپلود به ادمین", "callback_data": "req:start"},
        ])
    return {"inline_keyboard": rows}


def get_chapter_recipients(state, series_key):
    subscribers = [str(x) for x in state.get("subscribers", [])]
    user_prefs = state.get("user_prefs")
    if not isinstance(user_prefs, dict):
        user_prefs = {}
    approved_users = state.get("approved_users")
    enforce_approved = isinstance(approved_users, dict)

    target_key = str(series_key)
    recipients = []
    seen = set()

    for uid in subscribers:
        if not uid or uid in seen:
            continue
        seen.add(uid)

        if enforce_approved and uid != ADMIN_CHAT_ID and uid not in approved_users:
            continue

        pref = user_prefs.get(uid)
        if isinstance(pref, dict):
            mode = pref.get("mode", "all")
            if mode == "mute":
                continue
            if mode == "selected":
                raw_series = pref.get("series")
                wanted = [str(k) for k in raw_series] if isinstance(raw_series, list) else []
                if target_key not in wanted:
                    continue

        recipients.append(uid)

    return recipients


def broadcast_chapter(subscribers, text, poster_file_id=None, url=None):
    dead = []
    markup = chapter_buttons(url) if url else None

    for chat_id in subscribers:
        payload = {"chat_id": str(chat_id)}
        if markup:
            payload["reply_markup"] = markup

        result = "error"

        if poster_file_id and len(text) <= 1024:
            result = tg_post(
                "sendPhoto",
                {**payload, "photo": poster_file_id, "caption": text},
            )

        if result == "error":
            result = tg_post("sendMessage", {**payload, "text": text})

        if result == "remove":
            dead.append(str(chat_id))

        time.sleep(0.05)

    return dead


def _all_paid_result(allow_status):
    return {"_all_paid": True} if allow_status else None


def parse_thunderscans_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    soup = BeautifulSoup(norm(html), "html.parser")
    container = (
        soup.select_one("#chapterlist")
        or soup.select_one(".eplister")
        or soup.select_one("ul.clstyle")
    )
    if not container:
        return None

    json_locked = _extract_json_chapter_locks(html)
    cands = []
    for li in container.find_all("li"):
        a = None
        for link in li.find_all("a"):
            cls = " ".join(link.get("class") or []).lower()
            if "dload" in cls:
                continue
            a = link
            break

        href = (a.get("href") or "").strip() if a else ""
        num = None
        data_num = (li.get("data-num") or "").strip()
        if data_num and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]+)?", data_num):
            num = data_num

        chap_el = li.select_one(".chapternum")
        chap_text = (
            norm(chap_el.get_text(" ", strip=True))
            if chap_el
            else norm((a or li).get_text(" ", strip=True))
        )
        if not num:
            m = CHAPTER_RE.search(chap_text) or CHAPTER_RE.search(href)
            if not m:
                continue
            num = m.group(1)

        num_val = float(num)
        li_html = str(li)
        hard_paid = has_hard_paid_marker(href, li_html) or (num_val in json_locked)
        paid = hard_paid or looks_paid(li_html, series_title=series_title, series_url=base_url)

        if not paid:
            raw_text = norm(li.get_text(" ", strip=True))
            for dt_el in li.select(".chapterdate, .dt, time"):
                dt_txt = norm(dt_el.get_text(" ", strip=True))
                if dt_txt:
                    raw_text = raw_text.replace(dt_txt, " ")
            raw_text = THUNDER_DATE_RE.sub(" ", raw_text)
            raw_text = CHAPTER_RE.sub(" ", raw_text, count=1).strip()
            if re.fullmatch(r"[0-9]{1,4}", raw_text) and int(raw_text) > 0:
                paid = True

        full_url = urljoin(base_url, href) if href and href != "#" and not href.lower().startswith("javascript:") else base_url
        cands.append((num_val, num, full_url, paid, hard_paid))

    if not cands:
        return None

    if free_only:
        if any(not c[3] for c in cands):
            cands = [c for c in cands if not c[3]]
        elif all(c[4] for c in cands) or len(cands) <= 8:
            return _all_paid_result(allow_status)

    best = max(cands, key=lambda x: x[0])
    return {"chapter": f"Chapter {best[1]}", "url": best[2]}


def _climb_chapter_row(a, stop_root):
    row_el = a
    cur = a.parent
    for _ in range(3):
        if cur is None or cur is stop_root or getattr(cur, "name", None) not in ("li", "div", "article", "tr", "section"):
            break
        links = cur.find_all("a")
        if len(links) > 3:
            break
        chap_links = [
            lk for lk in links
            if "dload" not in " ".join(lk.get("class") or []).lower()
        ]
        if len(chap_links) > 2:
            break
        if len(norm(cur.get_text(" ", strip=True))) > 320:
            break
        row_el = cur
        cur = cur.parent
    return row_el


def _collect_chapters_from_root(root, base_url, slug, has_slug, series_title, is_dedicated_list):
    by_key = {}
    paid_signals = {}
    non_link_locked = {}

    for a in root.find_all("a"):
        cls = " ".join(a.get("class") or []).lower()
        if "dload" in cls:
            continue
        if _is_in_excluded_section(a, root):
            continue

        href = (a.get("href") or "").strip()
        decoded_href = unquote(href)
        low = decoded_href.lower()
        is_dead_href = (not low) or low == "#" or low.startswith("javascript:")
        full_url = urljoin(base_url, href) if not is_dead_href else base_url
        if not is_dead_href:
            p_full = urlparse(full_url)
            p_base = urlparse(base_url)
            if (
                p_full.netloc.lower() == p_base.netloc.lower()
                and unquote(p_full.path).rstrip("/") == unquote(p_base.path).rstrip("/")
            ):
                continue

        slug_match = bool(has_slug and (slug in low or slug in href.lower()))
        row_el = _climb_chapter_row(a, root)
        a_text = norm(a.get_text(" ", strip=True))
        row_text = norm(row_el.get_text(" ", strip=True))

        if (
            not is_dedicated_list
            and not is_dead_href
            and has_slug
            and not slug_match
            and "chapter" not in low
            and not _match_chapter_num(low)
            and not INTL_CHAPTER_RE.search(_to_ascii_digits(a_text))
        ):
            continue

        data_num = (row_el.get("data-num") or a.get("data-num") or "").strip()
        if data_num and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]+)?", data_num):
            num = data_num
        else:
            num = (
                _match_chapter_num(a_text)
                or _match_chapter_num(row_text)
                or _match_chapter_num(decoded_href)
            )
            if not num and (is_dedicated_list or slug_match):
                bm = BARE_NUM_RE.match(_to_ascii_digits(a_text))
                if bm:
                    num = bm.group(1)
                elif not is_dead_href:
                    rm = RAW_URL_NUM_RE.search(decoded_href)
                    if rm:
                        num = rm.group(1)
            if not num:
                continue

        if is_dead_href and not (a_text or row_text):
            continue

        num_val = float(num)
        row_html = str(row_el)
        hard_paid = has_hard_paid_marker(href, row_html)
        is_paid = hard_paid or looks_paid(row_html, series_title=series_title, series_url=base_url)

        if is_paid and (slug_match or is_dead_href or is_dedicated_list):
            prev_hp = paid_signals.get(num_val, False)
            paid_signals[num_val] = prev_hp or hard_paid

        cand_key = (slug_match, num_val)
        existing = by_key.get(cand_key)
        if existing:
            existing[3] = existing[3] or is_paid
            existing[4] = existing[4] or hard_paid
            if existing[2] == base_url and full_url != base_url:
                existing[2] = full_url
        else:
            by_key[cand_key] = [num_val, num, full_url, is_paid, hard_paid]

    for el in root.find_all(["li", "div", "button"]):
        if el.find("a") or len(el.find_all(["li", "div"])) > 6:
            continue
        if _is_in_excluded_section(el, root):
            continue
        el_text = norm(el.get_text(" ", strip=True))
        if not el_text or len(el_text) > 220:
            continue
        num = _match_chapter_num(el_text)
        if not num:
            continue
        num_val = float(num)
        el_html = str(el)
        if has_hard_paid_marker("", el_html) and (is_dedicated_list or looks_paid(el_html, series_title=series_title, series_url=base_url)):
            el_paid = looks_paid(el_html, series_title=series_title, series_url=base_url) or bool(HARD_PAID_ATTR_RE.search(el_html))
            if el_paid:
                paid_signals[num_val] = True
                non_link_locked[num_val] = num

    return by_key, paid_signals, non_link_locked


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    if "thunderscans" in urlparse(base_url).netloc.lower():
        res = parse_thunderscans_chapters(
            html, base_url, free_only=free_only, series_title=series_title, allow_status=True
        )
        if res:
            if res.get("_all_paid"):
                return _all_paid_result(allow_status)
            return res

    soup = BeautifulSoup(norm(html), "html.parser")
    slug = unquote(urlparse(base_url).path).rstrip("/").split("/")[-1].lower()
    has_slug = bool(slug and len(slug) >= 4)

    container = _find_chapter_list_container(soup)
    by_key, paid_signals, non_link_locked = ({}, {}, {})
    if container is not None:
        by_key, paid_signals, non_link_locked = _collect_chapters_from_root(
            container, base_url, slug, has_slug, series_title, is_dedicated_list=True
        )

    if not by_key and not non_link_locked:
        by_key, paid_signals, non_link_locked = _collect_chapters_from_root(
            soup, base_url, slug, has_slug, series_title, is_dedicated_list=False
        )
    elif container is not None:
        # Also pick up locked non-slug signals from the page only if same container already holds chapters
        pass

    has_slug_matches = any(k[0] for k in by_key)
    by_num = {}
    for (is_match, num_val), vals in by_key.items():
        if has_slug_matches and not is_match:
            continue
        by_num[num_val] = list(vals)

    # Propagate lock status from dead/hash href rows & locked non-<a> rows sharing the same chapter number
    for num_val, is_hp in paid_signals.items():
        if num_val in by_num:
            by_num[num_val][3] = True
            by_num[num_val][4] = by_num[num_val][4] or is_hp

    # Cross-check embedded JSON / Next.js RSC chapter lock metadata
    json_locked = _extract_json_chapter_locks(html)
    for num_val in json_locked:
        if num_val in by_num:
            by_num[num_val][3] = True
            by_num[num_val][4] = True

    if not by_num and non_link_locked:
        if free_only:
            return _all_paid_result(allow_status)
        best_nv = max(non_link_locked)
        return {"chapter": f"Chapter {non_link_locked[best_nv]}", "url": base_url}

    cands = [tuple(v) for v in by_num.values()]
    if not cands:
        return None

    if free_only:
        if any(not c[3] for c in cands):
            cands = [c for c in cands if not c[3]]
        elif all(c[4] for c in cands) or len(cands) <= 8:
            return _all_paid_result(allow_status)

    best = max(cands, key=lambda x: x[0])
    return {"chapter": f"Chapter {best[1]}", "url": best[2]}


def _is_cf_challenge(html_text, title=""):
    if CF_BLOCK_RE.search(title or ""):
        return True
    if html_text and len(html_text) < 45000 and CF_BLOCK_RE.search(html_text[:8000]):
        return True
    return False


def _count_reader_images(soup):
    count = 0
    for img in soup.find_all("img"):
        if img.find_parent(["header", "footer", "nav", "aside"]):
            continue
        src = ""
        for attr in ("data-src", "data-lazy-src", "data-original", "src"):
            val = (img.get(attr) or "").strip()
            if val and not val.startswith("data:"):
                src = val
                break
        if not src or VERIFY_BAD_IMG_RE.search(src.rsplit("/", 1)[-1]):
            continue
        if src.startswith(("http://", "https://", "/")):
            count += 1
    return count


def verify_chapter_free(url, series_title="", series_url=""):
    """Live pre-broadcast check for a newly detected chapter URL.
    Returns 'free', 'locked', or 'unknown' (never blocks on Cloudflare or transient errors).
    """
    if not is_http_url(url):
        return "unknown"
    parsed = urlparse(url)
    if "naver.com" in parsed.netloc.lower():
        return "free"
    if PAYWALL_URL_RE.search(parsed.path or ""):
        return "locked"

    try:
        from curl_cffi import requests as creq
        headers = dict(SITE_HEADERS)
        if series_url and is_http_url(series_url):
            headers["Referer"] = series_url
        r = creq.get(
            url,
            headers=headers,
            impersonate="chrome124",
            timeout=25,
            allow_redirects=True,
        )
    except Exception:
        return "unknown"

    if r.status_code in (401, 402):
        return "locked"
    final_url = str(getattr(r, "url", "") or url)
    if PAYWALL_URL_RE.search(urlparse(final_url).path or ""):
        return "locked"
    if r.status_code != 200 or not r.text:
        return "unknown"

    html = r.text
    soup = BeautifulSoup(norm(html), "html.parser")
    page_title = soup.title.get_text(" ", strip=True) if soup.title else ""
    if _is_cf_challenge(html, page_title):
        return "unknown"

    img_count = _count_reader_images(soup)
    if img_count >= 2:
        return "free"

    ch_num = extract_chapter_number(url)
    if ch_num is not None and ch_num in _extract_json_chapter_locks(html):
        return "locked"

    for junk in soup.select(
        "script, style, noscript, header, footer, nav, aside, "
        "#comments, .comments, #disqus_thread, [hidden], [aria-hidden='true']"
    ):
        junk.decompose()
    visible = _strip_series_title(
        norm(soup.get_text(" ", strip=True)),
        series_title=series_title,
        series_url=series_url or url,
    )
    if CHAPTER_PAYWALL_TEXT_RE.search(visible):
        return "locked"
    return "unknown"


def _fetch_rss_latest(url, free_only=True, series_title=""):
    r = requests.get(url, headers=SITE_HEADERS, timeout=25)
    if r.status_code != 200 or not r.content:
        return None
    feed = feedparser.parse(r.content)
    entries = getattr(feed, "entries", None)
    if not entries:
        return None
    for entry in entries[:20]:
        chapter = norm(entry.get("title") or "").strip()
        link = norm(entry.get("link") or "").strip()
        if not chapter or not link:
            continue
        if free_only:
            tags_txt = " ".join(
                str(t.get("term") or t.get("label") or "")
                for t in (entry.get("tags") or [])
                if isinstance(t, dict)
            )
            summary_txt = norm(entry.get("summary") or entry.get("description") or "")
            combined = f"{chapter} {tags_txt} {summary_txt[:300]}"
            if looks_paid(combined, series_title=series_title, series_url=url):
                continue
        return {"chapter": chapter, "url": link}
    return None


def m_rss(series):
    return _fetch_rss_latest(
        series["url"],
        free_only=series.get("free_only", True),
        series_title=series.get("title", ""),
    )


def m_rss_guess(series):
    base = series["url"].rstrip("/")
    free_only = series.get("free_only", True)
    title = series.get("title", "")
    for suffix in ("/feed", "/feed/"):
        res = _fetch_rss_latest(base + suffix, free_only=free_only, series_title=title)
        if res:
            return res
    return None


def m_html(series):
    from curl_cffi import requests as creq
    parsed = urlparse(series["url"])
    origin = f"{parsed.scheme}://{parsed.netloc}/" if parsed.scheme and parsed.netloc else ""
    for idx, fp in enumerate(("chrome124", "chrome131", "safari17_0")):
        headers = dict(SITE_HEADERS)
        if idx > 0 and origin:
            headers["Referer"] = origin
        try:
            r = creq.get(
                series["url"],
                headers=headers,
                impersonate=fp,
                timeout=30,
            )
        except Exception:
            continue
        if r.status_code in (404, 410):
            return None
        if r.status_code in (403, 429, 503):
            continue
        if r.status_code != 200 or not r.text:
            return None
        if _is_cf_challenge(r.text):
            continue
        return parse_chapters(
            r.text,
            series["url"],
            series.get("free_only", True),
            series_title=series.get("title", ""),
            allow_status=True,
        )
    return None


def m_naver(series):
    m = re.search(r"titleId=(\d+)", series["url"])
    if not m:
        return None
    title_id = m.group(1)
    r = requests.get(
        f"https://comic.naver.com/api/article/list?titleId={title_id}&page=1",
        headers={"Accept": "application/json", "Accept-Language": "ko,en;q=0.9"},
        timeout=30,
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


def m_madara(series):
    from curl_cffi import requests as creq
    base = series["url"].rstrip("/")
    headers = dict(SITE_HEADERS)
    headers["X-Requested-With"] = "XMLHttpRequest"
    headers["Referer"] = series["url"]
    r = creq.post(
        base + "/ajax/chapters/",
        headers=headers,
        impersonate="chrome124",
        timeout=30,
    )
    if r.status_code != 200 or not r.text.strip():
        return None
    return parse_chapters(
        r.text,
        series["url"],
        series.get("free_only", True),
        series_title=series.get("title", ""),
        allow_status=True,
    )


def m_browser(series, page):
    title = ""
    free_only = series.get("free_only", True)
    series_title = series.get("title", "")
    page.goto(series["url"], wait_until="domcontentloaded", timeout=60000)

    for step in range(6):
        page.wait_for_timeout(4500 if step == 0 else 5000)
        title = page.title() or ""
        html = page.content() or ""
        if _is_cf_challenge(html, title):
            if step == 4:
                try:
                    page.goto(series["url"], wait_until="domcontentloaded", timeout=60000)
                except Exception:
                    pass
            continue
        if step >= 1:
            try:
                page.evaluate("() => window.scrollBy(0, 1800)")
                page.wait_for_timeout(1200)
                html = page.content() or html
            except Exception:
                pass
        result = parse_chapters(
            html, series["url"], free_only, series_title=series_title, allow_status=True
        )
        if result:
            return result
        if step == 3:
            try:
                page.goto(series["url"], wait_until="domcontentloaded", timeout=60000)
            except Exception:
                pass
    raise Exception("no chapters, page title: " + title[:40])


CHEAP_METHODS = [
    ("rss", m_rss),
    ("naver", m_naver),
    ("html", m_html),
    ("madara", m_madara),
    ("rss_guess", m_rss_guess),
]

METHOD_MAP = dict(CHEAP_METHODS)


def try_cheap(series):
    order = list(CHEAP_METHODS)
    known = series.get("method")

    if known and known in METHOD_MAP:
        order = [(known, METHOD_MAP[known])] + [x for x in order if x[0] != known]
    elif "rss" not in series["url"].lower() and "feed" not in series["url"].lower():
        order = [x for x in order if x[0] != "rss"] + [("rss", m_rss)]

    errors = []
    for name, func in order:
        try:
            result = func(series)
            if result:
                return result, name, errors
        except Exception as e:
            errors.append(f"{name}: {str(e)[:60]}")
    return None, None, errors


def apply_result(state, key, series, result, method, report, series_updates, dead_subscribers):
    title = series.get("title", key)
    fields = {"fail_count": 0, "method": method}
    series["fail_count"] = 0
    series["method"] = method

    if isinstance(result, dict) and result.get("_all_paid"):
        prev_status = series.get("last_status")
        series["last_status"] = "all_locked"
        fields["last_status"] = "all_locked"
        series_updates[key] = {"expected_url": series.get("url"), "fields": fields}
        if prev_status != "all_locked":
            report.append(f"LOCKED | {title} | all chapters locked/paid | {method}")
        else:
            report.append(f"OK | {title} | all locked | {method}")
        return

    if series.get("last_status") == "all_locked":
        series["last_status"] = "ok"
        fields["last_status"] = "ok"

    if series.get("last_chapter") is None:
        now = int(time.time())
        series["last_chapter"] = result["chapter"]
        series["last_url"] = result["url"]
        series["updated_at"] = now
        fields.update({
            "last_chapter": result["chapter"],
            "last_url": result["url"],
            "updated_at": now,
        })
        series_updates[key] = {"expected_url": series.get("url"), "fields": fields}
        report.append(f"SEEDED | {title} | {result['chapter']} | {method}")
        return

    old_num = extract_chapter_number(series["last_chapter"])
    new_num = extract_chapter_number(result["chapter"])
    if old_num is not None and new_num is not None and new_num <= old_num:
        if new_num == old_num and (
            result["url"] != series.get("url") or not series.get("last_url")
        ):
            series["last_url"] = result["url"]
            fields["last_url"] = result["url"]
        series_updates[key] = {"expected_url": series.get("url"), "fields": fields}
        report.append(f"OK | {title} | {method}")
        return

    if result["chapter"] != series["last_chapter"]:
        if series.get("free_only", True) and result.get("url") and result["url"] != series.get("url"):
            verdict = verify_chapter_free(
                result["url"], series_title=title, series_url=series.get("url", "")
            )
            if verdict == "locked":
                prev_locked = series.get("last_locked_chapter")
                series["last_locked_chapter"] = result["chapter"]
                fields["last_locked_chapter"] = result["chapter"]
                series_updates[key] = {"expected_url": series.get("url"), "fields": fields}
                if prev_locked != result["chapter"]:
                    report.append(f"LOCKED | {title} | {result['chapter']} | paywall verified | {method}")
                else:
                    report.append(f"OK | {title} | locked {result['chapter']} | {method}")
                return

        if series.get("last_locked_chapter"):
            series["last_locked_chapter"] = None
            fields["last_locked_chapter"] = None

        text = f"New chapter\n\n{title}\n{result['chapter']}"
        recipients = get_chapter_recipients(state, key)

        dead = (
            broadcast_chapter(
                recipients,
                text,
                series.get("poster_file_id"),
                result["url"],
            )
            if recipients
            else []
        )

        if dead:
            dead_subscribers.update(str(c) for c in dead)
            state["subscribers"] = [
                c for c in state["subscribers"] if str(c) not in dead_subscribers
            ]

        now = int(time.time())
        series["last_chapter"] = result["chapter"]
        series["last_url"] = result["url"]
        series["updated_at"] = now
        fields.update({
            "last_chapter": result["chapter"],
            "last_url": result["url"],
            "updated_at": now,
        })
        series_updates[key] = {"expected_url": series.get("url"), "fields": fields}
        report.append(f"NEW | {title} | {result['chapter']} | {method}")
    else:
        if result["url"] != series.get("url") or not series.get("last_url"):
            series["last_url"] = result["url"]
            fields["last_url"] = result["url"]
        series_updates[key] = {"expected_url": series.get("url"), "fields": fields}
        report.append(f"OK | {title} | {method}")


def check_manga(state):
    series_map = state["series"]
    report = []
    pending = []
    series_updates = {}
    dead_subscribers = set()

    for key, series in series_map.items():
        if not isinstance(series, dict) or not isinstance(series.get("url"), str) or not series["url"].strip():
            continue
        result, method, errors = try_cheap(series)
        if result:
            apply_result(state, key, series, result, method, report, series_updates, dead_subscribers)
        else:
            pending.append((key, series, errors))

    if pending:
        handled_keys = set()
        try:
            from camoufox.sync_api import Camoufox
            with Camoufox(headless=True, geoip=True) as browser:
                page = browser.new_page()
                try:
                    for key, series, errors in pending:
                        title = series.get("title", key)
                        try:
                            result = m_browser(series, page)
                        except Exception as e:
                            result = None
                            errors.append(f"browser: {str(e)[:60]}")
                        if result:
                            apply_result(state, key, series, result, "browser", report, series_updates, dead_subscribers)
                        else:
                            new_fail = series.get("fail_count", 0) + 1
                            series["fail_count"] = new_fail
                            series_updates[key] = {
                                "expected_url": series.get("url"),
                                "fields": {"fail_count": new_fail},
                            }
                            report.append(f"FAILED | {title} | {' / '.join(errors[-2:])}")
                        handled_keys.add(key)
                finally:
                    try:
                        page.close()
                    except Exception:
                        pass
        except Exception as e:
            for key, series, errors in pending:
                if key in handled_keys:
                    continue
                new_fail = series.get("fail_count", 0) + 1
                series["fail_count"] = new_fail
                series_updates[key] = {
                    "expected_url": series.get("url"),
                    "fields": {"fail_count": new_fail},
                }
                report.append(f"FAILED | {series.get('title', key)} | no browser: {str(e)[:60]}")

    important = [line for line in report if not line.startswith("OK | ")]

    if important:
        send_long(ADMIN_CHAT_ID, "Check report\n\n" + "\n".join(important))

    return series_updates, dead_subscribers


def run():
    state = load_state()
    series_updates, dead_subscribers = check_manga(state)
    merge_and_save_state(series_updates, dead_subscribers)


if __name__ == "__main__":
    run()
