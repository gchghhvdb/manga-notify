"""Shared parsing, lock-classification, and chapter-image helpers used by site adapters."""
import html as html_lib
import json
import re
import time
import unicodedata
from datetime import datetime, timezone
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup

# Lookbehind (?<![a-z0-9]) prevents random file IDs (e.g. Google Drive '9eP671') from matching 'ep671'.
CHAPTER_RE = re.compile(
    r"(?<![a-z0-9])(?:chapter|chap|ch|episode|ep)[\s\-_.:#/]*(\d{1,5}(?:\.\d+)?)(?!\d)",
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

# File hosts and direct archive downloads that must never be mistaken for chapter links.
OFF_DOMAIN_DOWNLOAD_RE = re.compile(
    r"(?:drive\.google\.com|docs\.google\.com|mega\.nz|mega\.co\.nz|mediafire\.com|"
    r"dropbox\.com|pixeldrain\.com|terabox\.|1fichier\.com|workupload\.com|gofile\.io|"
    r"discord\.gg|discord\.com|patreon\.com|ko-?fi\.com|paypal\.com|twitter\.com|x\.com|"
    r"instagram\.com|facebook\.com|t\.me/|export=download|\.(?:zip|rar|7z|cbz|cbr|pdf|apk)(?:[?#]|$))",
    re.I,
)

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
HARD_PAID_ATTR_RE = re.compile(
    r'data-(?:locked|paid|premium|vip|is-locked|is-paid|is-premium)\s*=\s*["\'](?:true|1|yes)["\']'
    r'|data-(?:price|cost|coins?)\s*=\s*["\']0*[1-9]\d*(?:\.\d+)?["\']'
    r'|data-(?:status|access|state)\s*=\s*["\'](?:locked|paid|premium|vip|coins?|early[_-]?access|subscribers?)["\']'
    r'|aria-disabled\s*=\s*["\']true["\']',
    re.I,
)
HREF_RE = re.compile(r'\bhref\s*=\s*["\'][^"\']*["\']', re.I)
HTML_TAG_RE = re.compile(r"<[^>]+>")
DATE_TEXT_RE = re.compile(
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?)\s+\d{1,2},?\s+\d{2,4}"
    r"|\b\d{1,2}\s+(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?),?\s+\d{2,4}\b"
    r"|\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}\b"
    r"|\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b"
    r"|\b(?:an?|\d+)\s+(?:sec(?:ond)?s?|min(?:ute)?s?|hours?|hrs?|days?|weeks?|months?|years?)\s+ago\b"
    r"|\b(?:just\s+now|yesterday|today)\b",
    re.I,
)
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
COIN_SVG_HINT_RE = re.compile(
    r"lucide-coins|fa-coins?|bi-coin|ri-coin|mdi-coin|circle-stack"
    r"|M18\.09\s*10\.37A6\s*6|M16\.71\s*13\.88"
    r"|M20\.25\s*6\.375c0\s*2\.278",
    re.I,
)
FREE_BADGE_NOISE_RE = re.compile(
    r"(?:not\s+free|free\s+(?:in|after|on)\s+\S|free\s+release|wait[\s_-]*until[\s_-]*free)",
    re.I,
)
FREE_BADGE_RE = re.compile(
    r"(?<![a-z])(?:free|gratuit|gratis)(?![a-z])|無料|무료|مجاني|رایگان",
    re.I,
)
SHORTCUT_LINK_TEXT_RE = re.compile(
    r"^(?:start\s+reading|continue\s+reading|read\s+first|read\s+last|read\s+latest|first\s+chapter|latest\s+chapter)\b",
    re.I,
)
VIEW_COUNT_HINT_RE = re.compile(r"view|eye|seen|comment|reply|like|heart|bookmark", re.I)

SHORTCUT_EXCLUDE_RE = re.compile(
    r"(?:lastend|epcur|epcurlast|epcurfirst|btn-read-last|btn-read-first|"
    r"read-first|read-last|first-chapter|last-chapter|latest-btn|continue-reading|"
    r"related-series|recommendations?|popular-series|sidebar|chap-head)",
    re.I,
)
DEFAULT_LIST_SELECTORS = (
    "#chapterlist",
    ".eplister",
    "ul.clstyle",
    "ul.main.version-chap",
    ".version-chap",
    ".listing-chapters_wrap",
    ".page-content-listing.single-page",
    ".chap-list",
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

JSON_OBJ_RE = re.compile(r"\{[^{}]{10,1600}\}")
JSON_CHAPTER_DOMAIN_RE = re.compile(
    r'"(?:chapter|chapter_number|chapterNumber|chap_num|chapNum|chapter_no|episode_number|'
    r'is_locked|isLocked|is_time_locked|isTimeLocked|isLockedByCoins|isPermanentlyLocked|is_paid|isPaid|is_premium|isPremium|is_free|isFree|coin_locked|coinLocked|'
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
    r'"(?:is_locked|locked|isLocked|is_time_locked|isTimeLocked|isLockedByCoins|isPermanentlyLocked|is_paid|paid|isPaid|is_premium|premium|isPremium|'
    r'coin_locked|coinLocked|early_access|earlyAccess|vip_only|vipOnly|requires_coins|need_coin)"'
    r'\s*:\s*(?:true|1|"true"|"1")(?=\s*[,}])',
    re.I,
)
JSON_FREE_FALSE_RE = re.compile(
    r'"(?:is_free|isFree|free)"\s*:\s*(?:false|0|"false"|"0")(?=\s*[,}])',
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

IMG_EXT_RE = re.compile(r"\.(?:webp|jpe?g|png|avif)(?:\?|$)", re.I)
_BAD_URL_GLOBAL_RE = re.compile(
    r"(?:/(?:ads?|advert|banners?|icons?|avatars?|logos?|emojis?|badges?|widgets?|discord|sponsors?)/"
    r"|/ads?\.|/_next/static/|/wp-includes/|/wp-content/(?:themes|plugins)/"
    r"|\.(?:svg|gif|ico)(?:\?|$))",
    re.I,
)
_BAD_HOST_RE = re.compile(
    r"(?:discord\.com|discordapp\.|patreon\.com|ko-?fi\.com|paypal\.com|"
    r"doubleclick\.net|googlesyndication\.com|gravatar\.com)",
    re.I,
)
_BAD_FILENAME_RE = re.compile(
    r"(?:(?<![a-z0-9])(?:logo|avatar|icon|favicon|discord|patreon|ko-?fi|paypal|"
    r"banner|thumb|thumbnail|spinner|loading|loader|placeholder|badge|"
    r"emoji|widget|blank|pixel|spacer)(?![a-z0-9])"
    r"|^(?:logo|icon|favicon|banner|avatar|thumb|spinner|loading|blank|pixel|discord|patreon))",
    re.I,
)
LAZY_IMG_ATTRS = (
    "data-src",
    "data-lazy-src",
    "data-original",
    "data-src-url",
    "data-url",
    "data-cfsrc",
    "src",
)


def norm(s):
    return unicodedata.normalize("NFKC", str(s or ""))


def to_ascii_digits(text):
    return norm(text).translate(_DIGIT_TRANS)


def match_chapter_num(text):
    s = to_ascii_digits(text)
    m = CHAPTER_RE.search(s)
    if m:
        return m.group(1)
    m2 = INTL_CHAPTER_RE.search(s)
    if m2:
        for g in m2.groups():
            if g:
                return g
    return None


def decode_url_slug(url):
    try:
        raw = unquote(html_lib.unescape(urlparse(str(url)).path)).rstrip("/").split("/")[-1].strip()
    except Exception:
        return ""
    return raw.lower()


def slug_variants_for_url(url, strip_hex_suffix=False):
    slug = decode_url_slug(url)
    if not slug or len(slug) < 3:
        return []
    out = [slug]
    no_apos = slug.replace("'", "").replace("\u2019", "").replace("\u2018", "")
    if no_apos != slug and len(no_apos) >= 3:
        out.append(no_apos)
    if strip_hex_suffix:
        base = re.sub(r"-[0-9a-f]{6,12}$", "", slug, flags=re.I)
        if base != slug and len(base) >= 3:
            out.append(base)
    return list(dict.fromkeys(out))


def is_dead_href(href):
    low = (href or "").strip().lower()
    return (not low) or low == "#" or low.startswith("javascript:")


def is_ignored_chapter_href(href, base_url, allowed_host_tokens=()):
    raw = (href or "").strip()
    if is_dead_href(raw):
        return False
    low = unquote(raw).lower()
    if low.startswith(("mailto:", "tel:")):
        return True
    if OFF_DOMAIN_DOWNLOAD_RE.search(low):
        return True
    full = urljoin(base_url, raw)
    p_full = urlparse(full)
    p_base = urlparse(base_url)
    full_host = (p_full.netloc or "").lower()
    base_host = (p_base.netloc or "").lower()
    if allowed_host_tokens and full_host and not any(tok in full_host for tok in allowed_host_tokens):
        return True
    if full_host == base_host and unquote(p_full.path).rstrip("/") == unquote(p_base.path).rstrip("/"):
        return True
    return False


def strip_series_title(text, series_title="", series_url="", extra_slugs=()):
    variants = list(extra_slugs or ())
    title = norm(series_title).strip()
    if len(title) >= 3:
        variants.append(title)
        slug_from_title = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        if len(slug_from_title) >= 3:
            variants.extend([slug_from_title, slug_from_title.replace("-", "_")])
    if series_url:
        url_slug = decode_url_slug(series_url)
        if len(url_slug) >= 4:
            variants.extend([url_slug, url_slug.replace("-", " "), url_slug.replace("-", "_")])
    seen = set()
    for v in sorted(variants, key=len, reverse=True):
        vl = str(v).lower().strip()
        if len(vl) < 3 or vl in seen:
            continue
        seen.add(vl)
        text = re.sub(re.escape(str(v)), " ", text, flags=re.I)
    return text


def has_lock_svg(html_fragment):
    for m in SVG_BLOCK_RE.finditer(html_fragment):
        svg = m.group(0)
        if SVG_OPEN_HINT_RE.search(svg):
            continue
        if LOCK_SVG_PATH_RE.search(svg):
            return True
    return False


def has_coin_svg(html_fragment, allow_multi_ellipse=False):
    for m in SVG_BLOCK_RE.finditer(str(html_fragment or '')):
        svg = m.group(0)
        if COIN_SVG_HINT_RE.search(svg):
            return True
        if allow_multi_ellipse and len(re.findall(r'<ellipse\b', svg, re.I)) >= 2:
            return True
    return False


def has_explicit_free_badge(row_text, series_title='', series_url='', extra_slugs=()):
    cleaned = strip_series_title(norm(row_text), series_title=series_title, series_url=series_url, extra_slugs=extra_slugs)
    cleaned = FREE_BADGE_NOISE_RE.sub(' ', cleaned)
    return bool(FREE_BADGE_RE.search(cleaned))


def has_bare_coin_price(row_el, row_text, series_title='', series_url='', extra_slugs=()):
    if has_explicit_free_badge(row_text, series_title=series_title, series_url=series_url, extra_slugs=extra_slugs):
        return False
    raw = to_ascii_digits(row_text)
    for dt_el in row_el.select('.chapterdate, .dt, time'):
        dt_txt = to_ascii_digits(dt_el.get_text(' ', strip=True))
        if dt_txt:
            raw = raw.replace(dt_txt, ' ')
    raw = strip_series_title(raw, series_title=series_title, series_url=series_url, extra_slugs=extra_slugs)
    raw = FULL_DATETIME_RE.sub(' ', raw)
    raw = DATE_TEXT_RE.sub(' ', raw)
    raw = CHAPTER_RE.sub(' ', raw, count=1)
    raw = INTL_CHAPTER_RE.sub(' ', raw, count=1)
    rem = re.sub(r'[\s•·|\-–—:/,()\[\]]+', '', raw)
    if re.fullmatch(r'\d{1,5}', rem) and 0 < int(rem) <= 50000:
        if not (1990 <= int(rem) <= 2039):
            return True
    # Also support titled chapter rows whose trailing standalone badge element is a pure coin count.
    leaves = []
    for el in row_el.find_all(['span', 'div', 'p', 'small', 'strong', 'b', 'button']):
        if el.find(['span', 'div', 'p', 'small', 'strong', 'b', 'button', 'a']):
            continue
        txt = to_ascii_digits(el.get_text(' ', strip=True))
        if txt:
            leaves.append((el, txt))
    if len(leaves) >= 2:
        last_el, last_txt = leaves[-1]
        if re.fullmatch(r'\d{1,5}', last_txt) and 0 < int(last_txt) <= 50000 and not (1990 <= int(last_txt) <= 2039):
            hint_cls = ' '.join(
                [str(last_el.get('class') or ''), str(last_el.get('aria-label') or ''),
                 str(last_el.parent.get('class') or '') if last_el.parent else '',
                 str(last_el.parent.get('aria-label') or '') if last_el.parent else '']
            )
            if not VIEW_COUNT_HINT_RE.search(hint_cls):
                earlier = ' '.join(t for _, t in leaves[:-1])
                if match_chapter_num(earlier):
                    return True
    return False


def has_visible_countdown(html_or_text):
    visible = norm(HTML_TAG_RE.sub(" ", str(html_or_text)))
    visible = FULL_DATETIME_RE.sub(" ", visible)
    return bool(COUNTDOWN_RE.search(visible))


def looks_paid(text, series_title="", series_url="", extra_slugs=()):
    raw = str(text or "")
    cleaned = HREF_RE.sub("", raw)
    cleaned = strip_series_title(cleaned, series_title=series_title, series_url=series_url, extra_slugs=extra_slugs)
    cleaned = OPEN_RE.sub(" ", cleaned)
    if PAID_RE.search(cleaned):
        return True
    if CAMEL_PAID_RE.search(cleaned):
        return True
    if "<svg" in raw.lower() and (has_lock_svg(raw) or has_coin_svg(raw, allow_multi_ellipse=False)):
        return True
    if has_visible_countdown(cleaned):
        return True
    return False


def has_hard_paid_marker(href, row_html):
    if is_dead_href(href):
        return True
    cleaned = HREF_RE.sub("", str(row_html))
    return bool(HARD_PAID_ATTR_RE.search(cleaned))


def deep_unescape(text):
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


def extract_json_chapter_locks(html, now_ts=None):
    if not html or "{" not in html:
        return set()
    now = float(time.time() if now_ts is None else now_ts)
    scripts = re.findall(r"<script\b[^>]*>(.*?)</script>", str(html), flags=re.I | re.S)
    blob = deep_unescape("\n".join(scripts) if scripts else str(html))
    locked = set()
    for m in JSON_OBJ_RE.finditer(blob):
        obj = m.group(0)
        if not JSON_CHAPTER_DOMAIN_RE.search(obj):
            continue
        is_locked = bool(JSON_LOCK_BOOL_RE.search(obj) or JSON_FREE_FALSE_RE.search(obj) or JSON_LOCK_PRICE_RE.search(obj))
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


def is_in_excluded_section(el, root):
    cur = el.parent
    while cur is not None and cur is not root and getattr(cur, "name", None) not in ("body", "html", "main", "[document]"):
        tag_name = (cur.name or "").lower()
        cls_id = " ".join([str(cur.get("id") or "")] + [str(c) for c in (cur.get("class") or [])])
        if tag_name in ("header", "footer", "nav", "aside") or (cls_id and SHORTCUT_EXCLUDE_RE.search(cls_id)):
            if len(cur.find_all("a")) < 4 or tag_name in ("header", "footer", "nav", "aside"):
                return True
        cur = cur.parent
    return False


def find_best_container(soup, selectors=DEFAULT_LIST_SELECTORS):
    best = None
    best_score = -1
    for sel in selectors:
        try:
            matches = soup.select(sel)
        except Exception:
            matches = []
        for found in matches:
            a_count = len(found.find_all("a"))
            has_text_ch = bool(match_chapter_num(found.get_text(" ", strip=True)[:800]))
            if a_count == 0 and not has_text_ch:
                continue
            score = a_count * 10 + (1 if has_text_ch else 0)
            if score > best_score:
                best = found
                best_score = score
        if best is not None and best_score >= 20:
            return best
    return best


def climb_chapter_row(a, stop_root, max_levels=3):
    row_el = a
    cur = a.parent
    for _ in range(max_levels):
        if cur is None or cur is stop_root or getattr(cur, "name", None) not in ("li", "div", "article", "tr", "section"):
            break
        links = cur.find_all("a")
        if len(links) > 3:
            break
        chap_links = [lk for lk in links if "dload" not in " ".join(lk.get("class") or []).lower()]
        if len(chap_links) > 2:
            break
        if len(norm(cur.get_text(" ", strip=True))) > 320:
            break
        row_el = cur
        cur = cur.parent
    return row_el


def finalize_candidates(cands, free_only=True, allow_status=False):
    if not cands:
        return None
    if free_only:
        free_cands = [c for c in cands if not c[3]]
        if free_cands:
            cands = free_cands
        elif all(c[4] for c in cands) or len(cands) <= 8:
            return {"_all_paid": True} if allow_status else None
    best = max(cands, key=lambda x: x[0])
    return {"chapter": f"Chapter {best[1]}", "url": best[2]}


def parse_themesia_chapters(
    html,
    base_url,
    free_only=True,
    series_title="",
    allow_status=False,
    check_bare_coin=False,
    allowed_host_tokens=(),
    selectors=("#chapterlist", ".eplister", "ul.clstyle"),
):
    soup = BeautifulSoup(norm(html), "html.parser")
    container = find_best_container(soup, selectors)
    if not container:
        return None

    json_locked = extract_json_chapter_locks(html)
    cands = []
    for li in container.find_all("li"):
        a = None
        for link in li.find_all("a"):
            cls = " ".join(link.get("class") or []).lower()
            href_try = (link.get("href") or "").strip()
            if "dload" in cls or is_ignored_chapter_href(href_try, base_url, allowed_host_tokens):
                continue
            a = link
            break

        href = (a.get("href") or "").strip() if a else ""
        num = None
        data_num = (li.get("data-num") or "").strip()
        if data_num and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]+)?", data_num):
            num = data_num

        chap_el = li.select_one(".chapternum")
        chap_text = norm(chap_el.get_text(" ", strip=True)) if chap_el else norm((a or li).get_text(" ", strip=True))
        if not num:
            num = match_chapter_num(chap_text) or match_chapter_num(unquote(href))
            if not num:
                continue

        num_val = float(num)
        li_html = str(li)
        hard_paid = has_hard_paid_marker(href, li_html) or (num_val in json_locked)
        paid = hard_paid or looks_paid(li_html, series_title=series_title, series_url=base_url)

        if not paid and check_bare_coin:
            raw_text = norm(li.get_text(" ", strip=True))
            for dt_el in li.select(".chapterdate, .dt, time"):
                dt_txt = norm(dt_el.get_text(" ", strip=True))
                if dt_txt:
                    raw_text = raw_text.replace(dt_txt, " ")
            raw_text = DATE_TEXT_RE.sub(" ", raw_text)
            raw_text = CHAPTER_RE.sub(" ", raw_text, count=1).strip()
            if re.fullmatch(r"[0-9]{1,4}", raw_text) and int(raw_text) > 0:
                paid = True

        full_url = urljoin(base_url, href) if not is_dead_href(href) else base_url
        cands.append((num_val, num, full_url, paid, hard_paid))

    return finalize_candidates(cands, free_only=free_only, allow_status=allow_status)


def _match_any_slug(text_low, variants):
    if not variants:
        return False
    norm_low = text_low.replace("'", "").replace("\u2019", "").replace("\u2018", "")
    for v in variants:
        if v in text_low or v in norm_low:
            return True
    return False


def parse_modern_ssr_chapters(
    html,
    base_url,
    slug_variants=(),
    free_only=True,
    series_title="",
    allow_status=False,
    allowed_host_tokens=(),
    container_selectors=DEFAULT_LIST_SELECTORS,
    chapter_path_tokens=("chapter",),
    allow_bare_in_list=True,
    check_bare_coin=False,
    free_label_contrast=False,
):
    soup = BeautifulSoup(norm(html), "html.parser")
    variants = list(slug_variants) if slug_variants else slug_variants_for_url(base_url)
    has_slug = bool(variants)

    def collect(root, is_dedicated):
        by_key = {}
        paid_signals = {}
        free_badges = set()
        non_link_locked = {}

        for a in root.find_all("a"):
            cls = " ".join(a.get("class") or []).lower()
            if "dload" in cls:
                continue
            if is_in_excluded_section(a, root):
                continue

            href = (a.get("href") or "").strip()
            if is_ignored_chapter_href(href, base_url, allowed_host_tokens):
                continue
            decoded_href = unquote(html_lib.unescape(href))
            low = decoded_href.lower()
            dead = is_dead_href(href)
            slug_match = _match_any_slug(low, variants) or _match_any_slug(href.lower(), variants)
            has_path_tok = any(t in low for t in chapter_path_tokens)

            row_el = climb_chapter_row(a, root)
            a_text = norm(a.get_text(" ", strip=True))
            row_text = norm(row_el.get_text(" ", strip=True))
            if SHORTCUT_LINK_TEXT_RE.match(a_text) or SHORTCUT_LINK_TEXT_RE.match(row_text):
                continue

            if (
                not is_dedicated
                and not dead
                and has_slug
                and not slug_match
                and not has_path_tok
                and not match_chapter_num(low)
                and not INTL_CHAPTER_RE.search(to_ascii_digits(a_text))
            ):
                continue

            data_num = (row_el.get("data-num") or a.get("data-num") or "").strip()
            if data_num and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]+)?", data_num):
                num = data_num
            else:
                num = match_chapter_num(a_text) or match_chapter_num(row_text) or match_chapter_num(decoded_href)
                if not num and allow_bare_in_list and (is_dedicated or slug_match):
                    bm = BARE_NUM_RE.match(to_ascii_digits(a_text))
                    if bm:
                        num = bm.group(1)
                    elif not dead:
                        rm = RAW_URL_NUM_RE.search(decoded_href)
                        if rm:
                            num = rm.group(1)
                if not num:
                    continue

            if dead and not (a_text or row_text):
                continue

            num_val = float(num)
            row_html = str(row_el)
            hard_paid = has_hard_paid_marker(href, row_html)
            is_paid = hard_paid or looks_paid(
                row_html, series_title=series_title, series_url=base_url, extra_slugs=variants
            )
            if not is_paid and check_bare_coin:
                if ("<svg" in row_html.lower() and has_coin_svg(row_html, allow_multi_ellipse=True)) or has_bare_coin_price(
                    row_el, row_text, series_title=series_title, series_url=base_url, extra_slugs=variants
                ):
                    is_paid = True
                    hard_paid = True
            full_url = urljoin(base_url, href) if not dead else base_url

            if is_paid and (slug_match or dead or is_dedicated):
                paid_signals[num_val] = paid_signals.get(num_val, False) or hard_paid
            elif (
                free_label_contrast
                and not is_paid
                and not dead
                and (slug_match or is_dedicated)
                and has_explicit_free_badge(row_text, series_title=series_title, series_url=base_url, extra_slugs=variants)
            ):
                free_badges.add(num_val)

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
            if is_in_excluded_section(el, root):
                continue
            el_text = norm(el.get_text(" ", strip=True))
            if not el_text or len(el_text) > 220:
                continue
            num = match_chapter_num(el_text)
            if not num:
                continue
            num_val = float(num)
            el_html = str(el)
            el_paid = looks_paid(el_html, series_title=series_title, series_url=base_url, extra_slugs=variants) or bool(
                HARD_PAID_ATTR_RE.search(el_html)
            )
            if el_paid:
                paid_signals[num_val] = True
                non_link_locked[num_val] = num

        return by_key, paid_signals, free_badges, non_link_locked

    container = find_best_container(soup, container_selectors)
    by_key, paid_signals, free_badges, non_link_locked = ({}, {}, set(), {})
    if container is not None:
        by_key, paid_signals, free_badges, non_link_locked = collect(container, is_dedicated=True)
    if not by_key and not non_link_locked:
        by_key, paid_signals, free_badges, non_link_locked = collect(soup, is_dedicated=False)

    has_slug_matches = any(k[0] for k in by_key)
    by_num = {}
    for (is_match, num_val), vals in by_key.items():
        if has_slug_matches and not is_match:
            continue
        by_num[num_val] = list(vals)

    for num_val, is_hp in paid_signals.items():
        if num_val in by_num:
            by_num[num_val][3] = True
            by_num[num_val][4] = by_num[num_val][4] or is_hp

    for num_val in extract_json_chapter_locks(html):
        if num_val in by_num:
            by_num[num_val][3] = True
            by_num[num_val][4] = True
            free_badges.discard(num_val)

    for num_val in paid_signals:
        free_badges.discard(num_val)

    if free_label_contrast and len(by_num) >= 2 and (free_badges & set(by_num.keys())):
        for num_val, vals in by_num.items():
            if num_val not in free_badges:
                vals[3] = True
                vals[4] = True

    if not by_num and non_link_locked:
        if free_only:
            return {"_all_paid": True} if allow_status else None
        best_nv = max(non_link_locked)
        return {"chapter": f"Chapter {non_link_locked[best_nv]}", "url": base_url}

    return finalize_candidates([tuple(v) for v in by_num.values()], free_only=free_only, allow_status=allow_status)


def is_bad_image_url(url):
    s = str(url or "").strip()
    if not s:
        return True
    if _BAD_URL_GLOBAL_RE.search(s):
        return True
    try:
        parsed = urlparse(s)
        host = (parsed.netloc or "").lower()
        if host and _BAD_HOST_RE.search(host):
            return True
        fname = (parsed.path or "").rsplit("/", 1)[-1].lower()
    except Exception:
        fname = s.rsplit("/", 1)[-1].lower()
    return bool(fname and _BAD_FILENAME_RE.search(fname))


def dedupe_keep_order(urls):
    seen = set()
    out = []
    for u in urls:
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


def _extract_balanced_json(text, start_idx):
    if start_idx < 0 or start_idx >= len(text) or text[start_idx] != "{":
        return ""
    depth = 0
    in_str = False
    esc = False
    limit = min(len(text), start_idx + 500000)
    for i in range(start_idx, limit):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start_idx:i + 1]
    return ""


def extract_ts_reader_images(raw_html):
    best = []
    for m in re.finditer(r"ts_reader\.run\s*\(\s*\{", raw_html or ""):
        blob = _extract_balanced_json(raw_html, raw_html.find("{", m.start()))
        if not blob:
            continue
        try:
            data = json.loads(blob)
        except Exception:
            try:
                data = json.loads(blob.replace(r"\/", "/"))
            except Exception:
                continue
        for src_item in (data.get("sources") or []) if isinstance(data, dict) else ():
            imgs = src_item.get("images") if isinstance(src_item, dict) else None
            if not isinstance(imgs, list):
                continue
            cleaned = dedupe_keep_order([
                u.strip() for u in imgs
                if isinstance(u, str) and u.strip().startswith("http") and not is_bad_image_url(u.strip())
            ])
            if len(cleaned) > len(best):
                best = cleaned
    return best


def extract_embedded_page_urls(raw_html):
    best = extract_ts_reader_images(raw_html)
    unescaped = deep_unescape(raw_html)
    url_keys = ("url", "src", "image", "image_url", "imageUrl", "img", "original")

    for match in re.finditer(r'"(?:pages|images)"\s*:\s*(\[\s*\{.*?\}\s*\])', unescaped, re.S):
        try:
            arr = json.loads(match.group(1))
        except Exception:
            continue
        if not isinstance(arr, list) or len(arr) < 2:
            continue
        valid = []
        for item in arr:
            if not isinstance(item, dict):
                continue
            for k in url_keys:
                val = item.get(k)
                if isinstance(val, str) and val.strip().startswith("http"):
                    valid.append((item, val.strip()))
                    break
        if len(valid) >= 2:
            def _order_key(pair):
                pos, (item, _) = pair
                raw_ord = item.get("order", item.get("number", item.get("index", pos)))
                try:
                    return (float(raw_ord), pos) if raw_ord is not None and not isinstance(raw_ord, bool) else (float(pos), pos)
                except (TypeError, ValueError):
                    return (float(pos), pos)
            ordered = [u for _, (_, u) in sorted(enumerate(valid), key=_order_key)]
            cleaned = dedupe_keep_order([u for u in ordered if not is_bad_image_url(u)])
            if len(cleaned) > len(best):
                best = cleaned

    for match in re.finditer(r'"(?:pages|images|chapterImages|chapter_images)"\s*:\s*(\[\s*"https?://[^\]]+\])', unescaped, re.S):
        try:
            arr = json.loads(match.group(1))
        except Exception:
            continue
        if isinstance(arr, list) and len(arr) >= 2:
            cleaned = dedupe_keep_order([
                u.strip() for u in arr
                if isinstance(u, str) and u.strip().startswith("http") and not is_bad_image_url(u.strip())
            ])
            if len(cleaned) > len(best):
                best = cleaned
    return best


def extract_selector_images(html, base_url, selectors, allow_linked=False):
    soup = BeautifulSoup(str(html or ""), "html.parser")
    for tag in soup.find_all(["header", "footer", "nav", "aside", "script", "style"]):
        tag.decompose()
    for sel in selectors:
        box = soup.select_one(sel)
        if not box:
            continue
        found = []
        for img in box.find_all("img"):
            if not allow_linked and img.find_parent("a"):
                continue
            for attr in LAZY_IMG_ATTRS:
                raw = (img.get(attr) or "").strip()
                if not raw or raw.startswith("data:"):
                    continue
                full = urljoin(base_url, raw)
                if full.startswith("http") and not is_bad_image_url(full):
                    found.append(full)
                    break
        found = dedupe_keep_order(found)
        if len(found) >= 2:
            return found
    return []


def build_slug_chapter_url(base_url, ch_num, sep="-"):
    base_str = str(base_url or "")
    clean_num = str(ch_num).strip()
    if not base_str or not clean_num:
        return None
    matches = list(re.finditer(r"(?<![a-z0-9])(chapter|ch|ep)([-_/])(\d+(?:[.-]\d+)?)", base_str, re.I))
    if matches:
        last = matches[-1]
        return f"{base_str[:last.start()]}{last.group(1)}{last.group(2)}{clean_num}{base_str[last.end():]}"
    return f"{base_str.rstrip('/')}/chapter{sep}{clean_num}"
