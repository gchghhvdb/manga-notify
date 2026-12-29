import io
import os
import re
import sys
import json
import math
import time
import base64
import hashlib
import zlib
import zipfile
import tempfile
import unicodedata
from pathlib import Path
from urllib.parse import urlparse, urljoin, parse_qs, quote

import requests
from PIL import Image, ImageDraw, ImageFont
from bs4 import BeautifulSoup

_REPO_DIR = os.path.dirname(os.path.abspath(__file__))
if _REPO_DIR not in sys.path:
    sys.path.insert(0, _REPO_DIR)

import sites as _sites_pkg
from sites import build_chapter_url_for_url, extract_images_for_url
from curl_cffi import requests as creq

Image.MAX_IMAGE_PIXELS = None

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
ADMIN_CHAT_ID = str(os.environ["ADMIN_CHAT_ID"])
GIST_ID = os.environ["GIST_ID"]
GIST_TOKEN = os.environ["GIST_TOKEN"]

CHAPTER_URL = os.environ.get("CHAPTER_URL", "").strip()
CHAT_ID = (os.environ.get("CHAT_ID") or ADMIN_CHAT_ID).strip()
SERIES_TITLE = os.environ.get("SERIES_TITLE", "").strip()
CHAPTER_LABEL = os.environ.get("CHAPTER_LABEL", "").strip()
CACHE_KEY = os.environ.get("CACHE_KEY", "").strip()
STITCH_WIDTH = os.environ.get("STITCH_WIDTH", "").strip()
SOURCE_CACHE_KEY = os.environ.get("SOURCE_CACHE_KEY", "").strip()
CLEANUP_MSG_IDS = os.environ.get("CLEANUP_MSG_IDS", "").strip()
CHAPTER_RANGE = os.environ.get("CHAPTER_RANGE", "").strip()
SMART_MODE = os.environ.get("SMART_MODE", "").strip().lower() in ("1", "true", "yes")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

ADMIN_ONLY = False

DOWNLOADS_FILE = "downloads.json"
MAX_ZIP_BYTES = 45 * 1024 * 1024
MAX_SINGLE_JPG_BYTES = 48 * 1024 * 1024
MAX_JPEG_DIM = 65000
MAX_CACHE_ENTRIES = 2000
STITCH_TARGET_HEIGHT = 10000
STITCH_JPEG_QUALITY = 92

GIST_API = f"https://api.github.com/gists/{GIST_ID}"
GIST_HEADERS = {
    "Authorization": f"token {GIST_TOKEN}",
    "Accept": "application/vnd.github+json",
    "User-Agent": "manga-download-bot",
}
TG_BASE = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
TG_FILE_BASE = f"https://api.telegram.org/file/bot{TELEGRAM_TOKEN}"

STITCH_MARKUP = {
    "inline_keyboard": [
        [{"text": "✂️ چسباندن متوازن (10000px)", "callback_data": "stitch:menu"}]
    ]
}

PAGE_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

BAD_URL_RE = re.compile(
    r"(?:(?<![a-z0-9])(?:logo|avatar|icon|favicon|discord|patreon|ko-?fi|paypal|"
    r"banner|thumb|thumbnail|spinner|loading|loader|placeholder|badge|"
    r"emoji|widget|blank|pixel|spacer)(?![a-z0-9])|"
    r"/(?:ads?|advert|banners?|icons?|avatars?|logos?|emojis?|badges?|widgets?|discord|sponsors?)/|"
    r"/ads?\.|/_next/static/|/wp-includes/|/wp-content/(?:themes|plugins)/|"
    r"\.(?:svg|gif|ico)(?:\?|$))",
    re.I,
)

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
    r"|^(?:logo|icon|favicon|banner|avatar|thumb|spinner|loading|blank|pixel|discord|patreon)|credits-mgeko)",
    re.I,
)


def is_bad_image_url(url):
    """Rejects obvious site chrome/ad/icon URLs without blocking series slugs like 'avatar-the-hero'."""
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
    if fname and _BAD_FILENAME_RE.search(fname):
        return True
    return False


_PAYWALL_REDIRECT_MARKER = "<!--manga-notify-paywall-redirect:"
DL_PAYWALL_URL_RE = re.compile(
    r"/(?:login|log-in|signin|sign-in|auth|register|signup|subscribe|subscription|"
    r"membership|pricing|coins?|shop|store|checkout|buy|paywall|unlock|upgrade)(?:/|$)",
    re.I,
)
DL_PAYWALL_TEXT_RE = re.compile(
    r"(?:unlock this (?:chapter|episode)"
    r"|purchase this (?:chapter|episode)"
    r"|buy this (?:chapter|episode)"
    r"|buy coins? to (?:read|unlock)"
    r"|need \d+ (?:more )?(?:coins?|keys?|tickets?|tokens?|points?)"
    r"|requires? \d+ (?:coins?|keys?|tickets?|tokens?|points?)"
    r"|insufficient (?:coins?|balance|credits?)"
    r"|this (?:chapter|episode) is (?:currently )?(?:locked|paid|premium|vip|early[\s-]*access|for (?:members|subscribers|vip))"
    r"|(?:chapter|chap|ch|episode|ep)[\s\-_.:#]*\d{1,5}(?:\.\d+)?\s+is\s+(?:currently\s+)?(?:locked|paid|premium|vip|early[\s-]*access)"
    r"|unlock\s+(?:it|this)(?:\s+once)?\s+(?:for|with)\s+(?:\d+\s+)?(?:coins?|keys?|tickets?|tokens?|points?|credits?)"
    r"|(?:log\s*in|sign\s*in|register|subscribe|upgrade)\s+to\s+unlock\b"
    r"|your\s+balance.{0,40}(?:sign\s*in|log\s*in|coins?|unlock|top[\s-]*up|buy)"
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


def is_paywall_page(html_text, url="", found_images=0):
    if found_images >= 4:
        return False
    raw = str(html_text or "")
    if raw.startswith(_PAYWALL_REDIRECT_MARKER):
        return True
    if url and DL_PAYWALL_URL_RE.search(urlparse(str(url)).path or ""):
        return True
    if not raw:
        return False
    soup = BeautifulSoup(raw, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    if _is_cf_or_blocked_page(title, raw, 200):
        return False
    for junk in soup.select(
        "script, style, noscript, header, footer, nav, aside, "
        "#comments, .comments, #disqus_thread, [hidden], [aria-hidden='true']"
    ):
        junk.decompose()
    visible = unicodedata.normalize("NFKC", soup.get_text(" ", strip=True))
    return bool(DL_PAYWALL_TEXT_RE.search(visible))

IMG_EXT_RE = re.compile(r"\.(?:webp|jpe?g|png|avif)(?:\?|$)", re.I)

READER_SELECTORS = [
    "#chapter-reader",
    "#readerarea",
    ".reading-content",
    "#toonLayer",
    ".toon_view_lst",
    ".wt_viewer",
    ".chapter-content",
    "#chapter-content",
    ".container-chapter-reader",
    ".vung-doc",
    ".read-content",
]

MIME_EXT = {
    "image/webp": ".webp",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/avif": ".avif",
}


def parse_stitch_spec(spec):
    s = (spec or "").strip().lower()
    if not s:
        return False, False, 0, STITCH_TARGET_HEIGHT
    if s == "single":
        return True, True, 0, 0
    if "x" in s:
        parts = s.split("x", 1)
        w = int(parts[0]) if parts[0].isdigit() else 0
        h = int(parts[1]) if parts[1].isdigit() else STITCH_TARGET_HEIGHT
        h = max(2000, min(h, 30000))
        return True, False, w, h
    w = int(s) if s.isdigit() else 0
    return True, False, w, STITCH_TARGET_HEIGHT


def is_valid_image_url(url):
    return bool(
        IMG_EXT_RE.search(url)
        or "/uploads/series/" in url
        or "image-comic.pstatic.net" in url
        or "webtoon-phinf.pstatic.net" in url
        or "swebtoon-phinf.pstatic.net" in url
    )


def is_browser_required_url(url):
    try:
        host = urlparse(url).netloc.lower()
        return "mangafire" in host
    except Exception:
        return False


def is_comix_ai_url(url):
    try:
        host = urlparse(str(url or "")).netloc.lower()
        return any(tok in host for tok in ("comix.li", "comix.ws", "comix.st", "comix.to"))
    except Exception:
        return False


def is_mangafire_url(url):
    try:
        host = urlparse(str(url or "")).netloc.lower()
        return "mangafire." in host or host == "mangafire.to"
    except Exception:
        return False


def set_github_output(name, value):
    out_path = os.environ.get("GITHUB_OUTPUT")
    if out_path:
        with open(out_path, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def normalize_cache_key(url):
    p = urlparse(url.strip())
    netloc = p.netloc.lower()
    if p.scheme.lower() == "https" and netloc.endswith(":443"):
        netloc = netloc[:-4]
    elif p.scheme.lower() == "http" and netloc.endswith(":80"):
        netloc = netloc[:-3]
    base = f"{netloc}{p.path.rstrip('/')}"
    if "naver.com" in netloc and p.query:
        qs = parse_qs(p.query)
        tid = (qs.get("titleId") or [""])[0]
        no = (qs.get("no") or [""])[0]
        if tid or no:
            return f"{base}?titleId={tid}&no={no}"
    if "webtoons.com" in netloc and p.query:
        qs = parse_qs(p.query)
        tid = (qs.get("title_no") or qs.get("titleNo") or [""])[0]
        eno = (qs.get("episode_no") or qs.get("episodeNo") or [""])[0]
        if tid and eno:
            return f"webtoons.com/viewer?title_no={tid}&episode_no={eno}"
        if tid:
            return f"webtoons.com/list?title_no={tid}"
    return base


def build_chapter_url(base_url, ch_num):
    _, built = build_chapter_url_for_url(base_url, ch_num)
    return built


PERSIAN_ARABIC_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _is_zip_junk(name):
    norm_path = str(name or "").replace("\\", "/").strip("/")
    if not norm_path:
        return True
    segs = norm_path.split("/")
    return any(s == "__MACOSX" or s.startswith(".") for s in segs)


def _nat_tokens(text):
    s = unicodedata.normalize("NFKC", str(text or "")).translate(PERSIAN_ARABIC_DIGITS).lower().strip()
    parts = re.split(r"([0-9]+)", s)
    out = []
    for p in parts:
        if p.isdigit():
            out.append((0, int(p)))
        else:
            cleaned = re.sub(r"[\s\-_.()\[\]{}]+", " ", p).strip()
            out.append((1, cleaned))
    while out and out[-1] == (1, ""):
        out.pop()
    return tuple(out)


def natural_sort_key(text):
    norm_path = str(text or "").replace("\\", "/").strip("/")
    segs = [s for s in norm_path.split("/") if s]
    if not segs:
        return ((), (), "", "")
    dirs = tuple(_nat_tokens(d) for d in segs[:-1])
    filename = segs[-1]
    dot = filename.rfind(".")
    if dot > 0:
        stem, ext = filename[:dot], filename[dot + 1:].lower()
    else:
        stem, ext = filename, ""
    return (dirs, _nat_tokens(stem), ext, norm_path.lower())


def load_downloads():
    r = requests.get(GIST_API, headers=GIST_HEADERS, timeout=30)
    r.raise_for_status()
    payload = r.json()
    files = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(files, dict):
        raise ValueError("Gist response missing files object")
    file_obj = files.get(DOWNLOADS_FILE)
    if not isinstance(file_obj, dict):
        return {}
    if file_obj.get("truncated") and file_obj.get("raw_url"):
        raw_r = requests.get(file_obj["raw_url"], headers=GIST_HEADERS, timeout=30)
        raw_r.raise_for_status()
        raw_text = raw_r.text
    else:
        raw_text = file_obj.get("content") or ""
    if not raw_text.strip():
        return {}
    parsed = json.loads(raw_text)
    if not isinstance(parsed, dict):
        raise ValueError("Invalid downloads.json payload")
    return parsed


def save_downloads(data):
    if len(data) > MAX_CACHE_ENTRIES:
        meta = {k: v for k, v in data.items() if k.startswith("_")}
        regular = [(k, v) for k, v in data.items() if not k.startswith("_")]
        regular.sort(
            key=lambda kv: kv[1].get("updated_at", 0) if isinstance(kv[1], dict) else 0,
            reverse=True,
        )
        data = dict(regular[:MAX_CACHE_ENTRIES])
        data.update(meta)

    body = {
        "files": {
            DOWNLOADS_FILE: {
                "content": json.dumps(data, ensure_ascii=False, indent=2)
            }
        }
    }
    r = requests.patch(GIST_API, headers=GIST_HEADERS, json=body, timeout=30)
    r.raise_for_status()


MIN_COMPLETE_RATIO = 0.85
MIN_CACHE_RATIO = 0.95


def is_download_complete(got_count, expected_count=0):
    """Returns True only if enough chapter pages were actually downloaded."""
    if got_count < 2:
        return False
    if expected_count and expected_count >= 5:
        min_needed = max(2, math.ceil(expected_count * MIN_COMPLETE_RATIO))
        return got_count >= min_needed
    if expected_count and expected_count >= 2:
        return got_count >= max(2, expected_count - 1)
    return True


def should_cache_download(got_count, expected_count=0):
    """Avoids permanently caching chapters that are missing more than 5% of expected pages."""
    if got_count < 2:
        return False
    if not expected_count or expected_count <= 0:
        return True
    if got_count >= expected_count:
        return True
    if expected_count >= 5:
        return (got_count / expected_count) >= MIN_CACHE_RATIO
    return False


def _page_index_from_name(fname, fallback_idx=0):
    m = re.match(r"^(\d+)", str(fname or ""))
    return int(m.group(1)) if m else fallback_idx


def merge_indexed_images(*image_lists):
    """Merges multiple [(fname, bytes), ...] lists by 1-based page index, keeping the best payload per page."""
    merged = {}
    next_fallback = 100000
    for img_list in image_lists:
        if not img_list:
            continue
        for fname, body in img_list:
            if not body:
                continue
            idx = _page_index_from_name(fname, next_fallback)
            if idx == next_fallback:
                next_fallback += 1
            prev = merged.get(idx)
            if prev is None or (len(body) > len(prev[1]) and _is_valid_image_bytes(body)):
                merged[idx] = (fname, body)
    return [merged[k] for k in sorted(merged)]


def merge_save_download_entry(key, value):
    """Reloads latest downloads.json from Gist and merges a single entry so concurrent edits aren't lost."""
    if not key or key == "__nocache__":
        return {}
    fresh = load_downloads()
    fresh[key] = value
    save_downloads(fresh)
    return fresh


def merge_delete_download_key(key, only_if_pending=False):
    """Reloads latest downloads.json from Gist and safely removes a key without overwriting concurrent state."""
    if not key or key == "__nocache__":
        return
    try:
        fresh = load_downloads()
        if key not in fresh:
            return
        if only_if_pending:
            val = fresh.get(key)
            if not (isinstance(val, dict) and val.get("status") == "pending"):
                return
        del fresh[key]
        save_downloads(fresh)
    except Exception as e:
        print(f"[gist-merge] cleanup warning for {key}: {e}")


def merge_pop_job(section, job_id):
    """Reloads latest downloads.json, pops a queued job (extract/gallery), and saves back cleanly."""
    fresh = load_downloads()
    jobs = fresh.get(section)
    if not isinstance(jobs, dict) or job_id not in jobs:
        return None
    job = jobs.pop(job_id, None)
    fresh[section] = jobs
    try:
        save_downloads(fresh)
    except Exception as e:
        print(f"[gist-merge] job pop warning ({section}): {e}")
    return job


def delete_status_messages_on_error(chat_id, msg_ids_str, is_stitch=False):
    """Deletes waiting/status messages on failure while preserving the original ZIP message in stitch flows."""
    if not msg_ids_str:
        return
    ids = [raw.strip() for raw in msg_ids_str.split(",") if raw.strip().isdigit()]
    if not ids:
        return
    to_delete = ids[1:] if (is_stitch and len(ids) >= 2) else ids
    delete_messages(chat_id, ",".join(to_delete))


def send_message(chat_id, text, parse_mode=None):
    safe_text = str(text or "")
    mode = parse_mode
    if len(safe_text) > 4096:
        if mode == "HTML":
            safe_text = re.sub(r"<[^>]+>", "", safe_text)
            mode = None
        safe_text = safe_text[:4093] + "..."
    payload = {"chat_id": str(chat_id), "text": safe_text, "disable_web_page_preview": True}
    if mode:
        payload["parse_mode"] = mode
    try:
        r = requests.post(f"{TG_BASE}/sendMessage", json=payload, timeout=30)
        data = r.json()
        if not isinstance(data, dict) or not data.get("ok"):
            desc = data.get("description") if isinstance(data, dict) else r.text[:160]
            print(f"[tg] sendMessage failed (HTTP {r.status_code}): {desc}")
            return False
        return True
    except Exception as e:
        print(f"[tg] sendMessage error: {e}")
        return False


def delete_messages(chat_id, msg_ids_str):
    if not msg_ids_str:
        return
    for raw in msg_ids_str.split(","):
        mid = raw.strip()
        if not mid.isdigit():
            continue
        try:
            requests.post(
                f"{TG_BASE}/deleteMessage",
                json={"chat_id": str(chat_id), "message_id": int(mid)},
                timeout=15,
            )
        except Exception:
            pass


def send_document_by_id(chat_id, file_id, caption="", reply_markup=None):
    payload = {"chat_id": str(chat_id), "document": file_id}
    if caption:
        safe_cap = str(caption)
        payload["caption"] = safe_cap[:1021] + "..." if len(safe_cap) > 1024 else safe_cap
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        r = requests.post(f"{TG_BASE}/sendDocument", json=payload, timeout=30)
        data = r.json()
        if not isinstance(data, dict) or not data.get("ok"):
            desc = data.get("description") if isinstance(data, dict) else r.text[:160]
            print(f"[tg] sendDocumentById failed (HTTP {r.status_code}): {desc}")
            return False
        return True
    except Exception as e:
        print(f"[tg] sendDocumentById error: {e}")
        return False


def send_document(chat_id, file_path, caption, reply_markup=None, mime_type="application/zip"):
    safe_cap = str(caption or "")
    if len(safe_cap) > 1024:
        safe_cap = safe_cap[:1021] + "..."
    form_data = {"chat_id": str(chat_id), "caption": safe_cap}
    if reply_markup:
        form_data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
    with open(file_path, "rb") as f:
        r = requests.post(
            f"{TG_BASE}/sendDocument",
            data=form_data,
            files={"document": (file_path.name, f, mime_type)},
            timeout=180,
        )
    try:
        data = r.json()
    except ValueError:
        raise RuntimeError(f"Telegram sendDocument HTTP {r.status_code}: {r.text[:160]}")
    if not isinstance(data, dict) or not data.get("ok"):
        desc = data.get("description") if isinstance(data, dict) else r.text[:160]
        raise RuntimeError(f"Telegram sendDocument failed: {desc}")
    return data["result"]["document"]["file_id"]


def clean_filename(text):
    text = re.sub(r"[^\w\s.-]+", "", text, flags=re.U)
    text = re.sub(r"\s+", "_", text.strip())
    return text[:80] or "chapter"


def preserve_base_filename(file_name, fallback="extracted"):
    name = (file_name or "").strip()
    name = re.sub(r"\.(?:pdf|cbz)$", "", name, flags=re.I).strip()
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", name).strip(" .")
    return name[:120] or fallback


def guess_title_from_url(url):
    p = urlparse(url)
    if "naver.com" in p.netloc.lower():
        qs = parse_qs(p.query)
        no = (qs.get("no") or [""])[0]
        return "Webtoon", (f"Chapter {no}" if no else "Chapter")
    if "webtoons.com" in p.netloc.lower():
        qs = parse_qs(p.query)
        eno = (qs.get("episode_no") or qs.get("episodeNo") or [""])[0]
        segs = [seg for seg in p.path.split("/") if seg]
        s_name = segs[2].replace("-", " ").title() if len(segs) >= 3 else "Webtoon"
        return s_name, (f"Chapter {eno}" if eno else "Chapter")

    parts = [seg for seg in p.path.split("/") if seg]
    series_part = ""
    chap_part = ""
    for i, part in enumerate(parts):
        low = part.lower()
        if low in ("series", "comics", "comic", "manga", "title") and i + 1 < len(parts):
            raw = re.sub(r"-[0-9a-f]{6,}$", "", parts[i + 1], flags=re.I)
            series_part = raw.replace("-", " ").title()
        elif low in ("chapter", "ch", "ep") and i + 1 < len(parts):
            chap_part = f"Chapter {parts[i + 1]}"
        else:
            m = re.search(r"(?:chapter|ch|ep)[-_]?(\d+(?:[.-]\d+)?)", low)
            if m:
                chap_part = f"Chapter {m.group(1)}"
    return series_part or "Manga", chap_part or "Chapter"


def dedupe_keep_order(urls):
    seen = set()
    out = []
    for u in urls:
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


def url_pattern_key(url):
    p = urlparse(url)
    segs = [s for s in p.path.split("/") if s]
    folder_segs = segs[:-1] if len(segs) > 1 else segs
    norm_segs = []
    for s in folder_segs:
        if s.isdigit() or re.fullmatch(r"[0-9a-f]{8,}", s, re.I):
            norm_segs.append("*")
        else:
            norm_segs.append(s.lower())
    return (p.netloc.lower(), "/".join(norm_segs))


def pick_best_cluster(urls):
    clusters = {}
    for u in urls:
        key = url_pattern_key(u)
        clusters.setdefault(key, []).append(u)
    if not clusters:
        return []
    best = max(clusters.values(), key=len)
    return dedupe_keep_order(best)


def extract_naver_images(html, base_url):
    soup = BeautifulSoup(html, "html.parser")
    containers = soup.select("#toonLayer, .toon_view_lst, .wt_viewer")
    roots = containers if containers else [soup]
    urls = []
    for root in roots:
        for img in root.find_all("img"):
            for attr in ("data-src", "data-lazy-src", "data-original", "src"):
                val = (img.get(attr) or "").strip()
                if not val or val.startswith("data:"):
                    continue
                full = urljoin(base_url, val)
                low = full.lower()
                if (
                    ("image-comic.pstatic.net" in low or "webtoon-phinf.pstatic.net" in low)
                    and not is_bad_image_url(full)
                    and not any(x in low for x in ("inst_thumbnail", "title_", "/bg_", "mobile_banner"))
                ):
                    urls.append(full)
                    break

    if len(urls) < 2:
        for m in re.finditer(
            r"https?://image-comic\.pstatic\.net/webtoon/\d+/\d+/[^\"'\s<>]+\.(?:jpe?g|png|webp)",
            html,
            re.I,
        ):
            u = m.group(0)
            if not is_bad_image_url(u):
                urls.append(u)

    return dedupe_keep_order(urls)


def _extract_balanced_json_object(text, start_idx):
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


def _extract_ts_reader_pages(raw_html):
    best = []
    for m in re.finditer(r"ts_reader\.run\s*\(\s*\{", raw_html or ""):
        brace_pos = raw_html.find("{", m.start())
        blob = _extract_balanced_json_object(raw_html, brace_pos)
        if not blob:
            continue
        try:
            data = json.loads(blob)
        except Exception:
            try:
                data = json.loads(blob.replace(r"\/", "/"))
            except Exception:
                continue
        sources = data.get("sources") if isinstance(data, dict) else None
        if not isinstance(sources, list):
            continue
        for src_item in sources:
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


def extract_json_pages(html):
    raw_html = str(html or "")
    best = _extract_ts_reader_pages(raw_html)
    unescaped = _deep_unescape(raw_html)
    url_keys = ("url", "src", "image", "image_url", "imageUrl", "img", "original")

    def _pick_item_url(item):
        if not isinstance(item, dict):
            return ""
        for k in url_keys:
            val = item.get(k)
            if isinstance(val, str) and val.strip().startswith("http"):
                return val.strip()
        return ""

    for match in re.finditer(r'"(?:pages|images)"\s*:\s*(\[\s*\{.*?\}\s*\])', unescaped, re.S):
        try:
            arr = json.loads(match.group(1))
        except Exception:
            continue
        if not isinstance(arr, list) or len(arr) < 2:
            continue
        valid = [(item, _pick_item_url(item)) for item in arr]
        valid = [(item, u) for item, u in valid if u]
        if len(valid) >= 2:
            def _safe_order(pair):
                idx_pos, (item, _) = pair
                raw_ord = item.get("order", item.get("number", item.get("index", idx_pos)))
                try:
                    return (float(raw_ord), idx_pos) if raw_ord is not None and not isinstance(raw_ord, bool) else (float(idx_pos), idx_pos)
                except (TypeError, ValueError):
                    return (float(idx_pos), idx_pos)
            valid = [pair for _, pair in sorted(enumerate(valid), key=_safe_order)]
            urls = dedupe_keep_order([u for _, u in valid if not is_bad_image_url(u)])
            if len(urls) > len(best):
                best = urls

    for match in re.finditer(r'"(?:pages|images|chapterImages|chapter_images)"\s*:\s*(\[\s*"https?://[^\]]+\])', unescaped, re.S):
        try:
            arr = json.loads(match.group(1))
        except Exception:
            continue
        if isinstance(arr, list) and len(arr) >= 2:
            urls = dedupe_keep_order([
                u.strip() for u in arr
                if isinstance(u, str) and u.strip().startswith("http") and not is_bad_image_url(u.strip())
            ])
            if len(urls) > len(best):
                best = urls

    if len(best) >= 2:
        return best

    pairs = []
    for m in re.finditer(
        r'\{[^{}]*"order"\s*:\s*(\d+)[^{}]*"(?:url|src|image|image_url|imageUrl)"\s*:\s*"(https?://[^"]+)"[^{}]*\}',
        unescaped,
    ):
        u = m.group(2).strip()
        if is_valid_image_url(u) and not is_bad_image_url(u):
            pairs.append((int(m.group(1)), u))
    if not pairs:
        for m in re.finditer(
            r'\{[^{}]*"(?:url|src|image|image_url|imageUrl)"\s*:\s*"(https?://[^"]+)"[^{}]*"order"\s*:\s*(\d+)[^{}]*\}',
            unescaped,
        ):
            u = m.group(1).strip()
            if is_valid_image_url(u) and not is_bad_image_url(u):
                pairs.append((int(m.group(2)), u))

    if len(pairs) >= 2:
        pairs.sort(key=lambda x: x[0])
        return dedupe_keep_order([u for _, u in pairs])

    return []


def pick_img_src(img, base_url):
    for attr in ("data-src", "data-lazy-src", "data-original", "data-src-url", "data-url", "data-cfsrc", "src"):
        raw = (img.get(attr) or "").strip()
        if not raw or raw.startswith("data:"):
            continue
        full = urljoin(base_url, raw)
        if full.startswith("http") and not is_bad_image_url(full):
            return full
    return ""


def extract_best_fast_images(html, base_url):
    adapter_urls = extract_images_for_url(html, base_url)
    json_urls = extract_json_pages(html)
    dom_urls = extract_dom_images(html, base_url)
    best_legacy = (
        dom_urls if (len(dom_urls) >= len(json_urls) + 2 and len(dom_urls) >= 2) else (json_urls or dom_urls)
    )
    if len(adapter_urls) >= 2:
        if len(best_legacy) >= len(adapter_urls) + 2:
            return best_legacy
        return adapter_urls
    return best_legacy or adapter_urls


def fetch_api_images(ch_url):
    """Calls optional Mihon-style `fetch_images` API hook on the matching site adapter.

    Returns `(urls_list, is_locked_bool)`. Never raises; falls back cleanly to HTML/browser.
    """
    if not ch_url or not str(ch_url).startswith("http"):
        return [], False
    res = None
    try:
        direct_fn = getattr(_sites_pkg, "fetch_images_for_url", None)
        if callable(direct_fn):
            try:
                res = direct_fn(ch_url, requests_mod=requests, timeout=30)
            except TypeError:
                res = direct_fn(ch_url)
        else:
            adapter = None
            for finder_name in ("get_adapter", "adapter_for_url", "match_adapter", "find_adapter"):
                finder = getattr(_sites_pkg, finder_name, None)
                if callable(finder):
                    adapter = finder(ch_url)
                    if adapter is not None:
                        break
            if adapter is not None:
                fn = getattr(adapter, "fetch_images", None)
                if callable(fn):
                    try:
                        res = fn(ch_url, requests_mod=requests, timeout=30)
                    except TypeError:
                        res = fn(ch_url)
    except Exception as e:
        print(f"[api-dl] fetch_images error: {e}")
        return [], False

    if isinstance(res, dict):
        if res.get("_locked") or res.get("_all_paid"):
            return [], True
        res = res.get("images") or res.get("urls") or []
    if isinstance(res, (list, tuple)):
        cleaned = dedupe_keep_order([
            str(u).strip() for u in res
            if isinstance(u, str) and str(u).strip().startswith("http") and not is_bad_image_url(str(u).strip())
        ])
        if len(cleaned) >= 2:
            print(f"[api-dl] fetched {len(cleaned)} page URLs directly via site API.")
            return cleaned, False
    return [], False


def extract_dom_images(html, base_url):
    if "naver.com" in urlparse(base_url).netloc.lower():
        naver_imgs = extract_naver_images(html, base_url)
        if len(naver_imgs) >= 2:
            return naver_imgs

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(["header", "footer", "nav", "aside", "script", "style"]):
        tag.decompose()

    for selector in READER_SELECTORS:
        box = soup.select_one(selector)
        if not box:
            continue
        box_imgs = []
        for img in box.find_all("img"):
            if img.find_parent("a"):
                continue
            full = pick_img_src(img, base_url)
            if full:
                box_imgs.append(full)
        box_imgs = dedupe_keep_order(box_imgs)
        if len(box_imgs) >= 2:
            return box_imgs

    alt_pages = []
    plain_imgs = []

    for img in soup.find_all("img"):
        if img.find_parent("a"):
            continue
        full = pick_img_src(img, base_url)
        if not full:
            continue

        alt = (img.get("alt") or "").lower()
        if "chapter" in alt or "page" in alt:
            alt_pages.append(full)
        plain_imgs.append(full)

    if len(alt_pages) >= 2:
        return dedupe_keep_order(alt_pages)

    if len(plain_imgs) >= 2:
        best = pick_best_cluster(plain_imgs)
        if len(best) >= 2:
            return best
        return dedupe_keep_order(plain_imgs)

    return []


def fetch_html_fast(url):
    parsed = urlparse(url)
    is_naver = "naver.com" in parsed.netloc.lower()
    is_webtoons = "webtoons.com" in parsed.netloc.lower()
    origin = f"{parsed.scheme}://{parsed.netloc}/" if parsed.scheme and parsed.netloc else ""
    for attempt, fp in enumerate(("chrome124", "chrome131", "safari17_0")):
        headers = dict(PAGE_HEADERS)
        req_cookies = None
        if is_naver:
            headers["Referer"] = "https://m.comic.naver.com/"
        elif is_webtoons:
            headers["Referer"] = "https://www.webtoons.com/"
            req_cookies = {"ageGatePass": "true", "needGDPR": "false", "locale": "en"}
        elif attempt > 0 and origin:
            headers["Referer"] = origin
        try:
            r = creq.get(url, headers=headers, cookies=req_cookies, impersonate=fp, timeout=30)
        except Exception as e:
            print(f"[fast:{fp}] error: {e}")
            continue
        print(f"[fast:{fp}] status={r.status_code}, len={len(r.text)}")
        if r.status_code in (404, 410):
            return None
        if r.status_code in (403, 429, 503):
            continue
        if r.status_code != 200:
            return None
        soup = BeautifulSoup(r.text[:4000], "html.parser")
        title = soup.title.get_text(strip=True) if soup.title else "(no title)"
        print(f"[fast:{fp}] title={title[:80]}")
        if _is_cf_or_blocked_page(title, r.text, r.status_code):
            print(f"[fast:{fp}] blocked/CF challenge detected; retrying next profile.")
            continue
        return r.text
    return None


def safe_goto(page, url, timeout=60000):
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout)
    except Exception as e:
        if "NS_BINDING_ABORTED" in str(e):
            print("[browser] NS_BINDING_ABORTED during redirect; waiting...")
            page.wait_for_timeout(4000)
        else:
            raise


def capture_locator_image(page, loc, captured, req_headers):
    try:
        info = loc.evaluate(
            """(el) => {
                const tag = el.tagName.toLowerCase();
                if (tag === 'canvas') {
                    if (el.width < 250 || el.height < 250) return { kind: 'skip' };
                    try {
                        return { kind: 'dataurl', data: el.toDataURL('image/jpeg', 0.92) };
                    } catch (e) {
                        return { kind: 'screenshot' };
                    }
                }
                if (tag === 'img') {
                    if (!el.complete || el.naturalWidth < 250 || el.naturalHeight < 150) return { kind: 'skip' };
                    return { kind: 'img', src: el.currentSrc || el.src || '' };
                }
                return { kind: 'skip' };
            }"""
        )
    except Exception:
        return None

    kind = info.get("kind")
    if kind == "dataurl":
        data_url = info.get("data", "")
        if "," in data_url:
            raw = base64.b64decode(data_url.split(",", 1)[1])
            if len(raw) >= 3000:
                return ".jpg", raw

    if kind == "screenshot":
        try:
            raw = loc.screenshot(type="jpeg", quality=92)
            if len(raw) >= 3000:
                return ".jpg", raw
        except Exception:
            return None

    if kind == "img":
        src = info.get("src", "")
        if src in captured:
            ctype, body = captured[src]
            ext = MIME_EXT.get(ctype) or Path(urlparse(src).path).suffix.lower() or ".jpg"
            if ext not in (".jpg", ".jpeg", ".png", ".webp", ".avif"):
                ext = ".jpg"
            return ext, body
        if src.startswith("http"):
            try:
                resp = page.context.request.get(src, headers=req_headers, timeout=25000)
                if resp.status == 200:
                    body = resp.body()
                    if len(body) >= 3000 and not body[:20].lstrip().lower().startswith((b"<!doctype", b"<html")):
                        ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                        ext = MIME_EXT.get(ctype) or Path(urlparse(src).path).suffix.lower() or ".jpg"
                        if ext not in (".jpg", ".jpeg", ".png", ".webp", ".avif"):
                            ext = ".jpg"
                        return ext, body
            except Exception:
                pass
        try:
            raw = loc.screenshot(type="jpeg", quality=92)
            if len(raw) >= 3000:
                return ".jpg", raw
        except Exception:
            pass

    return None


def extract_mangafire_on_page(page, url, captured):
    safe_goto(page, url, timeout=60000)
    page.wait_for_timeout(5000)
    try:
        page.wait_for_selector("canvas, .pages img, .page img, main img", timeout=20000)
    except Exception:
        pass
    page.wait_for_timeout(2000)

    try:
        switched = page.evaluate(
            """() => {
                const selectors = [
                    '[data-value="longstrip"]',
                    '[data-name="longstrip"]',
                    '[data-type="longstrip"]',
                ];
                for (const s of selectors) {
                    const el = document.querySelector(s);
                    if (el) { el.click(); return true; }
                }
                const btns = Array.from(document.querySelectorAll('button, a, li, div[role="button"]'));
                for (const b of btns) {
                    const txt = (b.innerText || '').trim().toLowerCase();
                    if (txt === 'long strip' || txt === 'vertical') {
                        b.click();
                        return true;
                    }
                }
                return false;
            }"""
        )
        if switched:
            print("[mangafire] switched to longstrip mode.")
            page.wait_for_timeout(2500)
    except Exception:
        pass

    cur_url = page.url or url
    parsed_ref = urlparse(cur_url)
    req_headers = {
        "Referer": cur_url,
        "Origin": f"{parsed_ref.scheme}://{parsed_ref.netloc}",
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }

    images = []
    seen_hashes = set()

    def collect_visible_pages():
        page_boxes = page.locator(".pages .page, .reader .page, main .page")
        count = page_boxes.count()
        if count >= 2:
            targets = [(page_boxes.nth(i), True) for i in range(min(count, 160))]
        else:
            media = page.locator("canvas, .pages img, main img")
            mcount = media.count()
            targets = [(media.nth(i), False) for i in range(min(mcount, 160))]

        for loc, is_box in targets:
            try:
                loc.evaluate("el => el.scrollIntoView({ behavior: 'instant', block: 'center' })")
            except Exception:
                continue

            res = None
            for _ in range(10):
                target_loc = loc
                if is_box:
                    c_loc = loc.locator("canvas").first
                    i_loc = loc.locator("img").first
                    if c_loc.count() > 0:
                        target_loc = c_loc
                    elif i_loc.count() > 0:
                        target_loc = i_loc
                    else:
                        page.wait_for_timeout(400)
                        continue
                res = capture_locator_image(page, target_loc, captured, req_headers)
                if res:
                    break
                page.wait_for_timeout(450)

            if res:
                ext, raw = res
                digest = hashlib.md5(raw).hexdigest()
                if digest not in seen_hashes:
                    seen_hashes.add(digest)
                    images.append((f"{len(images) + 1:03d}{ext}", raw))

    collect_visible_pages()

    if len(images) <= 1:
        print("[mangafire] single-page fallback mode...")
        same_streak = 0
        for _ in range(120):
            page.keyboard.press("ArrowRight")
            page.wait_for_timeout(1400)
            found_new = False
            media = page.locator("canvas, .pages img, main img")
            for i in range(min(media.count(), 10)):
                loc = media.nth(i)
                try:
                    if not loc.is_visible():
                        continue
                except Exception:
                    continue
                res = capture_locator_image(page, loc, captured, req_headers)
                if res:
                    ext, raw = res
                    digest = hashlib.md5(raw).hexdigest()
                    if digest not in seen_hashes:
                        seen_hashes.add(digest)
                        images.append((f"{len(images) + 1:03d}{ext}", raw))
                        found_new = True
            if found_new:
                same_streak = 0
            else:
                same_streak += 1
                if same_streak >= 3:
                    break

    print(f"[mangafire] collected {len(images)} rendered pages.")
    html = page.content()
    cookies = {c["name"]: c["value"] for c in page.context.cookies()}
    return html, [], cookies, images


def _create_camoufox_context():
    """Creates a stealth Camoufox/Camoucat context matched to Linux Xvfb without OS/canvas fingerprint leaks."""
    from camoufox.sync_api import Camoufox

    use_headed = bool(os.environ.get("DISPLAY"))
    base_kwargs = {"headless": (False if use_headed else True), "geoip": True}
    optional_keys = []
    if sys.platform.startswith("linux"):
        optional_keys.append(("os", "linux"))
    if use_headed:
        optional_keys.append(("humanize", True))
    optional_keys.append(("i_know_what_im_doing", True))

    kwargs = dict(base_kwargs)
    for k, v in optional_keys:
        kwargs[k] = v

    while True:
        try:
            return Camoufox(**kwargs)
        except TypeError as e:
            err_msg = str(e)
            dropped = False
            for k, _ in list(optional_keys):
                if k in kwargs and (k in err_msg or "unexpected keyword" in err_msg):
                    kwargs.pop(k, None)
                    dropped = True
                    if k in err_msg:
                        break
            if not dropped:
                for k, _ in reversed(optional_keys):
                    if k in kwargs:
                        kwargs.pop(k, None)
                        dropped = True
                        break
            if not dropped:
                return Camoufox(**base_kwargs)


def _has_host_cf_clearance(page, target_url=None):
    """Checks specifically if cf_clearance exists for the current/target host (not another domain)."""
    check_url = target_url or getattr(page, "url", "") or ""
    target_host = urlparse(check_url).netloc.lower().split(":", 1)[0]
    try:
        cookies = page.context.cookies([check_url]) if check_url.startswith("http") else page.context.cookies()
    except Exception:
        try:
            cookies = page.context.cookies()
        except Exception:
            return False
    for c in cookies:
        if c.get("name") != "cf_clearance":
            continue
        dom = (c.get("domain") or "").lstrip(".").lower()
        if not target_host or not dom or target_host == dom or target_host.endswith("." + dom):
            return True
    return False


def _click_turnstile_widget(page, attempt=1, label="cf"):
    """Finds and clicks the Cloudflare Turnstile checkbox across cross-origin frames and closed Shadow DOM wrappers."""
    x_offsets = (28.0, 32.0, 26.0, 35.0, 30.0)
    x_off = x_offsets[(attempt - 1) % len(x_offsets)]
    y_jitter = (-2.0, 0.0, 2.0, -1.0, 1.0)[(attempt - 1) % 5]

    frame_urls = []
    for frame in page.frames:
        f_url = (frame.url or "").lower()
        if f_url and f_url != "about:blank":
            frame_urls.append(f_url[:90])
        if any(tok in f_url for tok in ("challenges.cloudflare.com", "turnstile", "/cdn-cgi/challenge-platform/")):
            try:
                el = frame.frame_element()
                box = el.bounding_box()
                if box and box["width"] > 10 and box["height"] > 10:
                    cx = box["x"] + min(x_off, box["width"] * 0.25)
                    cy = box["y"] + (box["height"] / 2.0) + y_jitter
                    page.mouse.move(max(1.0, cx - 35), max(1.0, cy - 14), steps=10)
                    page.mouse.move(cx, cy, steps=14)
                    page.wait_for_timeout(240)
                    page.mouse.down()
                    page.wait_for_timeout(85)
                    page.mouse.up()
                    print(f"[{label}] clicked turnstile frame at ({int(cx)}, {int(cy)}) box=({int(box['width'])}x{int(box['height'])})")
                    return True
            except Exception as e:
                print(f"[{label}] frame click err: {str(e)[:60]}")

    try:
        box = page.evaluate(
            """() => {
                const sels = [
                    'iframe[src*="challenges.cloudflare.com"]',
                    'iframe[src*="turnstile"]',
                    'iframe[src*="challenge-platform"]',
                    '.cf-turnstile',
                    '#turnstile-wrapper',
                    'input[name="cf-turnstile-response"]',
                    '#challenge-stage',
                ];
                let fallback = null;
                for (const s of sels) {
                    const els = document.querySelectorAll(s);
                    for (const el of els) {
                        let target = el;
                        if (el.tagName === 'INPUT' && el.parentElement) {
                            target = el.parentElement;
                            if (target.getBoundingClientRect().width < 20 && target.parentElement) {
                                target = target.parentElement;
                            }
                        }
                        const r = target.getBoundingClientRect();
                        if (r.width > 10 && r.height > 10) {
                            const rectObj = { x: r.x, y: r.y, width: r.width, height: r.height };
                            if (r.width >= 200 && r.width <= 450 && r.height >= 45 && r.height <= 120) {
                                return rectObj;
                            }
                            if (!fallback) fallback = rectObj;
                        }
                    }
                }
                return fallback;
            }"""
        )
        if box:
            cx = box["x"] + min(x_off, box["width"] * 0.22)
            cy = box["y"] + (box["height"] / 2.0) + y_jitter
            page.mouse.move(max(1.0, cx - 30), max(1.0, cy - 10), steps=10)
            page.mouse.move(cx, cy, steps=14)
            page.wait_for_timeout(240)
            page.mouse.down()
            page.wait_for_timeout(85)
            page.mouse.up()
            print(f"[{label}] clicked turnstile box at ({int(cx)}, {int(cy)}) box=({int(box['width'])}x{int(box['height'])})")
            return True
    except Exception as e:
        print(f"[{label}] box click err: {str(e)[:60]}")

    if attempt <= 2 and frame_urls:
        print(f"[{label}] no clickable turnstile found; frames={frame_urls[:4]}")
    return False


def fetch_hivetoon_in_browser(page, target_urls, captured):
    browser_images = []
    for idx, img_url in enumerate(target_urls, start=1):
        if img_url in captured:
            ctype, body = captured[img_url]
            ext = _detect_image_ext(body, ctype, img_url)
            browser_images.append((f"{idx:03d}{ext}", body))
    if len(browser_images) >= 2:
        print(f"[browser][hivetoon] captured {len(browser_images)}/{len(target_urls)} directly.")
        return browser_images

    storage_host = urlparse(target_urls[0]).netloc.lower()
    print(f"[browser][hivetoon] opening {storage_host} directly for Turnstile clearance...")
    safe_goto(page, target_urls[0], timeout=45000)

    cleared = False
    for attempt in range(1, 9):
        page.wait_for_timeout(4500)
        try:
            state = page.evaluate(
                """() => {
                    const img = document.querySelector('img');
                    const imgLoaded = !!(img && img.complete && img.naturalWidth >= 250);
                    return {
                        title: document.title || '',
                        ctype: document.contentType || '',
                        imgLoaded,
                    };
                }"""
            )
        except Exception:
            state = {"title": "", "ctype": "", "imgLoaded": False}

        has_cf = _has_host_cf_clearance(page, target_urls[0])
        title_low = (state.get("title") or "").lower()
        ctype_low = (state.get("ctype") or "").lower()
        is_challenge = (
            "just a moment" in title_low
            or "attention required" in title_low
            or "security" in title_low
        )
        got_first = target_urls[0] in captured

        print(
            f"[browser][hivetoon] attempt {attempt}/8: "
            f"title={state.get('title', '')[:45]} ctype={ctype_low} "
            f"imgLoaded={state.get('imgLoaded')} cf_clearance({storage_host})={has_cf}"
        )

        if got_first or ctype_low.startswith("image/") or state.get("imgLoaded") or (has_cf and not is_challenge):
            cleared = True
            break

        # Let attempt 1 finish auto-JS verification before clicking
        if attempt == 1:
            page.wait_for_timeout(3000)
            if target_urls[0] in captured or _has_host_cf_clearance(page, target_urls[0]):
                cleared = True
                break

        _click_turnstile_widget(page, attempt=attempt, label="browser][hivetoon")

    print(f"[browser][hivetoon] clearance_passed={cleared}, fetching {len(target_urls)} images in-page...")
    browser_images = []
    req_hdrs = {
        "Referer": "https://hivetoons.org/",
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }
    for idx, img_url in enumerate(target_urls, start=1):
        if img_url in captured:
            ctype, body = captured[img_url]
            ext = _detect_image_ext(body, ctype, img_url)
            browser_images.append((f"{idx:03d}{ext}", body))
            continue

        try:
            res = page.evaluate(
                """async (u) => {
                    try {
                        const r = await fetch(u, { credentials: 'include', cache: 'no-store' });
                        const ctype = (r.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
                        if (!r.ok) return { ok: false, status: r.status, ctype };
                        const buf = await r.arrayBuffer();
                        if (buf.byteLength < 3000) return { ok: false, status: r.status, ctype, size: buf.byteLength };
                        const bytes = new Uint8Array(buf);
                        let bin = '';
                        const chunk = 0x4000;
                        for (let i = 0; i < bytes.length; i += chunk) {
                            bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
                        }
                        return { ok: true, ctype, b64: btoa(bin) };
                    } catch (e) {
                        return { ok: false, err: String(e) };
                    }
                }""",
                img_url,
            )
        except Exception as e:
            res = {"ok": False, "err": str(e)[:80]}

        if res and res.get("ok") and res.get("b64"):
            body = base64.b64decode(res["b64"])
            if _is_valid_image_bytes(body):
                ctype = res.get("ctype") or ""
                ext = _detect_image_ext(body, ctype, img_url)
                browser_images.append((f"{idx:03d}{ext}", body))
                continue

        # Fallback to Playwright context request with cleared cookies
        try:
            resp = page.context.request.get(img_url, headers=req_hdrs, timeout=25000)
            if resp.status == 200:
                body = resp.body()
                if _is_valid_image_bytes(body):
                    ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                    ext = _detect_image_ext(body, ctype, img_url)
                    browser_images.append((f"{idx:03d}{ext}", body))
                    continue
        except Exception:
            pass

        if idx <= 2:
            print(f"[browser][hivetoon] in-page fetch {idx} failed: {res}")
        if idx >= 2 and len(browser_images) == 0:
            print("[browser][hivetoon] first 2 in-page fetches failed; stopping.")
            break

    print(f"[browser][hivetoon] collected {len(browser_images)}/{len(target_urls)} images.")
    return browser_images


def fetch_browser_on_page(page, url):
    captured = {}

    def handle_response(resp):
        try:
            if resp.status == 200:
                ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                if ctype.startswith("image/") or IMG_EXT_RE.search(resp.url):
                    body = resp.body()
                    if _is_valid_image_bytes(body):
                        captured[resp.url] = (ctype, body)
                        req_url = getattr(resp.request, "url", None)
                        if req_url and req_url != resp.url:
                            captured[req_url] = (ctype, body)
        except Exception:
            pass

    page.on("response", handle_response)
    try:
        if is_browser_required_url(url):
            return extract_mangafire_on_page(page, url, captured)

        safe_goto(page, url, timeout=60000)
        smart_clear_cloudflare(page, label="chapter", max_attempts=6)
        page.wait_for_timeout(1500)

        last_height = 0
        stable_bottom = 0
        for _ in range(90):
            info = page.evaluate(
                """() => {
                    const vh = window.innerHeight || 768;
                    const docEl = document.scrollingElement || document.documentElement || document.body;
                    let bestEl = null;
                    let bestOverflow = Math.max(0, (docEl ? docEl.scrollHeight : 0) - vh);

                    const candidates = document.querySelectorAll('main, section, div');
                    for (const el of candidates) {
                        const sh = el.scrollHeight || 0;
                        const ch = el.clientHeight || 0;
                        if (sh <= ch + 300 || ch < 300) continue;
                        const st = getComputedStyle(el);
                        if (st.overflowY !== 'auto' && st.overflowY !== 'scroll') continue;
                        const rect = el.getBoundingClientRect();
                        if (rect.width < 320 || rect.height < 300) continue;
                        if ((sh - ch) > bestOverflow + 200) {
                            bestOverflow = sh - ch;
                            bestEl = el;
                        }
                    }

                    if (bestEl) {
                        bestEl.scrollTop += Math.max(1200, Math.floor(vh * 1.2));
                        const sy = Math.round(bestEl.scrollTop);
                        const sh = Math.round(bestEl.scrollHeight);
                        const ch = Math.round(bestEl.clientHeight);
                        return { sh, atBottom: (sy + ch) >= (sh - 200), mode: 'container' };
                    }
                    window.scrollBy(0, 2600);
                    const sh = Math.max(
                        document.body ? document.body.scrollHeight : 0,
                        document.documentElement ? document.documentElement.scrollHeight : 0
                    );
                    const atBottom = (window.scrollY + window.innerHeight) >= (sh - 200);
                    return { sh, atBottom, mode: 'window' };
                }"""
            )
            page.wait_for_timeout(350)
            sh = info.get("sh", 0) if isinstance(info, dict) else 0
            at_bottom = bool(info.get("atBottom")) if isinstance(info, dict) else False
            if at_bottom and sh == last_height:
                stable_bottom += 1
                if stable_bottom >= 3:
                    break
            else:
                stable_bottom = 0
            last_height = sh
        page.wait_for_timeout(2000)

        title = page.title()
        cur_url = getattr(page, "url", "") or url
        js_info = page.evaluate(
            """() => {
                const allImgs = Array.from(document.querySelectorAll('img'));
                const wide = [];
                for (const img of allImgs) {
                    const src = img.currentSrc || img.src || img.getAttribute('data-src') || '';
                    if (!src || src.startsWith('data:')) continue;
                    if (img.closest('a, header, footer, nav, aside')) continue;
                    if (img.naturalWidth >= 450 && img.naturalHeight >= 80) {
                        wide.push(src);
                    }
                }
                return { total: allImgs.length, wide };
            }"""
        )

        html = page.content()
        cookies = {c["name"]: c["value"] for c in page.context.cookies()}

        print(f"[browser] title={title[:80]}, total_imgs={js_info['total']}, wide_imgs={len(js_info['wide'])}, captured={len(captured)}")
        wide_clean = dedupe_keep_order([u for u in js_info["wide"] if not is_bad_image_url(u)])
        if len(wide_clean) >= 2:
            best = pick_best_cluster(wide_clean)
            if len(best) >= 2:
                wide_clean = best

        adapter_urls = extract_images_for_url(html, cur_url)
        json_urls = extract_json_pages(html)
        dom_urls = extract_dom_images(html, cur_url)
        target_urls = wide_clean
        if len(adapter_urls) >= max(2, len(target_urls) + 2):
            target_urls = adapter_urls
        elif len(json_urls) >= max(2, len(target_urls) + 2):
            target_urls = json_urls
        elif len(dom_urls) >= max(2, len(target_urls) + 2, int(len(target_urls) * 1.25)):
            target_urls = dom_urls
        elif len(target_urls) < 2:
            target_urls = adapter_urls or json_urls or dom_urls

        browser_images = []

        if len(target_urls) >= 2 and (
            "hivetoon" in urlparse(url).netloc.lower()
            or "hivetoon" in target_urls[0].lower()
        ):
            browser_images = fetch_hivetoon_in_browser(page, target_urls, captured)
            cookies = {c["name"]: c["value"] for c in page.context.cookies()}
            return html, target_urls, cookies, browser_images

        if len(target_urls) >= 2:
            parsed_ref = urlparse(cur_url)
            accept_hdr = "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"
            hdr_variants = []
            if "naver.com" not in parsed_ref.netloc.lower() and parsed_ref.scheme and parsed_ref.netloc:
                hdr_variants.append({
                    "Referer": cur_url,
                    "Origin": f"{parsed_ref.scheme}://{parsed_ref.netloc}",
                    "Accept": accept_hdr,
                })
            hdr_variants.append({"Referer": cur_url, "Accept": accept_hdr})
            hdr_variants.append({"Accept": accept_hdr})
            best_hdr_idx = 0

            for idx, img_url in enumerate(target_urls, start=1):
                if img_url in captured:
                    ctype, body = captured[img_url]
                    ext = _detect_image_ext(body, ctype, img_url)
                    browser_images.append((f"{idx:03d}{ext}", body))
                    continue

                saved = False
                order = [best_hdr_idx] + [i for i in range(len(hdr_variants)) if i != best_hdr_idx]
                for hi in order:
                    try:
                        resp = page.context.request.get(img_url, headers=hdr_variants[hi], timeout=30000)
                        if resp.status == 200:
                            body = resp.body()
                            if _is_valid_image_bytes(body):
                                ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                                ext = _detect_image_ext(body, ctype, img_url)
                                browser_images.append((f"{idx:03d}{ext}", body))
                                best_hdr_idx = hi
                                saved = True
                                break
                    except Exception:
                        pass
                    time.sleep(0.35)

                if not saved:
                    body, ctype = _smart_fetch_in_page(page, img_url)
                    if body:
                        ext = _detect_image_ext(body, ctype, img_url)
                        browser_images.append((f"{idx:03d}{ext}", body))
            print(f"[browser] collected {len(browser_images)}/{len(target_urls)} images.")
        elif cur_url != url and DL_PAYWALL_URL_RE.search(urlparse(cur_url).path or ""):
            html = f"{_PAYWALL_REDIRECT_MARKER}{cur_url}-->" + (html or "")

        return html, target_urls, cookies, browser_images
    finally:
        try:
            page.remove_listener("response", handle_response)
        except Exception:
            pass


def fetch_browser_data(url):
    with _create_camoufox_context() as browser:
        page = browser.new_page()
        try:
            return fetch_browser_on_page(page, url)
        finally:
            try:
                page.close()
            except Exception:
                pass


def download_hivetoon_images(img_urls, referer, cookies=None):
    session = creq.Session(impersonate="chrome124")
    if cookies:
        session.cookies.update(cookies)

    base_accept = "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"
    header_variants = [
        (
            "no-ref",
            {
                "Accept": base_accept,
                "Accept-Language": "en-US,en;q=0.9",
            },
        ),
        (
            "org-ref",
            {
                "Referer": "https://hivetoons.org/",
                "Accept": base_accept,
                "Accept-Language": "en-US,en;q=0.9",
                "Sec-Fetch-Dest": "image",
                "Sec-Fetch-Mode": "no-cors",
                "Sec-Fetch-Site": "cross-site",
            },
        ),
        (
            "com-ref",
            {
                "Referer": "https://hivetoon.com/",
                "Accept": base_accept,
                "Accept-Language": "en-US,en;q=0.9",
            },
        ),
        (
            "hivecomic-ref",
            {
                "Referer": "https://hivecomic.com/",
                "Accept": base_accept,
                "Accept-Language": "en-US,en;q=0.9",
            },
        ),
    ]

    probe_url = img_urls[0]
    chosen_mode = None
    chosen_headers = None
    probe_result = None

    try:
        for name, hdrs in header_variants:
            try:
                r = session.get(probe_url, headers=hdrs, timeout=20)
                ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                if r.status_code == 200 and len(r.content) >= 3000 and (
                    ctype.startswith("image/")
                    or not r.content[:20].lstrip().lower().startswith((b"<!doctype", b"<html"))
                ):
                    chosen_mode = "direct"
                    chosen_headers = hdrs
                    probe_result = (r.content, ctype)
                    print(f"[hivetoon] direct mode worked: {name}")
                    break
                srv = r.headers.get("server", "")
                cf = r.headers.get("cf-mitigated", "")
                print(f"[hivetoon] probe {name} -> status={r.status_code} server={srv} cf={cf}")
            except Exception as e:
                print(f"[hivetoon] probe {name} error: {str(e)[:60]}")

        proxy_raw = os.environ.get("LUACOMIC_PROXY", "").strip()
        proxy_dict = (
            {"http": proxy_raw, "https": proxy_raw}
            if proxy_raw.startswith(("http://", "https://", "socks")) and "?url=" not in proxy_raw
            else None
        )
        if not chosen_mode and proxy_raw:
            try:
                p_hdrs = header_variants[1][1]
                if proxy_dict:
                    r = session.get(probe_url, headers=p_hdrs, proxies=proxy_dict, timeout=25)
                else:
                    sep = "&" if "?" in proxy_raw else "?"
                    r = session.get(f"{proxy_raw}{sep}url={quote(probe_url, safe='')}", headers=p_hdrs, timeout=25)
                ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                if r.status_code == 200 and _is_valid_image_bytes(r.content):
                    chosen_mode = "proxy"
                    chosen_headers = p_hdrs
                    probe_result = (r.content, ctype)
                    print("[hivetoon] LUACOMIC_PROXY mode worked.")
                else:
                    print(f"[hivetoon] proxy probe failed: status={r.status_code}")
            except Exception as e:
                print(f"[hivetoon] proxy probe error: {str(e)[:60]}")

        if not chosen_mode:
            try:
                wsrv_probe = f"https://wsrv.nl/?url={quote(probe_url, safe='')}&q=95"
                r = requests.get(wsrv_probe, headers={"Accept": "image/*,*/*;q=0.8"}, timeout=25)
                ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                if r.status_code == 200 and len(r.content) >= 3000 and ctype.startswith("image/"):
                    chosen_mode = "wsrv"
                    probe_result = (r.content, ctype)
                    print("[hivetoon] wsrv proxy mode worked.")
                else:
                    print(f"[hivetoon] wsrv probe failed: status={r.status_code} body={r.text[:100]}")
            except Exception as e:
                print(f"[hivetoon] wsrv probe error: {str(e)[:60]}")

        if not chosen_mode:
            return []

        downloaded = []
        for idx, url in enumerate(img_urls, start=1):
            content = None
            ext = ".jpg"
            if idx == 1 and probe_result is not None:
                content, ctype = probe_result
                ext = _detect_image_ext(content, ctype, url)
            else:
                for attempt in range(2):
                    try:
                        if chosen_mode == "direct":
                            r = session.get(url, headers=chosen_headers, timeout=25)
                        elif chosen_mode == "proxy":
                            if proxy_dict:
                                r = session.get(url, headers=chosen_headers, proxies=proxy_dict, timeout=30)
                            else:
                                sep = "&" if "?" in proxy_raw else "?"
                                r = session.get(f"{proxy_raw}{sep}url={quote(url, safe='')}", headers=chosen_headers, timeout=30)
                        else:
                            wsrv_url = f"https://wsrv.nl/?url={quote(url, safe='')}&q=95"
                            r = requests.get(wsrv_url, headers={"Accept": "image/*,*/*;q=0.8"}, timeout=30)
                        if r.status_code == 200 and _is_valid_image_bytes(r.content):
                            ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                            content = r.content
                            ext = _detect_image_ext(content, ctype, url)
                            break
                    except Exception:
                        pass
                    time.sleep(0.5)

            if content:
                downloaded.append((f"{idx:03d}{ext}", content))

        return downloaded
    finally:
        session.close()


def _comix_candidate_urls(raw_url):
    """Expands a Comix page URL with `#alt=host1,host2` into [primary, alt1?r=1, alt2?r=2, ...]."""
    s = str(raw_url or "").strip()
    if "#alt=" not in s:
        return [s.split("#", 1)[0]] if s else []
    base_url, frag = s.split("#alt=", 1)
    alts = [h.strip() for h in frag.split(",") if h.strip()]
    out = [base_url]
    parsed = urlparse(base_url)
    for i, alt_host in enumerate(alts, start=1):
        sep = "&" if parsed.query else "?"
        alt_url = parsed._replace(netloc=alt_host).geturl() + f"{sep}r={i}"
        out.append(alt_url)
    return out


def download_comix_images(img_urls, cookies=None):
    """Mihon-exact Comix image downloader: no Referer header, altHosts (?r=1..N) fallback, optional proxy & wsrv rescue."""
    if not img_urls:
        return []
    no_ref_headers = {
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    proxy_raw = os.environ.get("LUACOMIC_PROXY", "").strip()
    proxies = {"http": proxy_raw, "https": proxy_raw} if proxy_raw.startswith(("http://", "https://", "socks")) and "?url=" not in proxy_raw else None

    session = creq.Session(impersonate="chrome131")
    if cookies:
        session.cookies.update(cookies)

    downloaded = []
    try:
        for idx, raw_url in enumerate(img_urls, start=1):
            candidates = _comix_candidate_urls(raw_url)
            content = None
            ext = ".jpg"

            for cand_u in candidates:
                try:
                    r = session.get(cand_u, headers=no_ref_headers, timeout=25)
                    if r.status_code == 200 and _is_valid_image_bytes(r.content):
                        ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                        content = r.content
                        ext = _detect_image_ext(content, ctype, cand_u)
                        break
                except Exception:
                    pass

            if not content and proxy_raw:
                primary_u = candidates[0] if candidates else raw_url.split("#", 1)[0]
                try:
                    if proxies:
                        r = session.get(primary_u, headers=no_ref_headers, proxies=proxies, timeout=30)
                    else:
                        sep = "&" if "?" in proxy_raw else "?"
                        r = session.get(f"{proxy_raw}{sep}url={quote(primary_u, safe='')}", headers=no_ref_headers, timeout=30)
                    if r.status_code == 200 and _is_valid_image_bytes(r.content):
                        ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                        content = r.content
                        ext = _detect_image_ext(content, ctype, primary_u)
                except Exception:
                    pass

            if not content and candidates:
                primary_u = candidates[0]
                try:
                    r = session.get(f"https://wsrv.nl/?url={quote(primary_u, safe='')}&q=95", headers=no_ref_headers, timeout=25)
                    if r.status_code == 200 and _is_valid_image_bytes(r.content):
                        ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                        content = r.content
                        ext = _detect_image_ext(content, ctype, primary_u)
                except Exception:
                    pass

            if content:
                downloaded.append((f"{idx:03d}{ext}", content))
            elif idx <= 3:
                print(f"[comix-dl] page {idx} failed across {len(candidates)} host(s).")
        return downloaded
    finally:
        session.close()


def fetch_comix_via_camoufox_api(url):
    """Extracts Comix site key in Camoufox, fetches exact API page list, and downloads images without Referer."""
    comix_mod = getattr(_sites_pkg, "comix", None)
    fn = getattr(comix_mod, "fetch_images_with_browser", None) if comix_mod else None
    if not callable(fn):
        return [], 0

    ctx_mgr = _create_camoufox_context()

    img_urls = []
    cookies = {}
    with ctx_mgr as browser:
        page = browser.new_page()
        try:
            img_urls, cookies = fn(url, page, clear_cf_fn=smart_clear_cloudflare, timeout=30)
        finally:
            try:
                page.close()
            except Exception:
                pass

    if len(img_urls) < 2:
        return [], 0

    images = download_comix_images(img_urls, cookies=cookies)
    print(f"[comix-mihon] downloaded {len(images)}/{len(img_urls)} pages via Mihon API + no-Referer/altHosts.")
    return images, len(img_urls)


def fetch_mangafire_via_v2_api(url):
    """Fetches exact MangaFire v2 page URLs via Mihon VRF + AES-GCM API in Camoufox, then downloads all pages."""
    mf_mod = getattr(_sites_pkg, "mangafire", None)
    fn = getattr(mf_mod, "fetch_images_with_browser", None) if mf_mod else None
    if not callable(fn):
        return [], 0

    ctx_mgr = _create_camoufox_context()
    with ctx_mgr as browser:
        page = browser.new_page()
        try:
            img_urls, cookies = fn(url, page, clear_cf_fn=smart_clear_cloudflare, timeout=30)
            if len(img_urls) < 2:
                return [], 0

            images = download_all_images(img_urls, "https://mangafire.to/", cookies=cookies)
            have_idxs = {_page_index_from_name(fname, -1) for fname, _ in images}

            if len(have_idxs) < len(img_urls):
                req_hdrs = {
                    "Referer": "https://mangafire.to/",
                    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                }
                extra = []
                for idx, img_u in enumerate(img_urls, start=1):
                    if idx in have_idxs:
                        continue
                    try:
                        resp = page.context.request.get(img_u, headers=req_hdrs, timeout=30000)
                        if resp.status == 200:
                            body = resp.body()
                            if _is_valid_image_bytes(body):
                                ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                                ext = _detect_image_ext(body, ctype, img_u)
                                extra.append((f"{idx:03d}{ext}", body))
                                continue
                    except Exception:
                        pass
                    body, ctype = _smart_fetch_in_page(page, img_u)
                    if body:
                        ext = _detect_image_ext(body, ctype, img_u)
                        extra.append((f"{idx:03d}{ext}", body))
                if extra:
                    images = merge_indexed_images(images, extra)

            print(f"[mangafire-v2] downloaded {len(images)}/{len(img_urls)} pages via Mihon API v2.")
            return images, len(img_urls)
        finally:
            try:
                page.close()
            except Exception:
                pass


def _build_image_header_variants(referer):
    parsed_ref = urlparse(referer or "")
    base_accept = {
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    host_low = parsed_ref.netloc.lower()
    is_naver = "naver.com" in host_low
    is_webtoons = "webtoons.com" in host_low
    origin = f"{parsed_ref.scheme}://{parsed_ref.netloc}" if parsed_ref.scheme and parsed_ref.netloc else ""
    variants = []
    if is_webtoons:
        variants.append({"Referer": "https://www.webtoons.com/", **base_accept})
    if referer and origin and not is_naver and not is_webtoons:
        variants.append({"Referer": referer, "Origin": origin, **base_accept})
    if referer:
        variants.append({"Referer": referer, **base_accept})
    if origin:
        variants.append({"Referer": f"{origin}/", **base_accept})
    variants.append(dict(base_accept))
    return variants


def _retry_after_delay(resp, default_delay):
    ra = (resp.headers.get("retry-after") or "").strip() if hasattr(resp, "headers") else ""
    if ra.isdigit():
        return max(1.0, min(float(ra), 10.0))
    return default_delay


def download_all_images(img_urls, referer, cookies=None, indices=None, allow_proxy_rescue=True):
    if not img_urls:
        return []
    if indices is None and (
        "hivetoon" in urlparse(referer).netloc.lower()
        or "hivetoon" in img_urls[0].lower()
    ):
        return download_hivetoon_images(img_urls, referer, cookies=cookies)

    page_indices = list(indices) if indices is not None else list(range(1, len(img_urls) + 1))
    session = creq.Session(impersonate="chrome124")
    if cookies:
        session.cookies.update(cookies)

    variants = _build_image_header_variants(referer)
    best_variant = 0
    is_naver = any(d in urlparse(referer or "").netloc.lower() for d in ("naver.com", "webtoons.com"))
    downloaded = []
    failed = []
    try:
        for pos, (page_idx, url) in enumerate(zip(page_indices, img_urls), start=1):
            content = None
            ext = ".jpg"
            last_status = None

            if pos == 1:
                probe_order = list(range(len(variants)))
            else:
                others = [i for i in range(len(variants)) if i != best_variant]
                probe_order = [best_variant] + others[:2]

            for attempt, vi in enumerate(probe_order):
                try:
                    r = session.get(url, headers=variants[vi], timeout=30)
                    last_status = r.status_code
                    if r.status_code == 200 and _is_valid_image_bytes(r.content):
                        ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                        content = r.content
                        ext = _detect_image_ext(content, ctype, url)
                        best_variant = vi
                        break
                    if r.status_code == 429:
                        time.sleep(_retry_after_delay(r, 1.5 * (attempt + 1)))
                        try:
                            r2 = session.get(url, headers=variants[vi], timeout=30)
                            last_status = r2.status_code
                            if r2.status_code == 200 and _is_valid_image_bytes(r2.content):
                                ctype = (r2.headers.get("content-type") or "").split(";")[0].strip().lower()
                                content = r2.content
                                ext = _detect_image_ext(content, ctype, url)
                                best_variant = vi
                                break
                        except Exception as e2:
                            last_status = str(e2)[:40]
                        continue
                except Exception as e:
                    last_status = str(e)[:40]
                if attempt + 1 < len(probe_order):
                    time.sleep(0.8 * (attempt + 1))

            if content:
                downloaded.append((f"{page_idx:03d}{ext}", content))
            else:
                failed.append((page_idx, url))
                if pos <= 3:
                    print(f"[dl] img {page_idx} failed (status={last_status}): {url[:90]}")
                if pos >= 3 and len(downloaded) == 0:
                    print("[dl] first 3 images failed; stopping fast download early.")
                    break

        if (
            allow_proxy_rescue
            and not is_naver
            and failed
            and (len(downloaded) > 0 or len(img_urls) <= 8)
            and len(failed) <= max(8, len(img_urls) // 3)
        ):
            rescued = 0
            for page_idx, url in failed:
                proxy_url = f"https://wsrv.nl/?url={quote(url, safe='')}&q=95"
                try:
                    r = session.get(
                        proxy_url,
                        headers={"Accept": "image/avif,image/webp,image/*,*/*;q=0.8"},
                        timeout=25,
                    )
                    if r.status_code == 200 and _is_valid_image_bytes(r.content):
                        ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                        ext = _detect_image_ext(r.content, ctype, url)
                        downloaded.append((f"{page_idx:03d}{ext}", r.content))
                        rescued += 1
                except Exception:
                    pass
            if rescued:
                print(f"[dl] rescued {rescued}/{len(failed)} stubborn image(s) via wsrv.nl.")
                downloaded = merge_indexed_images(downloaded)

        return downloaded
    finally:
        session.close()


def download_missing_images(img_urls, existing_images, referer, cookies=None):
    """Downloads only 1-based page indices missing from existing_images and returns a sorted merged list."""
    if not img_urls:
        return list(existing_images or [])
    base = merge_indexed_images(existing_images or [])
    have = {_page_index_from_name(fname, -1) for fname, _ in base}
    missing_urls = []
    missing_indices = []
    for idx, u in enumerate(img_urls, start=1):
        if idx not in have:
            missing_indices.append(idx)
            missing_urls.append(u)
    if not missing_urls:
        return base
    print(f"[dl] filling {len(missing_urls)} missing page(s) out of {len(img_urls)}...")
    extra = download_all_images(missing_urls, referer, cookies=cookies, indices=missing_indices)
    return merge_indexed_images(base, extra)


def fetch_raw_file_from_telegram(file_id):
    try:
        r = requests.get(f"{TG_BASE}/getFile", params={"file_id": file_id}, timeout=30)
        data = r.json()
        if not data.get("ok"):
            return None, "حجم بالای ۲۰ مگابایت یا خطای تلگرام"
        file_path = data["result"]["file_path"]
        dl = requests.get(f"{TG_FILE_BASE}/{file_path}", timeout=180)
        if dl.status_code != 200 or not dl.content:
            return None, f"خطا در دانلود (کد {dl.status_code})"
        return dl.content, None
    except Exception as e:
        return None, str(e)[:60]


def extract_pdf_images(raw_bytes):
    import fitz

    try:
        doc = fitz.open(stream=raw_bytes, filetype="pdf")
    except Exception:
        return [], "فایل PDF معتبر نیست یا خراب است"

    try:
        if doc.is_encrypted and not doc.authenticate(""):
            return [], "فایل PDF رمزدار است"

        images = []
        seen_xrefs = set()

        for page in doc:
            smasks = set()
            raw_imgs = page.get_images(full=True)
            for info in raw_imgs:
                if len(info) > 1 and info[1]:
                    smasks.add(info[1])

            ordered_xrefs = []
            try:
                img_infos = page.get_image_info(xrefs=True)
                img_infos.sort(key=lambda d: (round(d["bbox"][1], 1), round(d["bbox"][0], 1)))
                for d in img_infos:
                    xr = d.get("xref", 0)
                    if xr and xr not in ordered_xrefs:
                        ordered_xrefs.append(xr)
            except Exception:
                pass

            for info in raw_imgs:
                xr = info[0]
                if xr and xr not in ordered_xrefs:
                    ordered_xrefs.append(xr)

            for xref in ordered_xrefs:
                if xref in seen_xrefs or xref in smasks:
                    continue
                seen_xrefs.add(xref)
                try:
                    base = doc.extract_image(xref)
                except Exception:
                    continue
                if not base or not base.get("image"):
                    continue
                w = base.get("width", 0)
                h = base.get("height", 0)
                if w < 10 or h < 10:
                    continue

                img_bytes = base["image"]
                ext = (base.get("ext") or "jpg").lower()
                if ext == "jpeg":
                    ext = "jpg"

                if ext in ("jpg", "png", "webp"):
                    images.append((f"{len(images) + 1:03d}.{ext}", img_bytes))
                else:
                    try:
                        pix = fitz.Pixmap(doc, xref)
                        if pix.n - pix.alpha > 3:
                            pix = fitz.Pixmap(fitz.csRGB, pix)
                        images.append((f"{len(images) + 1:03d}.png", pix.tobytes("png")))
                        pix = None
                    except Exception:
                        continue

        return images, None
    finally:
        doc.close()


def extract_cbz_images(raw_bytes):
    images = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
            names = [
                n for n in zf.namelist()
                if not n.endswith("/")
                and not _is_zip_junk(n)
                and re.search(r"\.(?:jpe?g|jfif|png|webp|bmp|avif|gif)$", n, re.I)
            ]
            names.sort(key=natural_sort_key)
            for idx, name in enumerate(names, start=1):
                data = zf.read(name)
                if not data:
                    continue
                ext = Path(name).suffix.lower() or ".jpg"
                if ext == ".jpeg":
                    ext = ".jpg"
                images.append((f"{idx:03d}{ext}", data))
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error):
        return [], "فایل CBZ معتبر نیست، رمزگذاری شده یا خراب است"
    return images, None


def fetch_images_from_telegram(file_ids):
    images = []
    for fid in file_ids:
        try:
            r = requests.get(f"{TG_BASE}/getFile", params={"file_id": fid}, timeout=30)
            data = r.json()
            if not isinstance(data, dict) or not data.get("ok"):
                desc = data.get("description") if isinstance(data, dict) else r.text[:160]
                print(f"[tg-zip] getFile failed (probably >20MB): {desc}")
                return None
            file_path = (data.get("result") or {}).get("file_path")
            if not file_path:
                return None
            dl = requests.get(f"{TG_FILE_BASE}/{file_path}", timeout=120)
            if dl.status_code != 200:
                return None
            with zipfile.ZipFile(io.BytesIO(dl.content), "r") as zf:
                names = [
                    n for n in zf.namelist()
                    if not n.endswith("/")
                    and not _is_zip_junk(n)
                    and re.search(r"\.(?:jpe?g|jfif|png|webp|bmp|avif|gif)$", n, re.I)
                ]
                names.sort(key=natural_sort_key)
                if names:
                    print(f"[tg-zip] sorted {len(names)} images: {names[:5]} ... {names[-3:]}")
                for name in names:
                    images.append((name, zf.read(name)))
        except (requests.RequestException, ValueError, zipfile.BadZipFile, RuntimeError, EOFError, zlib.error, KeyError) as e:
            print(f"[tg-zip] error reading Telegram ZIP: {e}")
            return None
    return images if len(images) >= 2 else None


def fetch_single_images_from_telegram(file_ids):
    images = []
    for idx, fid in enumerate(file_ids, start=1):
        try:
            r = requests.get(f"{TG_BASE}/getFile", params={"file_id": fid}, timeout=30)
            data = r.json()
            if not data.get("ok"):
                print(f"[tg-img] getFile failed for #{idx}: {data.get('description')}")
                continue
            file_path = data["result"]["file_path"]
            dl = requests.get(f"{TG_FILE_BASE}/{file_path}", timeout=120)
            if dl.status_code == 200 and len(dl.content) > 0:
                images.append((f"{idx:03d}.img", dl.content))
        except Exception as e:
            print(f"[tg-img] download error for #{idx}: {e}")
    return images if len(images) >= 2 else None


def _open_rgb_pages(images):
    pil_pages = []
    for _, raw in images:
        try:
            im = Image.open(io.BytesIO(raw))
            if im.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", im.size, (255, 255, 255))
                if im.mode == "P":
                    im = im.convert("RGBA")
                bg.paste(im, mask=im.split()[-1] if im.mode in ("RGBA", "LA") else None)
                im = bg
            elif im.mode != "RGB":
                im = im.convert("RGB")
            pil_pages.append(im)
        except Exception as e:
            print(f"[stitch] skip invalid image: {e}")
    return pil_pages


def stitch_images_single_jpg(images):
    pil_pages = _open_rgb_pages(images)
    if len(pil_pages) < 1:
        raise RuntimeError("No valid images to stitch.")

    canvas = None
    try:
        if len(pil_pages) > MAX_JPEG_DIM:
            raise RuntimeError("Too many images for a single JPEG.")
        W = min(MAX_JPEG_DIM, max(p.width for p in pil_pages))
        scaled_heights = [max(1, round(W * p.height / p.width)) for p in pil_pages]
        total = sum(scaled_heights)

        if total > MAX_JPEG_DIM:
            scale = MAX_JPEG_DIM / total
            W = max(1, min(MAX_JPEG_DIM, int(W * scale)))
            scaled_heights = [max(1, int(W * p.height / p.width)) for p in pil_pages]
            total = sum(scaled_heights)
            while total > MAX_JPEG_DIM:
                excess = total - MAX_JPEG_DIM
                order = sorted(range(len(scaled_heights)), key=lambda i: scaled_heights[i], reverse=True)
                reduced = False
                for idx_h in order:
                    if excess <= 0:
                        break
                    if scaled_heights[idx_h] > 1:
                        scaled_heights[idx_h] -= 1
                        excess -= 1
                        reduced = True
                if not reduced:
                    break
                total = sum(scaled_heights)

        canvas = Image.new("RGB", (W, total), (255, 255, 255))
        y = 0
        for p, sh in zip(pil_pages, scaled_heights):
            if p.width != W or p.height != sh:
                resized = p.resize((W, sh), Image.Resampling.LANCZOS)
                try:
                    canvas.paste(resized, (0, y))
                finally:
                    resized.close()
            else:
                canvas.paste(p, (0, y))
            y += sh

        result_bytes = None
        for q, subsamp in ((98, 0), (95, 0), (92, 2), (88, 2), (82, 2), (75, 2)):
            buf = io.BytesIO()
            canvas.save(buf, format="JPEG", quality=q, subsampling=subsamp, optimize=True)
            data = buf.getvalue()
            result_bytes = data
            if len(data) <= MAX_SINGLE_JPG_BYTES:
                break

        return result_bytes, W, total
    finally:
        if canvas is not None:
            canvas.close()
        for p in pil_pages:
            p.close()


def stitch_images_balanced(images, target_width=0, target_height=STITCH_TARGET_HEIGHT):
    pil_pages = _open_rgb_pages(images)
    if len(pil_pages) < 1:
        raise RuntimeError("No valid images to stitch.")

    try:
        raw_w = target_width if target_width > 0 else max(p.width for p in pil_pages)
        W = max(1, min(MAX_JPEG_DIM, raw_w))
        y = 0.0
        items = []
        for p in pil_pages:
            sh = W * p.height / p.width
            items.append({"img": p, "s": y, "e": y + sh, "sh": sh, "oh": p.height, "ow": p.width})
            y += sh

        total = max(1, round(y))
        safe_h = max(1000, min(MAX_JPEG_DIM, int(target_height or STITCH_TARGET_HEIGHT)))
        N = max(1, round(total / safe_h), math.ceil(total / MAX_JPEG_DIM))
        H = math.ceil(total / N)

        pad = max(3, len(str(N)))
        stitched = []
        for k in range(N):
            a = k * H
            b = total if k == N - 1 else (k + 1) * H
            ch = max(1, min(MAX_JPEG_DIM, round(b - a)))
            canvas = Image.new("RGB", (W, ch), (255, 255, 255))
            try:
                for it in items:
                    os_y = max(it["s"], a)
                    oe_y = min(it["e"], b)
                    if os_y < oe_y:
                        sy = (os_y - it["s"]) / it["sh"] * it["oh"]
                        ey = (oe_y - it["s"]) / it["sh"] * it["oh"]
                        sy_i = max(0, int(math.floor(sy)))
                        ey_i = min(it["oh"], int(math.ceil(ey)))
                        if ey_i <= sy_i:
                            continue
                        crop = it["img"].crop((0, sy_i, it["ow"], ey_i))
                        try:
                            dest_h = max(1, round(oe_y - os_y))
                            if crop.width != W or crop.height != dest_h:
                                resized = crop.resize((W, dest_h), Image.Resampling.LANCZOS)
                                crop.close()
                                crop = resized
                            canvas.paste(crop, (0, round(os_y - a)))
                        finally:
                            crop.close()

                buf = io.BytesIO()
                canvas.save(buf, format="JPEG", quality=STITCH_JPEG_QUALITY, optimize=True)
                stitched.append((f"manhwa_page_{k + 1:0{pad}d}.jpg", buf.getvalue()))
            finally:
                canvas.close()

        return stitched, W, total
    finally:
        for p in pil_pages:
            p.close()


def build_zip_parts(images, base_name, tmp_dir):
    parts = []
    current = []
    current_size = 0

    for fname, data in images:
        if current and current_size + len(data) > MAX_ZIP_BYTES:
            parts.append(current)
            current = []
            current_size = 0
        current.append((fname, data))
        current_size += len(data)

    if current:
        parts.append(current)

    zip_paths = []
    total = len(parts)
    for idx, part_imgs in enumerate(parts, start=1):
        suffix = f"_part{idx}" if total > 1 else ""
        zpath = Path(tmp_dir) / f"{base_name}{suffix}.zip"
        with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_STORED) as zf:
            for fname, data in part_imgs:
                zf.writestr(fname, data)
        zip_paths.append(zpath)

    return zip_paths


def deliver_and_cache(
    downloads,
    ch_url,
    item_cache_key,
    title,
    chap,
    images,
    is_stitch,
    target_width,
    target_height=STITCH_TARGET_HEIGHT,
    expected_count=0,
):
    base_name = clean_filename(f"{title}_{chap}" if chap else title)
    explicit_nocache = (item_cache_key == "__nocache__")
    partial_missing = bool(expected_count and len(images) < expected_count)
    allow_cache = (not explicit_nocache) and should_cache_download(len(images), expected_count)
    skip_cache = not allow_cache
    partial_note = ""
    if partial_missing:
        if allow_cache:
            partial_note = f"\n⚠️ توجه: {len(images)} از {expected_count} صفحه دریافت شد."
        else:
            partial_note = f"\n⚠️ توجه: {len(images)} از {expected_count} صفحه دریافت شد (برای تلاش مجدد کامل، در کش ذخیره نشد)."

    if is_stitch:
        stitched_imgs, final_w, _ = stitch_images_balanced(
            images,
            target_width=target_width,
            target_height=target_height,
        )
        w_tag = f"{final_w}px" if target_width > 0 else "orig"
        out_base = f"{base_name}_stitched_{w_tag}"
        file_ids = []
        with tempfile.TemporaryDirectory() as tmp_dir:
            zip_paths = build_zip_parts(stitched_imgs, out_base, tmp_dir)
            total_parts = len(zip_paths)
            for i, zpath in enumerate(zip_paths, start=1):
                part_note = f" (پارت {i} از {total_parts})" if total_parts > 1 else ""
                chap_line = f"\n{chap}" if chap else ""
                h_note = f" • طول ~{target_height}px" if target_height != STITCH_TARGET_HEIGHT else ""
                caption = (
                    f"✂️ {title}{chap_line}{part_note}\n"
                    f"🖼 {len(stitched_imgs)} صفحه متوازن • عرض {final_w}px{h_note}{partial_note}"
                )
                fid = send_document(CHAT_ID, zpath, caption)
                file_ids.append(fid)

        if not skip_cache:
            entry = {
                "status": "done",
                "file_ids": file_ids,
                "pages": len(stitched_imgs),
                "title": f"{title} - {chap} (چسبیده {final_w}px)",
                "updated_at": int(time.time()),
            }
            downloads[item_cache_key] = entry
            merge_save_download_entry(item_cache_key, entry)
        elif not explicit_nocache:
            merge_delete_download_key(item_cache_key, only_if_pending=True)
        return

    file_ids = []
    with tempfile.TemporaryDirectory() as tmp_dir:
        zip_paths = build_zip_parts(images, base_name, tmp_dir)
        total_parts = len(zip_paths)
        for i, zpath in enumerate(zip_paths, start=1):
            part_note = f" (پارت {i} از {total_parts})" if total_parts > 1 else ""
            caption = f"📥 {title}\n{chap}{part_note}\n🖼 {len(images)} صفحه{partial_note}"
            fid = send_document(CHAT_ID, zpath, caption, reply_markup=STITCH_MARKUP)
            file_ids.append(fid)

    if not skip_cache:
        entry = {
            "status": "done",
            "url": ch_url,
            "file_ids": file_ids,
            "pages": len(images),
            "title": f"{title} - {chap}",
            "updated_at": int(time.time()),
        }
        downloads[item_cache_key] = entry
        merge_save_download_entry(item_cache_key, entry)
    elif not explicit_nocache:
        merge_delete_download_key(item_cache_key, only_if_pending=True)


def send_cached_entry(entry, is_stitch):
    fids = entry.get("file_ids") or []
    total = len(fids)
    if total == 0:
        return False
    all_ok = True
    for i, fid in enumerate(fids):
        part_note = f" (پارت {i + 1} از {total})" if total > 1 else ""
        if is_stitch:
            cap = f"✂️ {entry.get('title', '')}{part_note}"
            if entry.get("pages"):
                cap += f"\n🖼 {entry['pages']} صفحه متوازن"
            ok = send_document_by_id(CHAT_ID, fid, cap)
        else:
            cap = f"📥 {entry.get('title', '')}{part_note}"
            if entry.get("pages"):
                cap += f"\n🖼 {entry['pages']} صفحه"
            ok = send_document_by_id(CHAT_ID, fid, cap, reply_markup=STITCH_MARKUP)
        if not ok:
            all_ok = False
    return all_ok


def run_batch(use_browser, is_stitch, target_width, target_height):
    m = re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", CHAPTER_RANGE)
    if not m:
        merge_delete_download_key(CACHE_KEY, only_if_pending=True)
        delete_status_messages_on_error(CHAT_ID, CLEANUP_MSG_IDS, is_stitch=False)
        send_message(CHAT_ID, "❌ فرمت بازه چپترها نامعتبر است.")
        sys.exit(1)

    start_ch, end_ch = int(m.group(1)), int(m.group(2))
    if start_ch > end_ch:
        start_ch, end_ch = end_ch, start_ch
    ch_list = list(range(start_ch, end_ch + 1))[:15]

    downloads = load_downloads()
    guessed_series, _ = guess_title_from_url(CHAPTER_URL) if CHAPTER_URL.startswith("http") else ("Manga", "Chapter")
    title = SERIES_TITLE or guessed_series

    if not use_browser:
        need_browser_chs = []
        for ch_num in ch_list:
            ch_url = build_chapter_url(CHAPTER_URL, str(ch_num))
            if not ch_url:
                continue
            raw_key = normalize_cache_key(ch_url)
            item_key = f"{raw_key}::stitch:{target_width}" if is_stitch else raw_key

            cached = downloads.get(item_key)
            if isinstance(cached, dict) and cached.get("status") == "done" and cached.get("file_ids"):
                print(f"[batch] ch {ch_num} served from cache.")
                send_cached_entry(cached, is_stitch)
                time.sleep(0.4)
                continue

            images = None
            expected_count = 0
            if is_stitch:
                raw_cached = downloads.get(raw_key)
                if isinstance(raw_cached, dict) and raw_cached.get("status") == "done" and raw_cached.get("file_ids"):
                    images = fetch_images_from_telegram(raw_cached["file_ids"])

            if not images and not is_browser_required_url(ch_url):
                api_urls, api_locked = fetch_api_images(ch_url)
                if api_locked:
                    print(f"[batch] ch {ch_num} detected as locked/paid via API.")
                    continue
                if len(api_urls) >= 2:
                    expected_count = len(api_urls)
                    images = download_all_images(api_urls, ch_url)
                if not images:
                    html = fetch_html_fast(ch_url)
                    if html:
                        img_urls = extract_best_fast_images(html, ch_url)
                        expected_count = len(img_urls)
                        if expected_count >= 2:
                            images = download_all_images(img_urls, ch_url)

            if not images or not is_download_complete(len(images), expected_count):
                if images and expected_count:
                    print(f"[batch] ch {ch_num} incomplete ({len(images)}/{expected_count}); escalating to browser.")
                need_browser_chs.append(ch_num)
                continue

            deliver_and_cache(
                downloads, ch_url, item_key, title, f"Chapter {ch_num}", images, is_stitch, target_width, target_height,
                expected_count=expected_count,
            )
            time.sleep(0.5)

        if need_browser_chs:
            print(f"[batch] triggering browser fallback for chapters: {need_browser_chs}")
            set_github_output("need_browser", "true")
            return

        merge_delete_download_key(CACHE_KEY, only_if_pending=True)
        delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
        return

    todo = []
    for ch_num in ch_list:
        ch_url = build_chapter_url(CHAPTER_URL, str(ch_num))
        if not ch_url:
            continue
        raw_key = normalize_cache_key(ch_url)
        item_key = f"{raw_key}::stitch:{target_width}" if is_stitch else raw_key
        cached = downloads.get(item_key)
        if not (isinstance(cached, dict) and cached.get("status") == "done" and cached.get("file_ids")):
            todo.append((ch_num, ch_url, item_key))

    failed_chs = []
    locked_chs = []
    if todo:
        with _create_camoufox_context() as browser:
            page = browser.new_page()
            try:
                for ch_num, ch_url, item_key in todo:
                    try:
                        html, img_urls, cookies, browser_images = fetch_browser_on_page(page, ch_url)
                        if len(img_urls) < 2 and len(browser_images) < 2 and is_paywall_page(html, ch_url, 0):
                            print(f"[batch-browser] ch {ch_num} detected as locked/paid.")
                            locked_chs.append(ch_num)
                            continue
                        expected_count = len(img_urls) if len(img_urls) >= 2 else len(browser_images)
                        if len(img_urls) >= 2 and len(browser_images) < len(img_urls):
                            images = download_missing_images(img_urls, browser_images, ch_url, cookies=cookies)
                        else:
                            images = merge_indexed_images(browser_images)
                        if not is_download_complete(len(images), expected_count):
                            print(f"[batch-browser] ch {ch_num} incomplete ({len(images)}/{expected_count}); marking failed.")
                            failed_chs.append(ch_num)
                            continue
                        deliver_and_cache(
                            downloads, ch_url, item_key, title, f"Chapter {ch_num}", images, is_stitch, target_width, target_height,
                            expected_count=expected_count,
                        )
                        time.sleep(0.5)
                    except Exception as e:
                        print(f"[batch-browser] ch {ch_num} failed: {e}")
                        failed_chs.append(ch_num)
            finally:
                try:
                    page.close()
                except Exception:
                    pass

    merge_delete_download_key(CACHE_KEY, only_if_pending=True)
    delete_messages(CHAT_ID, CLEANUP_MSG_IDS)

    notes = []
    if locked_chs:
        notes.append("🔒 این چپترها قفل یا پولی هستند: " + ", ".join(str(x) for x in locked_chs))
    if failed_chs:
        notes.append("⚠️ این چپترها پیدا یا دانلود نشدند: " + ", ".join(str(x) for x in failed_chs))
    if notes:
        send_message(CHAT_ID, "\n".join(notes))



# ============================================================================
# SMART DOWNLOADER ENGINE (AI + Universal Cloudflare + Network Sniffer)
# Activated ONLY when SMART_MODE=true (currently isolated to /testdl tests)
# ============================================================================

PREFERRED_GEMINI_MODELS = (
    "gemini-3-flash-preview",
    "gemini-flash-latest",
    "gemini-2.5-flash-lite",
    "gemini-flash-lite-latest",
)
_SMART_GEMINI_MODELS_CACHE = None

CF_CHALLENGE_TITLE_RE = re.compile(
    r"(?:just a moment|attention required|checking your browser|security check|"
    r"one more step|verify you are human|ddos-guard|access denied|please wait|"
    r"are you a robot|human verification|blocked)",
    re.I,
)

CF_CHALLENGE_HTML_RE = re.compile(
    r"(?:challenges\.cloudflare\.com|cf-turnstile|__cf_chl_|cf-browser-verification|"
    r"challenge-platform|turnstile/v0/api\.js|ddos-guard\.net)",
    re.I,
)


def _smart_escape_html(s):
    return (
        str(s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _is_valid_image_bytes(data):
    if not data or len(data) < 3000:
        return False
    head = data[:32]
    low_head = head.lstrip().lower()
    if low_head.startswith((b"<!doctype", b"<html", b"<svg", b"<?xml", b"{", b"[")):
        return False
    if head.startswith(b"\xff\xd8\xff"):
        return True
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return True
    if len(head) >= 12 and head[4:8] == b"ftyp" and any(x in head[8:16] for x in (b"avif", b"avis", b"mif1", b"heic")):
        return True
    if head.startswith((b"BM", b"GIF87a", b"GIF89a")):
        return True
    return False


def _detect_image_ext(data, ctype="", url=""):
    if data:
        if data.startswith(b"\xff\xd8\xff"):
            return ".jpg"
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            return ".png"
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return ".webp"
        if len(data) >= 12 and data[4:8] == b"ftyp":
            return ".avif"
    ext = MIME_EXT.get((ctype or "").split(";")[0].strip().lower())
    if ext:
        return ext
    p_ext = Path(urlparse(url or "").path).suffix.lower()
    if p_ext in (".jpg", ".jpeg", ".png", ".webp", ".avif"):
        return ".jpg" if p_ext == ".jpeg" else p_ext
    return ".jpg"


def _strip_json_fences(raw_text):
    s = str(raw_text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


def _parse_gemini_error(resp):
    try:
        err = resp.json().get("error") or {}
        msg = str(err.get("message") or "").strip()
        if msg:
            return f"HTTP {resp.status_code} ({msg[:70]})"
    except Exception:
        pass
    return f"HTTP {resp.status_code}"


def _discover_gemini_models():
    global _SMART_GEMINI_MODELS_CACHE
    if _SMART_GEMINI_MODELS_CACHE is not None:
        return _SMART_GEMINI_MODELS_CACHE

    if not GEMINI_API_KEY:
        _SMART_GEMINI_MODELS_CACHE = ([], "کلید GEMINI_API_KEY تنظیم نشده")
        return _SMART_GEMINI_MODELS_CACHE

    discovered = []
    api_err = ""
    auth_failed = False
    try:
        r = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": GEMINI_API_KEY},
            params={"pageSize": 100},
            timeout=20,
        )
        if r.status_code == 200:
            models = r.json().get("models") or []
            skip_tokens = ("embedding", "imagen", "veo", "tts", "audio", "image", "robotics", "computer-use", "live", "gemma")
            available = []
            for m in models:
                if not isinstance(m, dict):
                    continue
                if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                    continue
                name = str(m.get("name") or "").replace("models/", "").strip()
                low = name.lower()
                if not name or not low.startswith("gemini"):
                    continue
                if any(tok in low for tok in skip_tokens):
                    continue
                available.append(name)

            for pref in PREFERRED_GEMINI_MODELS:
                if pref in available and pref not in discovered:
                    discovered.append(pref)

            def _rank(name):
                low = name.lower()
                mv = re.search(r"gemini-(\d+(?:\.\d+)?)", low)
                ver = float(mv.group(1)) if mv else 0.0
                is_flash = 1 if "flash" in low else 0
                is_stable = 0 if any(x in low for x in ("exp", "preview", "thinking")) else 1
                is_lite = 0 if "lite" in low else 1
                return (is_flash, ver, is_stable, is_lite, name)

            extras = [n for n in available if n not in discovered and "flash" in n.lower()]
            extras.sort(key=_rank, reverse=True)
            discovered.extend(extras[:4])
            if not discovered and available:
                available.sort(key=_rank, reverse=True)
                discovered.extend(available[:3])
        else:
            api_err = _parse_gemini_error(r)
            if r.status_code in (401, 403) or (r.status_code == 400 and "api key" in r.text.lower()):
                auth_failed = True
    except Exception as e:
        api_err = str(e)[:70]

    if not discovered and not auth_failed:
        fallback = list(PREFERRED_GEMINI_MODELS)
        if not api_err:
            _SMART_GEMINI_MODELS_CACHE = (fallback, "")
        return fallback, api_err

    _SMART_GEMINI_MODELS_CACHE = (discovered, api_err)
    return _SMART_GEMINI_MODELS_CACHE


def _extract_gemini_text(data):
    cands = data.get("candidates") or []
    if not cands:
        return ""
    parts = (cands[0].get("content") or {}).get("parts") or []
    texts = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text") and not p.get("thought")]
    if texts:
        return "".join(texts).strip()
    fallback = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
    return "".join(fallback).strip()


def _call_gemini_json(prompt_text, image_jpeg_bytes=None):
    """Calls Gemini Flash (text or multimodal with 1+ JPEG images) and returns (parsed_json, model, err)."""
    models, list_err = _discover_gemini_models()
    if not models:
        return None, "", list_err or "مدل فعالی پیدا نشد"

    parts = [{"text": prompt_text}]
    img_list = []
    if isinstance(image_jpeg_bytes, (bytes, bytearray)):
        img_list = [bytes(image_jpeg_bytes)]
    elif isinstance(image_jpeg_bytes, (list, tuple)):
        img_list = [bytes(b) for b in image_jpeg_bytes if isinstance(b, (bytes, bytearray)) and b]

    for img_b in img_list:
        parts.append({
            "inline_data": {
                "mime_type": "image/jpeg",
                "data": base64.b64encode(img_b).decode("ascii"),
            }
        })

    body = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    req_timeout = 65 if img_list else 45
    errors = []
    for model in models[:4]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            r = requests.post(url, headers={"x-goog-api-key": GEMINI_API_KEY}, json=body, timeout=req_timeout)
            if r.status_code == 200:
                txt = _extract_gemini_text(r.json())
                if txt:
                    try:
                        parsed = json.loads(_strip_json_fences(txt))
                        return parsed, model, ""
                    except Exception as je:
                        errors.append(f"{model}: JSON err ({str(je)[:30]})")
                        continue
                errors.append(f"{model}: empty")
            else:
                err_s = _parse_gemini_error(r)
                errors.append(f"{model} {err_s}")
                print(f"[smart-ai] {model} {err_s}")
                if r.status_code in (400, 401, 403) and "api key" in r.text.lower():
                    break
        except Exception as e:
            errors.append(f"{model}: {str(e)[:45]}")
            print(f"[smart-ai] {model} error: {e}")

    return None, "", " | ".join(errors[:2]) or "پاسخی از Gemini دریافت نشد"


def _deep_unescape(text):
    """Unescapes single- and double-escaped JSON/Next.js RSC script strings."""
    s = str(text or "")
    s = s.replace("\\u002F", "/").replace("\\u002f", "/").replace("\\u0026", "&").replace("\\u003d", "=").replace("\\u003D", "=")
    for _ in range(3):
        prev = s
        s = s.replace('\\\\"', '"').replace('\\"', '"').replace("\\/", "/")
        if s == prev:
            break
    return s


def _mine_script_image_clusters(raw_text, base_url):
    """Finds clean clusters of >= 2 chapter image URLs embedded in scripts/Next.js RSC payloads."""
    unesc = _deep_unescape(raw_text)
    found = []
    seen = set()
    for m in re.finditer(
        r"https?://[^\s\"'<>\\`(){}\[\]]+\.(?:webp|jpe?g|png|avif)(?:\?[^\s\"'<>\\`(){}\[\]]*)?",
        unesc,
        re.I,
    ):
        u = m.group(0).rstrip(".,;:")
        if u in seen or is_bad_image_url(u):
            continue
        seen.add(u)
        found.append(u)
    if len(found) < 2:
        return []
    clusters = {}
    for u in found:
        pk = url_pattern_key(u)
        clusters.setdefault(pk, []).append(u)
    # Return all clusters with >= 2 images (largest first)
    good = [urls for urls in clusters.values() if len(urls) >= 2]
    good.sort(key=len, reverse=True)
    out = []
    for grp in good[:3]:
        out.extend(dedupe_keep_order(grp))
    return dedupe_keep_order(out)


def smart_extract_candidates_from_html(html_text, base_url):
    """Broadly extracts candidate chapter images from scripts, Next.js RSC/JSON payloads, and DOM."""
    candidates = []
    seen = set()

    def add_cand(raw_url, source_tag, container="", alt="", in_link=False):
        u = (raw_url or "").strip()
        if not u or u.startswith(("data:", "javascript:", "#")):
            return
        if u.startswith("//"):
            u = "https:" + u
        full = urljoin(base_url, u)
        if not full.startswith("http"):
            return
        if full in seen:
            return
        seen.add(full)
        candidates.append({
            "url": full,
            "kind": "img",
            "source": source_tag,
            "container": container[:80],
            "alt": (alt or "")[:80],
            "in_link": bool(in_link),
            "w": 0,
            "h": 0,
            "y": 0,
        })

    unescaped = _deep_unescape(html_text)

    # 1. MangaStream / Themesia ts_reader.run({... "images":[...] ...})
    for m in re.finditer(r"ts_reader\.run\s*\(\s*(\{.*?\})\s*\)", unescaped, re.S):
        try:
            obj = json.loads(m.group(1))
            for src_item in (obj.get("sources") or []):
                for u in (src_item.get("images") or []):
                    if isinstance(u, str):
                        add_cand(u, "ts_reader", "ts_reader")
        except Exception:
            pass

    # 2. chapter_preloaded_images / images / pages string arrays in scripts
    for m in re.finditer(
        r"(?:chapter_preloaded_images|chapter_images|pages|images|scans)\s*[:=]\s*(\[\s*\"https?://[^\]]+\])",
        unescaped,
        re.S | re.I,
    ):
        try:
            arr = json.loads(m.group(1))
            if isinstance(arr, list) and len(arr) >= 2:
                for u in arr:
                    if isinstance(u, str):
                        add_cand(u, "script_array", "script_array")
        except Exception:
            pass

    # 2b. Object arrays under images/pages/scans/files (e.g. Next.js RSC / SPA JSON)
    for m in re.finditer(
        r'"(?:images|pages|scans|files|chapter_images)"\s*:\s*(\[\s*\{.*?\}\s*\])',
        unescaped,
        re.S | re.I,
    ):
        try:
            arr = json.loads(m.group(1))
            if isinstance(arr, list) and len(arr) >= 2:
                for item in arr:
                    if not isinstance(item, dict):
                        continue
                    for k in ("url", "src", "image", "img", "original", "file", "link"):
                        val = item.get(k)
                        if isinstance(val, str) and val.startswith("http"):
                            add_cand(val, "script_json", "script_json")
                            break
        except Exception:
            pass

    # 3. Standard JSON pages extractor
    for u in extract_json_pages(unescaped):
        add_cand(u, "json_pages", "json_pages")

    # 4. DOM images (including noscript & extended lazy attributes)
    soup = BeautifulSoup(html_text, "html.parser")
    page_title = soup.title.get_text(" ", strip=True) if soup.title else ""

    for noscript in soup.find_all("noscript"):
        try:
            ns_soup = BeautifulSoup(noscript.decode_contents(), "html.parser")
            for img in ns_soup.find_all("img"):
                for attr in ("data-src", "data-lazy-src", "data-original", "src"):
                    val = (img.get(attr) or "").strip()
                    if val and not val.startswith("data:"):
                        add_cand(val, "noscript", "noscript", img.get("alt") or "", False)
                        break
        except Exception:
            pass

    lazy_attrs = (
        "data-src", "data-lazy-src", "data-original", "data-src-url",
        "data-url", "data-image", "data-full-url", "data-echo",
        "data-cfsrc", "src",
    )

    for img in soup.find_all("img"):
        picked = ""
        for attr in lazy_attrs:
            val = (img.get(attr) or "").strip()
            if val and not val.startswith("data:"):
                picked = val
                break
        if not picked:
            srcset = (img.get("srcset") or img.get("data-srcset") or "").strip()
            if srcset:
                first_part = srcset.split(",")[-1].strip().split()[0]
                if first_part and not first_part.startswith("data:"):
                    picked = first_part
        if not picked:
            continue

        hints = []
        p = img.parent
        for _ in range(4):
            if not p or not getattr(p, "name", None):
                break
            tag_h = p.name
            if p.get("id"):
                tag_h += "#" + str(p.get("id"))[:25]
            cls = p.get("class")
            if isinstance(cls, list) and cls:
                tag_h += "." + ".".join(str(c)[:18] for c in cls[:2])
            if "#" in tag_h or "." in tag_h or tag_h in ("main", "article", "header", "footer", "nav", "aside"):
                hints.append(tag_h)
            if len(hints) >= 2:
                break
            p = p.parent

        in_link = bool(img.find_parent("a"))
        add_cand(picked, "dom", " < ".join(hints), img.get("alt") or "", in_link)

    # 5. Always mine <script> tags for clustered image URLs (Next.js __next_f / SPA hydration!)
    script_texts = []
    for sc in soup.find_all("script"):
        stxt = sc.string or sc.get_text() or ""
        if len(stxt) >= 40 and ("http" in stxt or ".webp" in stxt or ".jpg" in stxt or ".png" in stxt):
            script_texts.append(stxt)
    if script_texts:
        clustered_urls = _mine_script_image_clusters("\n".join(script_texts), base_url)
        for u in clustered_urls:
            add_cand(u, "script_cluster", "script_cluster")

    return page_title, candidates


def ai_select_chapter_images(page_url, page_title, candidates):
    """
    Uses Gemini to identify the real manga/manhwa chapter pages in reading order,
    filtering out ads, banners, logos, related covers, avatars, and credit promos.
    Returns (selected_candidates, meta_dict, ai_status_str).
    """
    if not candidates:
        return [], {}, "کاندیدی برای بررسی نبود"
    if not GEMINI_API_KEY:
        return [], {}, "کلید Gemini تنظیم نشده"

    # Cap payload at 350 items to support long webtoons (188+ pages)
    capped = candidates[:350]
    compact = []
    for idx, c in enumerate(capped):
        item = {
            "i": idx,
            "k": c.get("kind", "img"),
            "u": (c.get("url") or "")[:220],
            "src": c.get("source", ""),
        }
        if c.get("w") or c.get("h"):
            item["wh"] = f"{c.get('w', 0)}x{c.get('h', 0)}"
        if c.get("y"):
            item["y"] = int(c["y"])
        if c.get("container"):
            item["ctx"] = c["container"][:65]
        if c.get("alt"):
            item["alt"] = c["alt"][:50]
        if c.get("in_link"):
            item["link"] = True
        if c.get("captured"):
            item["net"] = True
        compact.append(item)

    prompt = (
        "You are an expert manga/manhwa chapter image extractor.\n"
        "Given a webpage URL, page title, and a list of candidate images/canvases found on the page, "
        "select ALL actual sequential chapter pages in reading order.\n\n"
        "STRICT RULES:\n"
        "1. EXCLUDE only clear non-chapter noise: site logos, navigation icons, comment avatars, "
        "external ad banners (link=true), related/recommended manga cover thumbnails, footer graphics, "
        "and images whose URL/alt explicitly indicates logo/discord/patreon/banner/ad/avatar.\n"
        "2. NEVER drop the first page, last page, cover page, double-page spread, or shorter/wider panels "
        "if they share the same CDN/chapter URL folder and reader container (ctx) as the other chapter pages! "
        "Do NOT guess that a numbered chapter page is a promo banner just because its height/width differs or it is first/last.\n"
        "3. When in doubt about an image inside the main reader container with the same chapter URL pattern, INCLUDE it.\n"
        "4. Preserve exact reading order (top-to-bottom / page 1 to N).\n"
        "5. If this page clearly contains NO chapter pages (e.g. Cloudflare challenge, 404, login/paywall, series index), "
        "return an empty 'indices' array and explain why in 'note_fa' (short Persian).\n"
        "6. Also extract clean 'series_title' and 'chapter_label' (e.g. 'Chapter 45') from the page title/URL if identifiable.\n\n"
        "Return ONLY JSON:\n"
        '{"indices": [0, 1, 2], "series_title": "...", "chapter_label": "...", "removed_noise": 5, "note_fa": "..."}\n\n'
        f"Page URL: {page_url}\n"
        f"Page Title: {page_title[:160]}\n"
        f"Candidates ({len(compact)}):\n"
        + json.dumps(compact, ensure_ascii=False)
    )

    parsed, model, err = _call_gemini_json(prompt)
    if not isinstance(parsed, dict):
        return [], {}, f"خطا ({err})"

    raw_indices = parsed.get("indices")
    if not isinstance(raw_indices, list):
        return [], {}, f"خروجی نامعتبر ({model})"

    selected = []
    used = set()
    for idx in raw_indices:
        if isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < len(capped) and idx not in used:
            used.add(idx)
            selected.append(capped[idx])

    selected, restored = _restore_same_cluster_siblings(capped, selected)
    note_fa = str(parsed.get("note_fa") or "").strip()
    if restored > 0:
        print(f"[smart-ai] cluster-guard restored {restored} sibling chapter page(s).")
        guard_note = f"محافظ هم‌کلاستر {restored} صفحه جاافتاده از همین چپتر را بازیابی کرد."
        note_fa = f"{note_fa} ({guard_note})" if note_fa else guard_note

    meta = {
        "series_title": str(parsed.get("series_title") or "").strip(),
        "chapter_label": str(parsed.get("chapter_label") or "").strip(),
        "note_fa": note_fa,
        "model": model,
        "restored": restored,
    }
    return selected, meta, f"متصل ✅ ({model})"


def _restore_same_cluster_siblings(all_candidates, selected):
    """
    Post-AI safety guard: prevents AI from accidentally dropping valid first/last/spread
    chapter pages that share the EXACT same CDN chapter folder & reader container as selected pages.
    """
    if len(selected) < 2 or len(all_candidates) <= len(selected):
        return selected, 0

    selected_urls = {c.get("url") for c in selected if c.get("url")}

    # Count CDN folder patterns among AI-selected img candidates
    pattern_counts = {}
    pattern_containers = {}
    pattern_has_links = {}

    for c in selected:
        if c.get("kind", "img") != "img":
            continue
        u = c.get("url") or ""
        if not u.startswith("http"):
            continue
        pkey = url_pattern_key(u)
        pattern_counts[pkey] = pattern_counts.get(pkey, 0) + 1
        ctx = (c.get("container") or "").strip()
        pattern_containers.setdefault(pkey, set()).add(ctx)
        if c.get("in_link"):
            pattern_has_links[pkey] = True

    if not pattern_counts:
        return selected, 0

    # Keep patterns backed by >= 2 selected pages
    strong_patterns = {pk for pk, cnt in pattern_counts.items() if cnt >= 2}
    if not strong_patterns:
        return selected, 0

    restored_urls = set()
    for c in all_candidates:
        if c.get("kind", "img") != "img":
            continue
        u = c.get("url") or ""
        if not u.startswith("http") or u in selected_urls:
            continue
        if is_bad_image_url(u):
            continue
        alt_low = (c.get("alt") or "").lower()
        if alt_low and BAD_URL_RE.search(alt_low):
            continue

        pkey = url_pattern_key(u)
        if pkey not in strong_patterns:
            continue

        # Must respect link wrapping: if chapter pages are not wrapped in <a>, skip linked ads/covers
        if c.get("in_link") and not pattern_has_links.get(pkey):
            continue

        # Must share container context (ignore synthetic script/api/network sources which have no DOM parent)
        synthetic_ctxs = {"network_sniffer", "api_json", "script_cluster", "script_sibling", "script_json", "script_array", "ts_reader"}
        valid_ctxs = {x for x in pattern_containers.get(pkey, set()) if x and x not in synthetic_ctxs}
        c_ctx = (c.get("container") or "").strip()
        if valid_ctxs and c_ctx and c_ctx not in synthetic_ctxs and c_ctx not in valid_ctxs:
            continue

        # Reject tiny UI icons if dimensions are known
        w = int(c.get("w") or 0)
        h = int(c.get("h") or 0)
        if w > 0 and h > 0 and (w < 250 or h < 120):
            continue

        restored_urls.add(u)

    if not restored_urls:
        return selected, 0

    keep_urls = selected_urls | restored_urls
    # Rebuild in original document/reading order while preserving any non-img (canvas) items
    selected_ids = {id(c) for c in selected}
    merged = [
        c for c in all_candidates
        if id(c) in selected_ids or (c.get("url") in keep_urls)
    ]
    return merged, len(restored_urls)


def ai_find_action_to_unblock(page_url, page_title, text_snippet, clickables):
    """Asks Gemini if clicking a visible button/link (age gate, 'Read', 'Long Strip', etc.) will reveal the chapter."""
    if not GEMINI_API_KEY or not clickables:
        return None, ""
    prompt = (
        "A manga/manhwa chapter page currently shows almost no chapter images.\n"
        "Review the page title, visible text snippet, and clickable elements below.\n"
        "If clicking ONE button/link (such as Age Verification 'I am 18+'/'Confirm', "
        "Cookie Accept blocking overlay, 'Continue to Chapter', 'Load All Pages', or 'Long Strip' mode) "
        "would reveal the chapter pages, return its 'id'.\n"
        "Do NOT click login/signup/paywall/external ad links.\n"
        'Return ONLY JSON: {"click_id": 3, "reason": "..."} or {"click_id": null, "reason": "..."}.\n\n'
        f"URL: {page_url}\n"
        f"Title: {page_title[:140]}\n"
        f"Visible text: {text_snippet[:500]}\n"
        f"Clickables: {json.dumps(clickables[:40], ensure_ascii=False)}"
    )
    parsed, model, _ = _call_gemini_json(prompt)
    if isinstance(parsed, dict) and isinstance(parsed.get("click_id"), int) and not isinstance(parsed.get("click_id"), bool) and parsed["click_id"] >= 0:
        return parsed["click_id"], str(parsed.get("reason") or "")
    return None, ""


def ai_diagnose_failure(page_url, page_title, visible_text, screenshot_bytes=None):
    """Uses Gemini (multimodal if screenshot is available) to give a clear Persian explanation of why download failed."""
    if not GEMINI_API_KEY:
        return ""
    prompt = (
        "This manga/manhwa chapter download failed to extract chapter images.\n"
        "Look at the page title, visible text, and attached screenshot (if any) and diagnose the EXACT reason "
        "in 1 short, clear Persian sentence (max 140 chars). Examples:\n"
        "- صفحه پشت کلودفلر (Turnstile) قفل ماند و روی آی‌پی سرور باز نشد.\n"
        "- این چپتر پولی است یا برای مشاهده نیاز به ورود به حساب کاربری دارد.\n"
        "- صفحه خطای ۴۰۴ دارد یا این چپتر حذف شده است.\n"
        "- سایت از نمایشگر رمزنگاری‌شده یا دسترسی محدود منطقه‌ای استفاده می‌کند.\n\n"
        'Return ONLY JSON: {"diagnosis_fa": "..."}\n\n'
        f"URL: {page_url}\n"
        f"Title: {page_title[:140]}\n"
        f"Text: {visible_text[:600]}"
    )
    parsed, _, _ = _call_gemini_json(prompt, image_jpeg_bytes=screenshot_bytes)
    if isinstance(parsed, dict) and parsed.get("diagnosis_fa"):
        return str(parsed["diagnosis_fa"]).strip()[:220]
    return ""


def _is_cf_or_blocked_page(title, html_text, status_code=200):
    if status_code in (403, 429, 503):
        return True
    if CF_CHALLENGE_TITLE_RE.search(title or ""):
        return True
    if html_text and len(html_text) < 45000 and CF_CHALLENGE_HTML_RE.search(html_text):
        return True
    return False


def smart_clear_cloudflare(page, label="page", max_attempts=8):
    """Universal Cloudflare / Turnstile / DDoS-Guard clearance handler for ANY site."""
    cf_seen = False
    for attempt in range(1, max_attempts + 1):
        try:
            state = page.evaluate(
                """() => {
                    const title = document.title || '';
                    const ctype = document.contentType || '';
                    const bodyText = (document.body && document.body.innerText || '').slice(0, 1200);
                    const hasTurnstile = !!document.querySelector(
                        'iframe[src*="challenges.cloudflare.com"], iframe[src*="turnstile"], .cf-turnstile, #challenge-running, #challenge-stage'
                    );
                    const img = document.querySelector('img');
                    const directImgLoaded = ctype.startsWith('image/') || !!(
                        document.querySelectorAll('img').length === 1 && img && img.complete && img.naturalWidth >= 250
                    );
                    return { title, ctype, bodyText, hasTurnstile, directImgLoaded };
                }"""
            )
        except Exception:
            state = {"title": "", "ctype": "", "bodyText": "", "hasTurnstile": False, "directImgLoaded": False}

        title = state.get("title") or ""
        body_low = (state.get("bodyText") or "").lower()
        has_turnstile = bool(state.get("hasTurnstile"))
        is_challenge = (
            has_turnstile
            or bool(CF_CHALLENGE_TITLE_RE.search(title))
            or "checking your browser" in body_low
            or "verify you are human" in body_low
            or "enable javascript and cookies" in body_low
        )

        if state.get("directImgLoaded") or not is_challenge:
            return cf_seen, True

        cf_seen = True
        has_cf_cookie = _has_host_cf_clearance(page)
        print(
            f"[smart-cf][{label}] attempt {attempt}/{max_attempts}: "
            f"title={title[:45]} turnstile={has_turnstile} cf_clearance={has_cf_cookie}"
        )

        # Wait a bit for auto-JS challenge on attempt 1 before trying clicks
        page.wait_for_timeout(3500 if attempt == 1 else 4500)
        _click_turnstile_widget(page, attempt=attempt, label=f"smart-cf][{label}")

    # Final check after loop
    try:
        final_state = page.evaluate(
            """() => {
                const title = document.title || '';
                const ctype = document.contentType || '';
                const bodyText = (document.body && document.body.innerText || '').slice(0, 1200);
                const hasTurnstile = !!document.querySelector(
                    'iframe[src*="challenges.cloudflare.com"], iframe[src*="turnstile"], .cf-turnstile, #challenge-running, #challenge-stage'
                );
                const img = document.querySelector('img');
                const directImgLoaded = ctype.startsWith('image/') || !!(
                    document.querySelectorAll('img').length === 1 && img && img.complete && img.naturalWidth >= 250
                );
                return { title, bodyText, hasTurnstile, directImgLoaded };
            }"""
        )
        if final_state.get("directImgLoaded"):
            still_cf = False
        else:
            f_title = final_state.get("title") or ""
            f_body = (final_state.get("bodyText") or "").lower()
            still_cf = (
                bool(final_state.get("hasTurnstile"))
                or bool(CF_CHALLENGE_TITLE_RE.search(f_title))
                or "checking your browser" in f_body
                or "verify you are human" in f_body
                or "enable javascript and cookies" in f_body
            )
    except Exception:
        still_cf = True
    return cf_seen, (not still_cf)


def smart_download_images_fast(img_urls, referer, cookies=None):
    """Multi-variant fast downloader with magic-byte validation."""
    if not img_urls:
        return [], ""

    if "hivetoon" in urlparse(referer).netloc.lower() or "hivetoon" in img_urls[0].lower():
        imgs = download_hivetoon_images(img_urls, referer, cookies=cookies)
        return imgs, ("Hivetoon Direct/Proxy" if imgs else "")

    parsed_ref = urlparse(referer)
    origin = f"{parsed_ref.scheme}://{parsed_ref.netloc}"
    base_accept = "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"

    variants = [
        ("full-ref", {"Referer": referer, "Origin": origin, "Accept": base_accept, "Accept-Language": "en-US,en;q=0.9"}),
        ("root-ref", {"Referer": origin + "/", "Accept": base_accept, "Accept-Language": "en-US,en;q=0.9"}),
        ("no-ref", {"Accept": base_accept, "Accept-Language": "en-US,en;q=0.9"}),
    ]

    session = creq.Session(impersonate="chrome124")
    if cookies:
        session.cookies.update(cookies)

    chosen_hdrs = None
    chosen_label = ""
    probe_result = None
    probe_url = img_urls[0]
    try:
        for label, hdrs in variants:
            try:
                r = session.get(probe_url, headers=hdrs, timeout=20)
                if r.status_code == 200 and _is_valid_image_bytes(r.content):
                    chosen_hdrs = hdrs
                    chosen_label = label
                    probe_result = (r.content, r.headers.get("content-type", ""))
                    break
            except Exception:
                pass

        if not chosen_hdrs:
            return [], ""

        downloaded = []
        for idx, u in enumerate(img_urls, start=1):
            content = None
            ext = ".jpg"
            if idx == 1 and probe_result is not None:
                content, ctype = probe_result
                ext = _detect_image_ext(content, ctype, u)
            else:
                for attempt in range(2):
                    try:
                        r = session.get(u, headers=chosen_hdrs, timeout=25)
                        if r.status_code == 200 and _is_valid_image_bytes(r.content):
                            content = r.content
                            ext = _detect_image_ext(content, r.headers.get("content-type", ""), u)
                            break
                    except Exception:
                        pass
                    time.sleep(0.5)
            if content:
                downloaded.append((f"{idx:03d}{ext}", content))
            elif idx >= 3 and len(downloaded) == 0:
                break

        return downloaded, f"curl_cffi ({chosen_label})"
    finally:
        session.close()


def smart_try_fast(url):
    """Stage 1 of Smart Downloader: multi-fingerprint curl_cffi + broad extractor + Gemini selection."""
    t0 = time.time()
    report = {
        "layer": "دریافت سریع (curl_cffi)",
        "cf_status": "بدون چالش کلودفلر",
        "ai_status": "نیاز نشد",
        "cand_count": 0,
        "selected_count": 0,
        "dl_method": "",
        "elapsed": 0,
        "note_fa": "",
    }

    if is_browser_required_url(url):
        report["note_fa"] = "این سایت به رندر مرورگر نیاز دارد."
        return None, "", "", report, True

    html_text = None
    last_status = 0
    cf_detected = False

    for imp in ("chrome124", "chrome131"):
        headers = dict(PAGE_HEADERS)
        if "naver.com" in urlparse(url).netloc.lower():
            headers["Referer"] = "https://m.comic.naver.com/"
        try:
            r = creq.get(url, headers=headers, impersonate=imp, timeout=25)
            last_status = r.status_code
            soup_head = BeautifulSoup(r.text[:4000], "html.parser")
            t_head = soup_head.title.get_text(strip=True) if soup_head.title else ""
            print(f"[smart-fast] imp={imp} status={r.status_code} len={len(r.text)} title={t_head[:60]}")
            if r.status_code == 200 and not _is_cf_or_blocked_page(t_head, r.text, r.status_code):
                html_text = r.text
                break
            if _is_cf_or_blocked_page(t_head, r.text, r.status_code) or r.headers.get("cf-mitigated"):
                cf_detected = True
                break
        except Exception as e:
            print(f"[smart-fast] imp={imp} error: {e}")

    if not html_text:
        report["cf_status"] = "کلودفلر/بلاک شناسایی شد → ارجاع به مرورگر مخفی" if cf_detected else f"خطای اتصال ({last_status}) → ارجاع به مرورگر"
        return None, "", "", report, True

    page_title, candidates = smart_extract_candidates_from_html(html_text, url)
    report["cand_count"] = len(candidates)
    print(f"[smart-fast] extracted {len(candidates)} raw candidates from HTML.")

    if len(candidates) < 2:
        return None, "", "", report, True

    selected_urls = []
    ai_title = ""
    ai_chap = ""

    # Use Gemini to intelligently separate true chapter pages from ads/banners/covers
    if GEMINI_API_KEY:
        sel_cands, ai_meta, ai_status = ai_select_chapter_images(url, page_title, candidates)
        report["ai_status"] = ai_status
        if sel_cands and len(sel_cands) >= 2:
            selected_urls = [c["url"] for c in sel_cands]
            ai_title = ai_meta.get("series_title") or ""
            ai_chap = ai_meta.get("chapter_label") or ""
            report["note_fa"] = ai_meta.get("note_fa") or ""
        elif ai_meta.get("note_fa"):
            report["note_fa"] = ai_meta["note_fa"]

    # Deterministic fallback if Gemini didn't return pages
    if len(selected_urls) < 2:
        fallback = extract_json_pages(html_text) or extract_dom_images(html_text, url)
        if len(fallback) >= 2:
            selected_urls = fallback

    report["selected_count"] = len(selected_urls)
    if len(selected_urls) < 2:
        return None, ai_title, ai_chap, report, True

    images, dl_method = smart_download_images_fast(selected_urls, url)
    report["dl_method"] = dl_method
    report["elapsed"] = round(time.time() - t0, 1)

    if not is_download_complete(len(images), len(selected_urls)):
        print(f"[smart-fast] fast image download incomplete ({len(images)}/{len(selected_urls)}); escalating to browser.")
        return None, ai_title, ai_chap, report, True

    return images, ai_title, ai_chap, report, False


def _extract_image_lists_from_json_obj(obj, base_url, out_lists, depth=0):
    """Recursively finds ordered lists of chapter image URLs inside intercepted JSON API responses."""
    if depth > 8 or obj is None:
        return
    if isinstance(obj, list):
        if len(obj) >= 2:
            str_urls = []
            obj_urls = []
            for el in obj:
                if isinstance(el, str):
                    u = el.strip()
                    if u.startswith("//"):
                        u = "https:" + u
                    if u.startswith("http") and (IMG_EXT_RE.search(u) or "/uploads/" in u or "image" in u.lower()):
                        if not is_bad_image_url(u):
                            str_urls.append(u)
                    elif u.startswith("/") and IMG_EXT_RE.search(u) and not is_bad_image_url(u):
                        str_urls.append(urljoin(base_url, u))
                elif isinstance(el, dict):
                    for k in ("url", "src", "image", "img", "original", "file", "link", "path"):
                        val = el.get(k)
                        if isinstance(val, str):
                            u = val.strip()
                            if u.startswith("//"):
                                u = "https:" + u
                            if u.startswith("http") and not is_bad_image_url(u):
                                if IMG_EXT_RE.search(u) or "/uploads/" in u or "cdn" in u.lower() or "img" in u.lower():
                                    obj_urls.append(u)
                                    break
                            elif u.startswith("/") and IMG_EXT_RE.search(u) and not is_bad_image_url(u):
                                obj_urls.append(urljoin(base_url, u))
                                break
            picked = str_urls if len(str_urls) >= len(obj_urls) else obj_urls
            if len(picked) >= 2:
                out_lists.append(dedupe_keep_order(picked))
                return
        for el in obj[:60]:
            if isinstance(el, (dict, list)):
                _extract_image_lists_from_json_obj(el, base_url, out_lists, depth + 1)
    elif isinstance(obj, dict):
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _extract_image_lists_from_json_obj(v, base_url, out_lists, depth + 1)


def _merge_cand_snapshot(cand_map, snapshot):
    """Merges a DOM candidate snapshot into cand_map, keeping richest geometry & load state."""
    for it in snapshot:
        u = it.get("url") or ""
        if not u:
            continue
        prev = cand_map.get(u)
        if not prev:
            cand_map[u] = dict(it)
            continue
        # Preserve larger known dimensions and loaded state
        if (it.get("w") or 0) > (prev.get("w") or 0):
            prev["w"] = it["w"]
        if (it.get("h") or 0) > (prev.get("h") or 0):
            prev["h"] = it["h"]
        if it.get("loaded"):
            prev["loaded"] = True
        if it.get("dom_idx", -1) >= 0:
            prev["dom_idx"] = it["dom_idx"]
        if it.get("y") and (not prev.get("y") or it["y"] > 0):
            prev["y"] = it["y"]
        if it.get("container") and not prev.get("container"):
            prev["container"] = it["container"]
        if it.get("alt") and not prev.get("alt"):
            prev["alt"] = it["alt"]
        if it.get("captured"):
            prev["captured"] = True


def _smart_scroll_page(page, captured=None, cand_map=None):
    """
    Fast, container-aware viewport scroll (never blasts loading='eager' or stalls on broken ads).
    Handles both window scrolling and inner overflow-y scrollable reader containers.
    Returns scroll stats dict {max_y, scroll_h, steps, container_mode}.
    """
    # Reset scroll to top
    try:
        page.evaluate(
            """() => {
                window.scrollTo(0, 0);
                document.querySelectorAll('div, main, section').forEach(el => {
                    const st = getComputedStyle(el);
                    if ((st.overflowY === 'auto' || st.overflowY === 'scroll') && el.scrollHeight > el.clientHeight + 250) {
                        el.scrollTop = 0;
                    }
                });
            }"""
        )
        page.wait_for_timeout(350)
    except Exception:
        pass

    if cand_map is not None:
        try:
            _merge_cand_snapshot(cand_map, _smart_collect_rendered_candidates(page, captured or {}))
        except Exception:
            pass

    t_start = time.time()
    last_h = 0
    last_pos = -1
    stuck_ticks = 0
    stable_ticks = 0
    max_y = 0
    container_mode = "window"
    steps_done = 0

    for step in range(400):
        if (time.time() - t_start) > 90:
            print("[smart-scroll] reached 90s scroll budget, finishing.")
            break
        steps_done = step + 1

        info = page.evaluate(
            """() => {
                const vh = window.innerHeight || 768;
                const docEl = document.scrollingElement || document.documentElement || document.body;
                let bestEl = null;
                let bestOverflow = Math.max(0, (docEl ? docEl.scrollHeight : 0) - vh);

                // Detect if the reader actually scrolls inside an inner overflow-y container
                const candidates = document.querySelectorAll('main, section, div');
                for (const el of candidates) {
                    const sh = el.scrollHeight || 0;
                    const ch = el.clientHeight || 0;
                    if (sh <= ch + 300 || ch < 300) continue;
                    const st = getComputedStyle(el);
                    if (st.overflowY !== 'auto' && st.overflowY !== 'scroll') continue;
                    const rect = el.getBoundingClientRect();
                    if (rect.width < 320 || rect.height < 300) continue;
                    if ((sh - ch) > bestOverflow + 200) {
                        bestOverflow = sh - ch;
                        bestEl = el;
                    }
                }

                const totalH = bestEl
                    ? (bestEl.scrollHeight || 0)
                    : Math.max(document.body ? document.body.scrollHeight : 0, document.documentElement ? document.documentElement.scrollHeight : 0);
                const stepPx = totalH > 80000
                    ? Math.max(2200, Math.floor(vh * 2.8))
                    : (totalH > 30000 ? Math.max(1200, Math.floor(vh * 1.6)) : Math.max(480, Math.floor(vh * 0.85)));
                if (bestEl) {
                    bestEl.scrollTop += stepPx;
                    const sy = Math.round(bestEl.scrollTop);
                    const sh = Math.round(bestEl.scrollHeight);
                    const ch = Math.round(bestEl.clientHeight);
                    return { sh, sy, ch, atBottom: (sy + ch) >= (sh - 120), mode: 'container' };
                } else {
                    window.scrollBy(0, stepPx);
                    const sy = Math.round(window.scrollY || window.pageYOffset || 0);
                    const sh = Math.round(Math.max(
                        document.body ? document.body.scrollHeight : 0,
                        document.documentElement ? document.documentElement.scrollHeight : 0
                    ));
                    return { sh, sy, ch: vh, atBottom: (sy + vh) >= (sh - 120), mode: 'window' };
                }
            }"""
        )

        page.wait_for_timeout(160 if (info.get("sh") or 0) > 50000 else 280)

        sy = info.get("sy") or 0
        sh = info.get("sh") or 0
        container_mode = info.get("mode") or "window"
        if sy > max_y:
            max_y = sy

        if cand_map is not None and (step % 2 == 0 or info.get("atBottom")):
            try:
                _merge_cand_snapshot(cand_map, _smart_collect_rendered_candidates(page, captured or {}))
            except Exception:
                pass

        if info.get("atBottom"):
            if sh == last_h:
                stable_ticks += 1
                if stable_ticks >= 2:
                    break
            else:
                stable_ticks = 0
                page.wait_for_timeout(550)
        else:
            stable_ticks = 0
            if sy == last_pos:
                stuck_ticks += 1
                if stuck_ticks >= 4:
                    break
            else:
                stuck_ticks = 0

        last_h = sh
        last_pos = sy

    # Second pass: scroll any remaining unloaded <img> tags gently into view (capped at 12s)
    t_pass2 = time.time()
    try:
        unloaded_indices = page.evaluate(
            """() => {
                const imgs = Array.from(document.querySelectorAll('img'));
                const idxs = [];
                imgs.forEach((img, i) => {
                    if (img.closest('header, footer, nav, aside')) return;
                    const r = img.getBoundingClientRect();
                    const src = img.currentSrc || img.src || img.getAttribute('data-src') ||
                                img.getAttribute('data-lazy-src') || img.getAttribute('data-original') || '';
                    const isPlaceholder = !src || src.startsWith('data:');
                    const bigBox = r.width >= 260 || r.height >= 260;
                    if ((!isPlaceholder && (!img.complete || img.naturalWidth === 0)) || (isPlaceholder && bigBox)) {
                        idxs.push(i);
                    }
                });
                return idxs.slice(0, 40);
            }"""
        )
        if unloaded_indices:
            print(f"[smart-scroll] pass2 touching {len(unloaded_indices)} unloaded images...")
        for idx in unloaded_indices:
            if (time.time() - t_pass2) > 12:
                break
            try:
                page.locator("img").nth(idx).evaluate(
                    "el => el.scrollIntoView({ behavior: 'instant', block: 'center' })"
                )
                page.wait_for_timeout(280)
            except Exception:
                pass
    except Exception:
        pass

    page.wait_for_timeout(1200)
    if cand_map is not None:
        try:
            _merge_cand_snapshot(cand_map, _smart_collect_rendered_candidates(page, captured or {}))
        except Exception:
            pass

    return {"max_y": max_y, "scroll_h": last_h, "steps": steps_done, "mode": container_mode}


def _smart_collect_rendered_candidates(page, captured):
    """Collects all rendered <img> and <canvas> candidates without dropping unloaded placeholders."""
    items = page.evaluate(
        """() => {
            const out = [];
            const seenUrl = new Set();

            function ctxHint(el) {
                const hints = [];
                let p = el.parentElement;
                for (let d = 0; d < 4 && p; d++, p = p.parentElement) {
                    let h = p.tagName.toLowerCase();
                    if (p.id) h += '#' + p.id.slice(0, 25);
                    if (p.className && typeof p.className === 'string') {
                        const cls = p.className.trim().split(/\\s+/).filter(Boolean).slice(0, 2);
                        if (cls.length) h += '.' + cls.map(c => c.slice(0, 18)).join('.');
                    }
                    if (h.includes('#') || h.includes('.') || ['main','article','header','footer','nav','aside'].includes(h)) {
                        hints.push(h);
                    }
                    if (hints.length >= 2) break;
                }
                return hints.join(' < ');
            }

            const lazyAttrs = ['data-src', 'data-lazy-src', 'data-original', 'data-src-url', 'data-url', 'data-image', 'data-echo'];

            // 1. All <img> elements
            const imgs = Array.from(document.querySelectorAll('img'));
            imgs.forEach((img, domIdx) => {
                let src = img.currentSrc || img.src || '';
                if (!src || src.startsWith('data:')) {
                    for (const a of lazyAttrs) {
                        const v = (img.getAttribute(a) || '').trim();
                        if (v && !v.startsWith('data:')) { src = v; break; }
                    }
                }
                if (!src) {
                    const ss = (img.getAttribute('srcset') || img.getAttribute('data-srcset') || '').trim();
                    if (ss) {
                        const part = ss.split(',').pop().trim().split(/\\s+/)[0];
                        if (part && !part.startsWith('data:')) src = part;
                    }
                }
                if (!src || src.startsWith('data:image/svg') || src.startsWith('data:image/gif') || src.startsWith('data:')) return;

                const rect = img.getBoundingClientRect();
                const nw = img.naturalWidth || 0;
                const nh = img.naturalHeight || 0;
                const rw = Math.round(rect.width || 0);
                const rh = Math.round(rect.height || 0);
                const w = nw || rw;
                const h = nh || rh;
                // Only reject tiny images when naturalWidth is ACTUALLY loaded & tiny (never drop unloaded placeholders!)
                if (nw > 0 && nw < 180 && nh > 0 && nh < 180) return;
                if (seenUrl.has(src)) return;
                seenUrl.add(src);
                out.push({
                    kind: 'img',
                    dom_idx: domIdx,
                    url: src,
                    w,
                    h,
                    y: Math.round(rect.top + window.scrollY),
                    alt: (img.alt || '').slice(0, 60),
                    container: ctxHint(img),
                    in_link: !!img.closest('a'),
                    loaded: !!(img.complete && nw >= 200),
                    source: 'browser_dom',
                });
            });

            // 2. All large <canvas> elements
            const canvases = Array.from(document.querySelectorAll('canvas'));
            canvases.forEach((cv, cIdx) => {
                const rect = cv.getBoundingClientRect();
                const w = cv.width || Math.round(rect.width || 0);
                const h = cv.height || Math.round(rect.height || 0);
                if (w < 250 || h < 200) return;
                out.push({
                    kind: 'canvas',
                    dom_idx: cIdx,
                    url: 'canvas://' + cIdx,
                    w,
                    h,
                    y: Math.round(rect.top + window.scrollY),
                    alt: '',
                    container: ctxHint(cv),
                    in_link: !!cv.closest('a'),
                    loaded: true,
                    source: 'browser_canvas',
                });
            });

            out.sort((a, b) => (a.dom_idx ?? 0) - (b.dom_idx ?? 0));
            return out;
        }"""
    )

    for it in items:
        u = it.get("url") or ""
        it["captured"] = u in captured
    return items


def _smart_collect_clickables(page):
    try:
        return page.evaluate(
            """() => {
                const els = Array.from(document.querySelectorAll('button, a, [role="button"], input[type="button"], input[type="submit"]'));
                const out = [];
                let id = 0;
                for (const el of els) {
                    const r = el.getBoundingClientRect();
                    if (r.width < 20 || r.height < 16) continue;
                    const txt = (el.innerText || el.value || el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
                    if (!txt || txt.length > 60) continue;
                    el.setAttribute('data-smart-cid', String(id));
                    out.push({ id, text: txt, tag: el.tagName.toLowerCase(), y: Math.round(r.top) });
                    id++;
                    if (out.length >= 40) break;
                }
                return out;
            }"""
        )
    except Exception:
        return []


def _smart_fetch_in_page(page, img_url):
    try:
        res = page.evaluate(
            """async (u) => {
                try {
                    const r = await fetch(u, { credentials: 'include', cache: 'no-store' });
                    const ctype = (r.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
                    if (!r.ok) return { ok: false, status: r.status, ctype };
                    const buf = await r.arrayBuffer();
                    if (buf.byteLength < 3000) return { ok: false, status: r.status, size: buf.byteLength };
                    const bytes = new Uint8Array(buf);
                    let bin = '';
                    const chunk = 0x4000;
                    for (let i = 0; i < bytes.length; i += chunk) {
                        bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
                    }
                    return { ok: true, ctype, b64: btoa(bin) };
                } catch (e) {
                    return { ok: false, err: String(e) };
                }
            }""",
            img_url,
        )
        if res and res.get("ok") and res.get("b64"):
            body = base64.b64decode(res["b64"])
            if _is_valid_image_bytes(body):
                return body, res.get("ctype") or ""
    except Exception:
        pass
    return None, ""


def smart_run_browser(url):
    """Stage 2 of Smart Downloader: Camoufox (+Xvfb headed) + Universal CF Solver + AI Navigation + Sniffer + Gemini."""
    t0 = time.time()
    use_headed = bool(os.environ.get("DISPLAY"))
    report = {
        "layer": "مرورگر مخفی Camoufox (Xvfb)" if use_headed else "مرورگر مخفی Camoufox (Headless)",
        "cf_status": "بدون چالش کلودفلر",
        "ai_status": "نیاز نشد",
        "cand_count": 0,
        "selected_count": 0,
        "dl_method": "",
        "elapsed": 0,
        "note_fa": "",
        "debug": "",
    }

    ctx_mgr = _create_camoufox_context()

    with ctx_mgr as browser:
        page = browser.new_page()
        captured = {}
        api_image_lists = []
        raw_api_texts = []

        def handle_response(resp):
            try:
                if resp.status == 200:
                    ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                    if ctype.startswith("image/") or IMG_EXT_RE.search(resp.url) or "octet-stream" in ctype:
                        body = resp.body()
                        if _is_valid_image_bytes(body):
                            captured[resp.url] = (ctype, body)
                            req_url = getattr(resp.request, "url", None)
                            if req_url and req_url != resp.url:
                                captured[req_url] = (ctype, body)
                    elif (
                        "json" in ctype or "x-component" in ctype or "text/plain" in ctype
                    ) and not any(x in resp.url.lower() for x in ("analytics", "google", "facebook", "doubleclick", "ads", "sentry")):
                        raw_txt = resp.text()
                        if raw_txt and 40 <= len(raw_txt) < 2_000_000 and ("http" in raw_txt or ".webp" in raw_txt or ".jpg" in raw_txt or ".png" in raw_txt):
                            if len(raw_api_texts) < 15:
                                raw_api_texts.append(raw_txt)
                            if "json" in ctype:
                                try:
                                    parsed_j = json.loads(raw_txt)
                                    found_lists = []
                                    _extract_image_lists_from_json_obj(parsed_j, resp.url, found_lists)
                                    for fl in found_lists:
                                        if len(fl) >= 2:
                                            api_image_lists.append(fl)
                                except Exception:
                                    pass
                            else:
                                # Next.js RSC (text/x-component) / plain payloads
                                rsc_urls = _mine_script_image_clusters(raw_txt, resp.url)
                                if len(rsc_urls) >= 2:
                                    api_image_lists.append(rsc_urls)
            except Exception:
                pass

        page.on("response", handle_response)
        try:
            if is_browser_required_url(url):
                _, _, _, mf_imgs = extract_mangafire_on_page(page, url, captured)
                report["selected_count"] = len(mf_imgs)
                report["dl_method"] = "رندر مرورگر (MangaFire)"
                report["elapsed"] = round(time.time() - t0, 1)
                return mf_imgs, "", "", report

            safe_goto(page, url, timeout=60000)
            page.wait_for_timeout(3000)

            cf_seen, cf_passed = smart_clear_cloudflare(page, label="main", max_attempts=8)
            if cf_seen:
                report["cf_status"] = "عبور موفق از کلودفلر ✅" if cf_passed else "قفل روی کلودفلر / Turnstile ❌"

            cand_map = {}
            scroll_stats = _smart_scroll_page(page, captured=captured, cand_map=cand_map)
            cur_url = page.url or url
            page_title = page.title() or ""
            rendered_cands = list(cand_map.values())
            rendered_cands.sort(key=lambda c: (c.get("dom_idx", 10**9) if c.get("dom_idx", -1) >= 0 else 10**9, c.get("y") or 0))

            # AI-assisted interaction if page looks blocked by an age gate / overlay / mode button
            if len(rendered_cands) < 2 and cf_passed and GEMINI_API_KEY:
                clickables = _smart_collect_clickables(page)
                try:
                    vis_txt = page.evaluate("() => (document.body && document.body.innerText || '').slice(0, 800)")
                except Exception:
                    vis_txt = ""
                click_id, reason = ai_find_action_to_unblock(cur_url, page_title, vis_txt, clickables)
                if click_id is not None:
                    print(f"[smart-ai] clicking element #{click_id} ({reason})")
                    try:
                        page.locator(f'[data-smart-cid="{click_id}"]').first.click(timeout=5000)
                        page.wait_for_timeout(3500)
                        scroll_stats = _smart_scroll_page(page, captured=captured, cand_map=cand_map)
                        cur_url = page.url or cur_url
                        page_title = page.title() or page_title
                        rendered_cands = list(cand_map.values())
                        rendered_cands.sort(key=lambda c: (c.get("dom_idx", 10**9) if c.get("dom_idx", -1) >= 0 else 10**9, c.get("y") or 0))
                        report["note_fa"] = f"تعامل هوشمند انجام شد ({reason[:60]})"
                    except Exception as ce:
                        print(f"[smart-ai] click failed: {ce}")

            dom_count = len(rendered_cands)
            for c in rendered_cands:
                c["captured"] = (c.get("url") or "") in captured

            # ALWAYS merge intercepted JSON/RSC API lists & embedded HTML/script JSON arrays
            html_content = page.content()
            _, html_cands = smart_extract_candidates_from_html(html_content, cur_url)
            existing_urls = {c.get("url") for c in rendered_cands}
            script_api_added = 0

            # 1) Merge best API/RSC list
            best_api_list = max(api_image_lists, key=len) if api_image_lists else []
            if len(best_api_list) >= 2:
                print(f"[smart-browser] intercepted API/RSC image list with {len(best_api_list)} URLs.")
                api_order = {u: idx for idx, u in enumerate(best_api_list)}
                for idx, u in enumerate(best_api_list):
                    if u not in existing_urls:
                        rendered_cands.append({
                            "kind": "img",
                            "dom_idx": -1,
                            "url": u,
                            "w": 0,
                            "h": 0,
                            "y": idx * 1000,
                            "alt": "",
                            "container": "api_json",
                            "in_link": False,
                            "loaded": False,
                            "captured": u in captured,
                            "source": "api_json",
                        })
                        existing_urls.add(u)
                        script_api_added += 1
                in_api = [c for c in rendered_cands if c.get("url") in api_order]
                not_in_api = [c for c in rendered_cands if c.get("url") not in api_order]
                in_api.sort(key=lambda c: api_order[c["url"]])
                rendered_cands = in_api + not_in_api

            # 2) Merge structured script/JSON/cluster candidates from HTML
            script_sources = ("ts_reader", "script_array", "script_json", "json_pages", "noscript", "script_cluster")
            script_list_urls = [hc["url"] for hc in html_cands if hc.get("source") in script_sources]
            for hc in html_cands:
                if hc["url"] not in existing_urls and (len(rendered_cands) < 4 or hc.get("source") in script_sources):
                    hc["captured"] = hc["url"] in captured
                    rendered_cands.append(hc)
                    existing_urls.add(hc["url"])
                    script_api_added += 1

            # 3) Sibling CDN mining: if we know a CDN folder from loaded DOM/captured images,
            #    sweep unescaped HTML + raw API/RSC payloads for ANY sibling URLs on that exact same CDN folder!
            known_patterns = {}
            for c in rendered_cands:
                u = c.get("url") or ""
                if u.startswith("http") and not is_bad_image_url(u):
                    pk = url_pattern_key(u)
                    known_patterns[pk] = known_patterns.get(pk, 0) + 1
            active_patterns = {pk for pk, cnt in known_patterns.items() if cnt >= 2}
            if active_patterns:
                corpus_blob = _deep_unescape(html_content)
                if raw_api_texts:
                    corpus_blob += "\n" + _deep_unescape("\n".join(raw_api_texts))
                mined_siblings = []
                for m in re.finditer(
                    r"https?://[^\s\"'<>\\`(){}\[\]]+\.(?:webp|jpe?g|png|avif)(?:\?[^\s\"'<>\\`(){}\[\]]*)?",
                    corpus_blob,
                    re.I,
                ):
                    u = m.group(0).rstrip(".,;:")
                    if u in existing_urls or is_bad_image_url(u):
                        continue
                    if url_pattern_key(u) in active_patterns:
                        mined_siblings.append(u)
                        existing_urls.add(u)
                if mined_siblings:
                    print(f"[smart-browser] sibling CDN mining recovered {len(mined_siblings)} extra URLs!")
                    for u in mined_siblings:
                        rendered_cands.append({
                            "kind": "img",
                            "dom_idx": -1,
                            "url": u,
                            "w": 0,
                            "h": 0,
                            "y": 0,
                            "alt": "",
                            "container": "script_sibling",
                            "in_link": False,
                            "loaded": False,
                            "captured": u in captured,
                            "source": "script_sibling",
                        })
                        script_api_added += 1

            # If a script cluster/list gave a complete ordered sequence that covers DOM images, preserve its exact order
            if len(script_list_urls) > dom_count and not best_api_list:
                sc_order = {u: idx for idx, u in enumerate(script_list_urls)}
                in_sc = [c for c in rendered_cands if c.get("url") in sc_order]
                not_in_sc = [c for c in rendered_cands if c.get("url") not in sc_order]
                if len(in_sc) >= 2:
                    in_sc.sort(key=lambda c: sc_order[c["url"]])
                    rendered_cands = in_sc + not_in_sc

            # 4) Include any large captured network images missed by DOM
            for net_url, (ctype, body) in captured.items():
                if net_url not in existing_urls and len(body) >= 15000 and not is_bad_image_url(net_url):
                    w_px, h_px = 0, 0
                    try:
                        with Image.open(io.BytesIO(body)) as im:
                            w_px, h_px = im.size
                    except Exception:
                        pass
                    if w_px >= 350 or (w_px == 0 and len(body) >= 25000):
                        rendered_cands.append({
                            "kind": "img",
                            "dom_idx": -1,
                            "url": net_url,
                            "w": w_px,
                            "h": h_px,
                            "y": 0,
                            "alt": "",
                            "container": "network_sniffer",
                            "in_link": False,
                            "loaded": True,
                            "captured": True,
                            "source": "network_sniffer",
                        })
                        existing_urls.add(net_url)

            report["cand_count"] = len(rendered_cands)
            report["debug"] = (
                f"DOM={dom_count} • اسکریپت/API=+{script_api_added} • "
                f"شبکه={len(captured)} • اسکرول={scroll_stats.get('max_y', 0)}/{scroll_stats.get('scroll_h', 0)}px ({scroll_stats.get('mode', 'w')})"
            )
            print(f"[smart-browser] title={page_title[:65]} cands={len(rendered_cands)} ({report['debug']})")

            selected = []
            ai_title = ""
            ai_chap = ""

            if len(rendered_cands) >= 2 and GEMINI_API_KEY:
                sel_cands, ai_meta, ai_status = ai_select_chapter_images(cur_url, page_title, rendered_cands)
                report["ai_status"] = ai_status
                if sel_cands and len(sel_cands) >= 2:
                    selected = sel_cands
                    ai_title = ai_meta.get("series_title") or ""
                    ai_chap = ai_meta.get("chapter_label") or ""
                    if ai_meta.get("note_fa") and not report["note_fa"]:
                        report["note_fa"] = ai_meta["note_fa"]
                elif ai_meta.get("note_fa"):
                    report["note_fa"] = ai_meta["note_fa"]

            # Deterministic fallback if AI unavailable or returned empty
            if len(selected) < 2:
                wide_dom = [
                    c for c in rendered_cands
                    if c.get("kind") == "canvas"
                    or (
                        not c.get("in_link")
                        and not is_bad_image_url(c.get("url") or "")
                        and not any(tok in (c.get("container") or "").lower() for tok in ("comment", "disqus", "footer", "header", "nav", "sidebar", "aside"))
                        and (c.get("w", 0) >= 400 or c.get("source") in ("ts_reader", "json_pages", "script_array", "script_json", "script_cluster", "api_json"))
                    )
                ]
                if len(wide_dom) >= 2:
                    # Prefer grouping by DOM reader container (handles multi-CDN sites like Comix where pages span multiple hosts)
                    ctx_groups = {}
                    for c in wide_dom:
                        if c.get("kind") == "img":
                            ctx = (c.get("container") or "").strip()
                            if ctx and ctx not in ("network_sniffer", "api_json", "script_cluster", "script_sibling", "script_json", "script_array", "ts_reader"):
                                ctx_groups.setdefault(ctx, []).append(c)
                    best_ctx_group = max(ctx_groups.values(), key=len) if ctx_groups else []

                    img_urls_only = [c["url"] for c in wide_dom if c.get("kind") == "img"]
                    best_url_cluster = pick_best_cluster(img_urls_only) if len(img_urls_only) >= 2 else []

                    if len(best_ctx_group) >= max(2, len(best_url_cluster)):
                        selected = best_ctx_group
                        print(f"[smart-fallback] selected {len(selected)} pages by DOM container.")
                    elif len(best_url_cluster) >= 2:
                        best_set = set(best_url_cluster)
                        selected = [c for c in wide_dom if c.get("kind") == "canvas" or c["url"] in best_set]
                        print(f"[smart-fallback] selected {len(selected)} pages by URL cluster.")
                    else:
                        selected = wide_dom
                else:
                    fb_urls = extract_json_pages(html_content) or extract_dom_images(html_content, cur_url)
                    selected = [{"kind": "img", "url": u, "dom_idx": -1} for u in fb_urls]

            report["selected_count"] = len(selected)

            if len(selected) < 2:
                if GEMINI_API_KEY:
                    try:
                        shot = page.screenshot(type="jpeg", quality=60)
                    except Exception:
                        shot = None
                    try:
                        vis_txt = page.evaluate("() => (document.body && document.body.innerText || '').slice(0, 700)")
                    except Exception:
                        vis_txt = ""
                    diag = ai_diagnose_failure(cur_url, page_title, vis_txt, shot)
                    if diag:
                        report["note_fa"] = diag
                report["elapsed"] = round(time.time() - t0, 1)
                return [], ai_title, ai_chap, report

            # Acquire bytes for each selected page via 6-tier strategy (indexed to preserve exact order!)
            parsed_ref = urlparse(cur_url)
            req_headers = {
                "Referer": cur_url,
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            }
            if "naver.com" not in parsed_ref.netloc.lower():
                req_headers["Origin"] = f"{parsed_ref.scheme}://{parsed_ref.netloc}"

            images_by_idx = {}
            methods_used = set()
            missing_urls = []

            for idx, item in enumerate(selected, start=1):
                kind = item.get("kind", "img")
                u = item.get("url") or ""

                if kind == "canvas":
                    c_idx = item.get("dom_idx", -1)
                    if c_idx >= 0:
                        loc = page.locator("canvas").nth(c_idx)
                        try:
                            loc.evaluate("el => el.scrollIntoView({ behavior: 'instant', block: 'center' })")
                            page.wait_for_timeout(200)
                        except Exception:
                            pass
                        res = capture_locator_image(page, loc, captured, req_headers)
                        if res:
                            ext, body = res
                            images_by_idx[idx] = (f"{idx:03d}{ext}", body)
                            methods_used.add("Canvas")
                    continue

                # Tier 1: Network sniffer cache
                if u in captured:
                    ctype, body = captured[u]
                    ext = _detect_image_ext(body, ctype, u)
                    images_by_idx[idx] = (f"{idx:03d}{ext}", body)
                    methods_used.add("شنود شبکه")
                    continue

                # Tier 2: Playwright context request (no CORS issues, full browser cookies & headers)
                fetched = False
                if u.startswith("http"):
                    try:
                        resp = page.context.request.get(u, headers=req_headers, timeout=25000)
                        if resp.status == 200:
                            raw = resp.body()
                            if _is_valid_image_bytes(raw):
                                ctype = resp.headers.get("content-type", "")
                                ext = _detect_image_ext(raw, ctype, u)
                                images_by_idx[idx] = (f"{idx:03d}{ext}", raw)
                                methods_used.add("درخواست مرورگر")
                                fetched = True
                    except Exception:
                        pass
                if fetched:
                    continue

                # Tier 3: In-page fetch()
                body, ctype = _smart_fetch_in_page(page, u)
                if body:
                    ext = _detect_image_ext(body, ctype, u)
                    images_by_idx[idx] = (f"{idx:03d}{ext}", body)
                    methods_used.add("Fetch مرورگر")
                    continue

                # Tier 4: Direct element screenshot matched safely by exact image URL (immune to SPA DOM shifts)
                if u.startswith("http"):
                    try:
                        tagged = page.evaluate(
                            """(targetUrl) => {
                                document.querySelectorAll('[data-smart-shot]').forEach(el => el.removeAttribute('data-smart-shot'));
                                const lazyAttrs = ['data-src', 'data-lazy-src', 'data-original', 'data-src-url', 'data-url'];
                                for (const img of document.querySelectorAll('img')) {
                                    const candidates = [img.currentSrc, img.src];
                                    for (const a of lazyAttrs) candidates.push(img.getAttribute(a) || '');
                                    if (candidates.includes(targetUrl) && img.complete && img.naturalWidth >= 200) {
                                        img.setAttribute('data-smart-shot', '1');
                                        img.scrollIntoView({ behavior: 'instant', block: 'center' });
                                        return true;
                                    }
                                }
                                return false;
                            }""",
                            u,
                        )
                        if tagged:
                            page.wait_for_timeout(150)
                            loc = page.locator('[data-smart-shot="1"]').first
                            raw = loc.screenshot(type="jpeg", quality=92)
                            try:
                                page.evaluate("() => document.querySelectorAll('[data-smart-shot]').forEach(el => el.removeAttribute('data-smart-shot'))")
                            except Exception:
                                pass
                            if _is_valid_image_bytes(raw):
                                images_by_idx[idx] = (f"{idx:03d}.jpg", raw)
                                methods_used.add("اسکرین‌شات DOM")
                                continue
                    except Exception:
                        pass

                missing_urls.append((idx, u))

            # Tier 5: External curl_cffi with browser cookies for ANY missing pages
            if missing_urls:
                cookies = {c["name"]: c["value"] for c in page.context.cookies()}
                still_missing = []
                http_missing = [(orig_idx, u) for orig_idx, u in missing_urls if u.startswith("http")]
                url_list = [u for _, u in http_missing]
                if url_list:
                    ext_imgs, ext_m = smart_download_images_fast(url_list, cur_url, cookies=cookies)
                    if ext_imgs:
                        recovered = 0
                        for fname, data in ext_imgs:
                            stem = fname.split(".", 1)[0]
                            if stem.isdigit():
                                pos_i = int(stem) - 1
                                if 0 <= pos_i < len(http_missing):
                                    orig_idx, orig_u = http_missing[pos_i]
                                    ext = _detect_image_ext(data, "", orig_u)
                                    images_by_idx[orig_idx] = (f"{orig_idx:03d}{ext}", data)
                                    recovered += 1
                        if recovered > 0:
                            methods_used.add(ext_m or "curl_cffi+Cookies")
                        remaining = [(orig_idx, u) for orig_idx, u in missing_urls if orig_idx not in images_by_idx]
                        if remaining and any(u.startswith("http") for _, u in remaining):
                            sess = creq.Session(impersonate="chrome124")
                            try:
                                sess.cookies.update(cookies)
                                for orig_idx, u in remaining:
                                    ok_one = False
                                    if u.startswith("http"):
                                        try:
                                            r = sess.get(u, headers=req_headers, timeout=20)
                                            if r.status_code == 200 and _is_valid_image_bytes(r.content):
                                                ext = _detect_image_ext(r.content, r.headers.get("content-type", ""), u)
                                                images_by_idx[orig_idx] = (f"{orig_idx:03d}{ext}", r.content)
                                                methods_used.add("curl_cffi+Cookies")
                                                ok_one = True
                                        except Exception:
                                            pass
                                    if not ok_one:
                                        still_missing.append((orig_idx, u))
                            finally:
                                sess.close()
                            missing_urls = still_missing
                        else:
                            missing_urls = remaining

            # Tier 6: Separate CDN host behind its own Cloudflare Turnstile (if pages still missing)
            if len(missing_urls) >= 2 and len(images_by_idx) < len(selected) // 2:
                first_missing_url = missing_urls[0][1]
                if first_missing_url.startswith("http"):
                    cdn_host = urlparse(first_missing_url).netloc.lower()
                    print(f"[smart-browser] {len(missing_urls)} images failed on {cdn_host}; trying direct CDN Cloudflare clearance...")
                    try:
                        safe_goto(page, first_missing_url, timeout=45000)
                        cdn_cf_seen, cdn_cf_ok = smart_clear_cloudflare(page, label="cdn", max_attempts=7)
                        if cdn_cf_seen:
                            report["cf_status"] = "عبور موفق از کلودفلر CDN ✅" if cdn_cf_ok else "قفل روی کلودفلر CDN ❌"
                        still_missing = []
                        got_cdn = 0
                        for pos, (orig_idx, u) in enumerate(missing_urls):
                            if u in captured:
                                ctype, body = captured[u]
                                images_by_idx[orig_idx] = (f"{orig_idx:03d}{_detect_image_ext(body, ctype, u)}", body)
                                got_cdn += 1
                                continue
                            body, ctype = _smart_fetch_in_page(page, u)
                            if body:
                                images_by_idx[orig_idx] = (f"{orig_idx:03d}{_detect_image_ext(body, ctype, u)}", body)
                                got_cdn += 1
                            else:
                                still_missing.append((orig_idx, u))
                                if got_cdn == 0 and len(still_missing) >= 2:
                                    still_missing.extend(missing_urls[pos + 1:])
                                    break
                        if got_cdn > 0:
                            methods_used.add("عبور مستقیم CDN")
                        missing_urls = still_missing
                    except Exception as e:
                        print(f"[smart-browser] CDN clearance error: {e}")

            # Last resort: wsrv.nl proxy for any remaining missing pages
            if missing_urls:
                wsrv_ok = 0
                for pos, (orig_idx, u) in enumerate(missing_urls):
                    if not u.startswith("http"):
                        continue
                    try:
                        r = requests.get(
                            f"https://wsrv.nl/?url={quote(u, safe='')}&q=95",
                            headers={"Accept": "image/*,*/*;q=0.8"},
                            timeout=25,
                        )
                        if r.status_code == 200 and _is_valid_image_bytes(r.content):
                            images_by_idx[orig_idx] = (f"{orig_idx:03d}{_detect_image_ext(r.content, r.headers.get('content-type', ''), u)}", r.content)
                            wsrv_ok += 1
                        elif pos >= 1 and wsrv_ok == 0:
                            break
                    except Exception:
                        if pos >= 1 and wsrv_ok == 0:
                            break
                if wsrv_ok > 0:
                    methods_used.add("پروکسی wsrv")

            images = [images_by_idx[k] for k in sorted(images_by_idx.keys())]

            if len(images) < 2 and GEMINI_API_KEY and not report["note_fa"]:
                try:
                    shot = page.screenshot(type="jpeg", quality=60)
                except Exception:
                    shot = None
                try:
                    vis_txt = page.evaluate("() => (document.body && document.body.innerText || '').slice(0, 700)")
                except Exception:
                    vis_txt = ""
                diag = ai_diagnose_failure(cur_url, page_title, vis_txt, shot)
                if diag:
                    report["note_fa"] = diag

            report["dl_method"] = " + ".join(sorted(methods_used)) if methods_used else "-"
            report["elapsed"] = round(time.time() - t0, 1)
            return images, ai_title, ai_chap, report
        finally:
            try:
                page.remove_listener("response", handle_response)
            except Exception:
                pass
            try:
                page.close()
            except Exception:
                pass



def _load_vision_font(size=22):
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ):
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _render_vision_tile(raw_bytes, tile_w=240, tile_h=300):
    """Renders a clean thumbnail tile; for tall manhwa strips shows top + bottom halves clearly."""
    tile = Image.new("RGB", (tile_w, tile_h), (30, 30, 36))
    try:
        im = Image.open(io.BytesIO(raw_bytes))
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            if im.mode == "P":
                im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1] if im.mode in ("RGBA", "LA") else None)
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
    except Exception:
        draw = ImageDraw.Draw(tile)
        draw.rectangle([0, 0, tile_w - 1, tile_h - 1], outline=(220, 60, 60), width=3)
        return tile

    try:
        w, h = im.size
        if w <= 0 or h <= 0:
            return tile

        aspect = h / float(w)
        if aspect > 2.2:
            # Tall vertical manhwa strip: scale to tile_w and show top half + bottom half split by yellow bar
            scaled_h = max(tile_h, int(round(h * (tile_w / float(w)))))
            resized = im.resize((tile_w, scaled_h), Image.Resampling.LANCZOS)
            half_h = (tile_h - 4) // 2
            top_part = resized.crop((0, 0, tile_w, min(half_h, scaled_h)))
            bot_start = max(0, scaled_h - half_h)
            bot_part = resized.crop((0, bot_start, tile_w, scaled_h))
            tile.paste(top_part, (0, 0))
            draw = ImageDraw.Draw(tile)
            draw.rectangle([0, half_h, tile_w, half_h + 3], fill=(245, 195, 45))
            tile.paste(bot_part, (0, half_h + 4))
            resized.close()
        else:
            scale = min(tile_w / float(w), tile_h / float(h))
            nw = max(1, int(round(w * scale)))
            nh = max(1, int(round(h * scale)))
            resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
            ox = (tile_w - nw) // 2
            oy = (tile_h - nh) // 2
            tile.paste(resized, (ox, oy))
            resized.close()
    finally:
        im.close()

    return tile


def _build_vision_contact_sheets(indexed_images, cols=4, max_per_sheet=16, tile_w=240, tile_h=300):
    """Builds 1 or more labeled JPEG contact sheets with crisp #N badges for Gemini Vision."""
    font = _load_vision_font(22)
    pad = 10
    sheets = []

    for start in range(0, len(indexed_images), max_per_sheet):
        chunk = indexed_images[start:start + max_per_sheet]
        rows = max(1, math.ceil(len(chunk) / float(cols)))
        sheet_w = cols * tile_w + (cols + 1) * pad
        sheet_h = rows * tile_h + (rows + 1) * pad
        canvas = Image.new("RGB", (sheet_w, sheet_h), (18, 18, 22))
        draw = ImageDraw.Draw(canvas)

        for slot, (page_num, raw_bytes) in enumerate(chunk):
            r = slot // cols
            c = slot % cols
            x0 = pad + c * (tile_w + pad)
            y0 = pad + r * (tile_h + pad)
            tile = _render_vision_tile(raw_bytes, tile_w=tile_w, tile_h=tile_h)
            canvas.paste(tile, (x0, y0))
            tile.close()

            draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + tile_h - 1], outline=(95, 95, 110), width=2)

            label = f"#{page_num}"
            try:
                tb = draw.textbbox((0, 0), label, font=font)
                tw = tb[2] - tb[0]
                th = tb[3] - tb[1]
            except Exception:
                tw, th = len(label) * 12, 22
            bx1 = x0 + tw + 16
            by1 = y0 + th + 12
            draw.rectangle([x0, y0, bx1, by1], fill=(210, 32, 48))
            draw.text((x0 + 8, y0 + 4), label, fill=(255, 255, 255), font=font)

        buf = io.BytesIO()
        canvas.save(buf, format="JPEG", quality=78, optimize=True)
        canvas.close()
        sheets.append(buf.getvalue())

    return sheets


def _pick_pages_for_vision(images, max_inspect=32):
    """
    Selects up to 32 pages (max 2 contact sheets) to visually inspect:
    - If <= 32 pages: inspects ALL pages.
    - If > 32 pages: inspects first 12 + last 12 + up to 8 suspicious middle pages (outlier width/aspect/size).
    """
    n = len(images)
    if n <= max_inspect:
        return [(i + 1, images[i][1]) for i in range(n)]

    # Measure widths/heights/sizes quickly to flag outlier middle images
    dims = []
    widths = []
    for i, (_, raw) in enumerate(images):
        w, h = 0, 0
        try:
            with Image.open(io.BytesIO(raw)) as im:
                w, h = im.size
        except Exception:
            pass
        dims.append((w, h, len(raw)))
        if w > 0:
            widths.append(w)

    widths.sort()
    median_w = widths[len(widths) // 2] if widths else 800

    chosen = set(range(1, 13)) | set(range(n - 11, n + 1))

    middle_scores = []
    for pnum in range(13, n - 11):
        w, h, sz = dims[pnum - 1]
        score = 0
        if w == 0 or h == 0:
            score += 5
        else:
            if median_w > 0 and abs(w - median_w) / float(median_w) > 0.22:
                score += 3
            if (h / float(w)) < 0.8:
                score += 3
        if sz < 40000:
            score += 2
        if score > 0:
            middle_scores.append((score, pnum))

    middle_scores.sort(key=lambda x: (-x[0], x[1]))
    slots_left = max_inspect - len(chosen)
    for _, pnum in middle_scores[:slots_left]:
        chosen.add(pnum)

    ordered = sorted(chosen)
    return [(pnum, images[pnum - 1][1]) for pnum in ordered]


def ai_vision_inspect_images(page_url, images):
    """
    Uses Gemini Vision on labeled contact sheets to visually inspect downloaded chapter pages:
    - Removes ONLY 100% confirmed non-story junk (ads, scanlation recruitment/Discord/Patreon credits,
      broken/error placeholders, unrelated cover thumbnails).
    - Checks whether the artwork appears visually scrambled/shuffled (DRM tile scramble).
    Returns (cleaned_images, vision_info_dict).
    """
    if not GEMINI_API_KEY or len(images) < 2:
        return images, {"status": "غیرفعال", "checked": 0, "removed": [], "scrambled": False, "summary_fa": ""}

    t0 = time.time()
    picked = _pick_pages_for_vision(images, max_inspect=32)
    inspected_nums = {pnum for pnum, _ in picked}

    try:
        sheets = _build_vision_contact_sheets(picked, cols=4, max_per_sheet=16, tile_w=240, tile_h=300)
    except Exception as e:
        print(f"[smart-vision] contact sheet build error: {e}")
        return images, {"status": f"خطای آماده‌سازی ({str(e)[:40]})", "checked": 0, "removed": [], "scrambled": False, "summary_fa": ""}

    prompt = (
        "You are visually inspecting downloaded manga/manhwa chapter pages shown in the attached contact sheet image(s).\n"
        "Each tile has a red page number badge (#1, #2, ...) at its top-left corner.\n"
        "Note: Very tall vertical manhwa strips are displayed as top-half + bottom-half separated by a thin yellow bar — that is normal.\n\n"
        "TASK 1 — IDENTIFY PURE JUNK PAGES TO REMOVE (BE VERY CONSERVATIVE!):\n"
        "Put a page number in 'remove_pages' ONLY if you are 100% visually certain the ENTIRE tile is NOT manga/manhwa story content:\n"
        "  • External ad banners (gambling, casino, betting, adult/dating ads, app install ads)\n"
        "  • Scanlation group credit/promo/recruitment/Discord/Patreon/Ko-fi/donation/'Read on ...' pages that contain NO comic story panels\n"
        "  • Broken/blank/solid-color error placeholders ('404', 'Image not found', 'Forbidden', corrupted static)\n"
        "  • Unrelated recommended manga cover thumbnails or site logos\n"
        "STRICT SAFETY RULE: NEVER remove real comic/manga/manhwa story pages, chapter cover/title illustrations, "
        "omake/bonus art, sound-effect panels, black/white transition panels that belong to a vertical webtoon strip, "
        "or story pages that merely have a small watermark/logo in the corner! When in doubt, KEEP the page.\n\n"
        "TASK 2 — CHECK FOR SCRAMBLED/SHUFFLED ARTWORK:\n"
        "Set 'is_scrambled' to true ONLY if the comic panels inside the pages look visibly cut into misaligned/shuffled puzzle blocks (anti-scraping DRM scramble).\n\n"
        "Return ONLY JSON:\n"
        '{"remove_pages": [1, 21], "is_scrambled": false, "summary_fa": "یک جمله کوتاه فارسی درباره وضعیت بصری تصاویر و دلیل حذف موارد اضافی (در صورت وجود)"}\n\n'
        f"Source URL: {page_url}\n"
        f"Total chapter pages: {len(images)} | Inspected page numbers in sheets: {sorted(inspected_nums)}"
    )

    parsed, model, err = _call_gemini_json(prompt, image_jpeg_bytes=sheets)
    dt = round(time.time() - t0, 1)
    if not isinstance(parsed, dict):
        print(f"[smart-vision] Gemini Vision failed ({err})")
        return images, {"status": f"خطا ({err})", "checked": len(picked), "removed": [], "scrambled": False, "summary_fa": ""}

    raw_remove = parsed.get("remove_pages") or []
    valid_remove = []
    for x in raw_remove:
        if isinstance(x, int) and not isinstance(x, bool) and x in inspected_nums and x not in valid_remove:
            valid_remove.append(x)
    valid_remove.sort()

    # Safety guard: never wipe out a large fraction of the chapter or leave < 2 pages
    max_allowed_remove = max(2, int(len(images) * 0.35))
    if len(valid_remove) > max_allowed_remove or (len(images) - len(valid_remove)) < 2:
        print(f"[smart-vision] safety guard blocked excessive removal ({len(valid_remove)}/{len(images)}).")
        valid_remove = []

    remove_set = set(valid_remove)
    cleaned = []
    for idx, (fname, raw_bytes) in enumerate(images, start=1):
        if idx in remove_set:
            continue
        ext = Path(fname).suffix.lower() or _detect_image_ext(raw_bytes)
        cleaned.append((f"{len(cleaned) + 1:03d}{ext}", raw_bytes))

    is_scrambled = bool(parsed.get("is_scrambled"))
    summary_fa = str(parsed.get("summary_fa") or "").strip()[:240]

    if valid_remove:
        rm_str = "، ".join(f"#{n}" for n in valid_remove[:8])
        if len(valid_remove) > 8:
            rm_str += "…"
        status_txt = f"فعال ✅ ({len(picked)} صفحه دیده شد • {len(valid_remove)} تبلیغ/بنر حذف شد [{rm_str}] • {dt}s)"
    else:
        status_txt = f"فعال ✅ ({len(picked)} صفحه دیده شد • همه صفحات اصلی و سالم • {dt}s)"

    print(f"[smart-vision] model={model} checked={len(picked)} removed={valid_remove} scrambled={is_scrambled} dt={dt}s")
    return cleaned, {
        "status": status_txt,
        "checked": len(picked),
        "removed": valid_remove,
        "scrambled": is_scrambled,
        "summary_fa": summary_fa,
        "model": model,
    }


def send_smart_report(url, success, pages_count, report):
    host = urlparse(url).netloc or url[:40]
    header = "🧠 <b>گزارش تست دانلود هوشمند — موفق ✅</b>" if success else "🧠 <b>گزارش تست دانلود هوشمند — ناموفق ❌</b>"
    lines = [
        header,
        "",
        f"🌐 <b>سایت:</b> <code>{_smart_escape_html(host)}</code>",
        f"🚀 <b>لایه اجرا:</b> {_smart_escape_html(report.get('layer') or '-')}",
        f"🛡 <b>کلودفلر:</b> {_smart_escape_html(report.get('cf_status') or '-')}",
        f"🤖 <b>هوش مصنوعی:</b> {_smart_escape_html(report.get('ai_status') or '-')}",
        f"🔎 <b>تحلیل تصاویر:</b> {report.get('cand_count', 0)} کاندید ← {report.get('selected_count', 0)} صفحه اصلی ← <b>{pages_count} دانلودشده</b>",
    ]
    if report.get("vision_status"):
        lines.append(f"👁 <b>بینایی هوش مصنوعی:</b> {_smart_escape_html(report['vision_status'])}")
    if report.get("vision_scrambled"):
        lines.append("⚠️ <b>هشدار بصری:</b> تصاویر احتمالاً پازلی/درهم‌ریخته (DRM) هستند.")
    if report.get("dl_method"):
        lines.append(f"📥 <b>روش دریافت:</b> {_smart_escape_html(report['dl_method'])}")
    if report.get("elapsed"):
        lines.append(f"⏱ <b>زمان:</b> {report['elapsed']} ثانیه")
    if report.get("debug"):
        lines.append(f"📊 <b>جزئیات:</b> <code>{_smart_escape_html(report['debug'])}</code>")
    if report.get("note_fa"):
        lines.append(f"\n💬 <b>توضیح هوش مصنوعی:</b> {_smart_escape_html(report['note_fa'])}")
    if report.get("vision_summary_fa"):
        lines.append(f"👁‍🗨 <b>گزارش بصری:</b> {_smart_escape_html(report['vision_summary_fa'])}")
    send_message(CHAT_ID, "\n".join(lines), parse_mode="HTML")


def run_smart_download(use_browser):
    if not CHAPTER_URL.startswith("http"):
        delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
        send_message(CHAT_ID, "❌ لینک معتبر نیست.")
        sys.exit(1)

    if not use_browser:
        images, ai_title, ai_chap, report, need_browser = smart_try_fast(CHAPTER_URL)
        if need_browser or not images or len(images) < 2:
            print(f"[smart] fast stage needs browser fallback ({report.get('cf_status')})")
            set_github_output("need_browser", "true")
            return
    else:
        images, ai_title, ai_chap, report = smart_run_browser(CHAPTER_URL)
        expected_sel = int(report.get("selected_count") or 0)
        if not images or not is_download_complete(len(images), expected_sel):
            if images and expected_sel and not report.get("note_fa"):
                report["note_fa"] = f"دانلود تصاویر ناقص بود (فقط {len(images)} از {expected_sel} صفحه دریافت شد)."
            delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
            send_smart_report(CHAPTER_URL, False, len(images or []), report)
            return

    # Gemini Vision post-download inspection (ONLY active in /testdl SMART_MODE)
    if GEMINI_API_KEY and len(images) >= 2:
        t_vis = time.time()
        images, vis_info = ai_vision_inspect_images(CHAPTER_URL, images)
        report["vision_status"] = vis_info.get("status") or ""
        report["vision_scrambled"] = bool(vis_info.get("scrambled"))
        report["vision_summary_fa"] = vis_info.get("summary_fa") or ""
        if report.get("elapsed"):
            report["elapsed"] = round(float(report["elapsed"]) + (time.time() - t_vis), 1)

    guessed_series, guessed_chap = guess_title_from_url(CHAPTER_URL)
    title = SERIES_TITLE or ai_title or guessed_series
    chap = CHAPTER_LABEL or ai_chap or guessed_chap

    deliver_and_cache(
        {},
        CHAPTER_URL,
        "__nocache__",
        title,
        chap,
        images,
        False,
        0,
        STITCH_TARGET_HEIGHT,
    )
    delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
    send_smart_report(CHAPTER_URL, True, len(images), report)
    print(f"[smart] Done! Delivered {len(images)} pages for {title} - {chap}.")


def main():
    use_browser = "--browser" in sys.argv

    if ADMIN_ONLY and str(CHAT_ID) != ADMIN_CHAT_ID:
        send_message(CHAT_ID, "این قابلیت فعلاً فقط برای مدیر فعال است.")
        return

    if SMART_MODE and CHAPTER_URL.startswith("http") and not CHAPTER_RANGE and not STITCH_WIDTH:
        run_smart_download(use_browser)
        return

    if CHAPTER_URL.startswith("tgextract:"):
        job_id = CHAPTER_URL[len("tgextract:"):].strip()
        job = merge_pop_job("_extract_jobs", job_id)
        if not isinstance(job, dict) or not job.get("files"):
            delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
            send_message(CHAT_ID, "❌ لیست فایل‌ها پیدا نشد یا منقضی شده است. لطفاً دوباره امتحان کن.")
            sys.exit(1)

        items = list(job["files"])[:10]
        failed = []
        delivered = 0

        for idx, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            fid = (item.get("file_id") or "").strip()
            orig_name = (item.get("file_name") or f"file_{idx}").strip()
            if not fid:
                failed.append(f"{orig_name} (شناسه نامعتبر)")
                continue

            raw_bytes, dl_err = fetch_raw_file_from_telegram(fid)
            if dl_err or not raw_bytes:
                failed.append(f"{orig_name} ({dl_err or 'خطا در دانلود'})")
                continue

            low_name = orig_name.lower()
            is_pdf = low_name.endswith(".pdf") or raw_bytes[:5] == b"%PDF-"
            is_cbz = low_name.endswith(".cbz") or raw_bytes[:4] in (b"PK\x03\x04", b"PK\x05\x06")

            if is_pdf:
                images, ext_err = extract_pdf_images(raw_bytes)
            elif is_cbz:
                images, ext_err = extract_cbz_images(raw_bytes)
            else:
                failed.append(f"{orig_name} (فرمت پشتیبانی نمی‌شود)")
                continue

            if ext_err:
                failed.append(f"{orig_name} ({ext_err})")
                continue
            if not images:
                failed.append(f"{orig_name} (تصویری داخل فایل پیدا نشد)")
                continue

            base_name = preserve_base_filename(orig_name, fallback=f"extracted_{idx}")
            with tempfile.TemporaryDirectory() as tmp_dir:
                zip_paths = build_zip_parts(images, base_name, tmp_dir)
                total_parts = len(zip_paths)
                for p_idx, zpath in enumerate(zip_paths, start=1):
                    part_note = f" (پارت {p_idx} از {total_parts})" if total_parts > 1 else ""
                    caption = f"📂 {base_name}{part_note}\n🖼 {len(images)} تصویر استخراج‌شده"
                    send_document(CHAT_ID, zpath, caption, reply_markup=None)
            delivered += 1
            time.sleep(0.4)

        delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
        if failed:
            send_message(CHAT_ID, "⚠️ این فایل‌ها استخراج نشدند:\n• " + "\n• ".join(failed))
        print(f"Done! Extracted {delivered}/{len(items)} files.")
        return

    is_stitch, is_single_jpg, target_width, target_height = parse_stitch_spec(STITCH_WIDTH)

    if is_single_jpg and CHAPTER_URL.startswith("tggallery:"):
        job_id = CHAPTER_URL[len("tggallery:"):].strip()
        job = merge_pop_job("_gallery_jobs", job_id)
        if not isinstance(job, dict) or not job.get("file_ids"):
            delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
            send_message(CHAT_ID, "❌ لیست تصاویر پیدا نشد یا منقضی شده است. لطفاً دوباره امتحان کن.")
            sys.exit(1)

        file_ids = list(job["file_ids"])[:10]
        images = fetch_single_images_from_telegram(file_ids)
        if not images or len(images) < 2:
            delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
            send_message(CHAT_ID, "❌ دانلود تصاویر ناموفق بود (مطمئن شو حجم هر تصویر زیر ۲۰ مگابایت است).")
            sys.exit(1)

        jpg_bytes, final_w, final_h = stitch_images_single_jpg(images)
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_path = Path(tmp_dir) / "stitched_image.jpg"
            out_path.write_bytes(jpg_bytes)
            caption = (
                f"🖼 تصویر چسبیده (۱ واحد)\n"
                f"📐 ابعاد: {final_w}×{final_h}px • {len(images)} تصویر"
            )
            send_document(CHAT_ID, out_path, caption, mime_type="image/jpeg")

        delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
        print(f"Done! Delivered single stitched JPG ({final_w}x{final_h}).")
        return

    if CHAPTER_RANGE:
        run_batch(use_browser, is_stitch, target_width, target_height)
        return

    if not CHAPTER_URL and not is_stitch:
        print("CHAPTER_URL is empty.")
        sys.exit(1)

    cache_key = CACHE_KEY or normalize_cache_key(CHAPTER_URL)
    skip_cache = (cache_key == "__nocache__")
    downloads = {} if skip_cache else load_downloads()

    if not skip_cache:
        cached = downloads.get(cache_key)
        if isinstance(cached, dict) and cached.get("status") == "done" and cached.get("file_ids"):
            if send_cached_entry(cached, is_stitch):
                delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
            else:
                delete_status_messages_on_error(CHAT_ID, CLEANUP_MSG_IDS, is_stitch=is_stitch)
                send_message(CHAT_ID, "❌ ارسال فایل از کش تلگرام ناموفق بود. لطفاً دوباره امتحان کن.")
            return

    images = None

    if is_stitch and SOURCE_CACHE_KEY and not skip_cache:
        src_entry = downloads.get(SOURCE_CACHE_KEY)
        if isinstance(src_entry, dict) and src_entry.get("file_ids"):
            print(f"[stitch] trying Telegram ZIP from {SOURCE_CACHE_KEY}...")
            images = fetch_images_from_telegram(src_entry["file_ids"])
            if images:
                print(f"[stitch] loaded {len(images)} images directly from Telegram.")

    if is_stitch and not images and CHAPTER_URL.startswith("tgfile:"):
        direct_fid = CHAPTER_URL[len("tgfile:"):].strip()
        if direct_fid:
            print("[stitch] trying direct Telegram file_id...")
            images = fetch_images_from_telegram([direct_fid])

    if not images:
        if not CHAPTER_URL.startswith("http"):
            if not skip_cache:
                merge_delete_download_key(cache_key, only_if_pending=True)
            delete_status_messages_on_error(CHAT_ID, CLEANUP_MSG_IDS, is_stitch=is_stitch)
            if CHAPTER_URL.startswith("tgfile:"):
                send_message(CHAT_ID, "❌ خواندن یا دانلود فایل زیپ ناموفق بود (ممکن است حجم فایل بالای ۲۰ مگابایت باشد، خراب/رمزگذاری شده باشد یا کمتر از ۲ تصویر داشته باشد).")
            else:
                send_message(CHAT_ID, "❌ فایل اصلی بالای ۲۰ مگابایت است و لینک چپتر در کش ثبت نشده. لطفاً یک‌بار دیگر «دانلود چپتر» را بزن.")
            sys.exit(1)

        if not use_browser and (is_browser_required_url(CHAPTER_URL) or is_comix_ai_url(CHAPTER_URL)):
            if is_comix_ai_url(CHAPTER_URL):
                print("[comix-ai] routing Comix download to AI browser engine for all users.")
            else:
                print("Site requires browser rendering; triggering browser fallback.")
            set_github_output("need_browser", "true")
            return

        html = ""
        cookies = None
        img_urls = []
        browser_images = []
        expected_count = 0

        if use_browser and is_comix_ai_url(CHAPTER_URL):
            print("[comix-mihon] trying Mihon-style Camoufox key + API + no-Referer/altHosts...")
            try:
                mihon_images, mihon_expected = fetch_comix_via_camoufox_api(CHAPTER_URL)
                if mihon_images and is_download_complete(len(mihon_images), mihon_expected):
                    browser_images = merge_indexed_images(mihon_images)
                    expected_count = mihon_expected
            except Exception as e:
                print(f"[comix-mihon] API flow failed ({e}); falling back to AI browser...")
            if len(browser_images) < 2:
                print("[comix-ai] falling back to AI browser downloader (available for all users)...")
                smart_images, _, _, smart_report = smart_run_browser(CHAPTER_URL)
                if GEMINI_API_KEY and len(smart_images) >= 2:
                    smart_images, _ = ai_vision_inspect_images(CHAPTER_URL, smart_images)
                browser_images = merge_indexed_images(smart_images)
                expected_count = int(smart_report.get("selected_count") or len(browser_images))
        elif use_browser and is_mangafire_url(CHAPTER_URL):
            print("[mangafire-v2] trying Mihon VRF + AES-GCM API v2 downloader...")
            try:
                mf_images, mf_expected = fetch_mangafire_via_v2_api(CHAPTER_URL)
                if mf_images and is_download_complete(len(mf_images), mf_expected):
                    browser_images = merge_indexed_images(mf_images)
                    expected_count = mf_expected
            except Exception as e:
                print(f"[mangafire-v2] API v2 flow failed ({e}); falling back to browser renderer...")
            if len(browser_images) < 2:
                html, img_urls, cookies, browser_images = fetch_browser_data(CHAPTER_URL)
        elif use_browser:
            html, img_urls, cookies, browser_images = fetch_browser_data(CHAPTER_URL)
        else:
            api_urls, api_locked = fetch_api_images(CHAPTER_URL)
            if api_locked:
                if not skip_cache:
                    merge_delete_download_key(cache_key, only_if_pending=True)
                delete_status_messages_on_error(CHAT_ID, CLEANUP_MSG_IDS, is_stitch=is_stitch)
                send_message(CHAT_ID, "🔒 این چپتر قفل یا پولی است و نیاز به اشتراک یا سکه دارد.")
                sys.exit(1)
            if len(api_urls) >= 2:
                img_urls = api_urls
            else:
                html = fetch_html_fast(CHAPTER_URL) or ""
                if html:
                    img_urls = extract_best_fast_images(html, CHAPTER_URL)

        if len(img_urls) < 2 and len(browser_images) < 2:
            if not use_browser:
                print("Fast method did not find enough images; triggering browser fallback.")
                set_github_output("need_browser", "true")
                return
            if is_paywall_page(html, CHAPTER_URL, 0):
                if not skip_cache:
                    merge_delete_download_key(cache_key, only_if_pending=True)
                delete_status_messages_on_error(CHAT_ID, CLEANUP_MSG_IDS, is_stitch=is_stitch)
                send_message(CHAT_ID, "🔒 این چپتر قفل یا پولی است و نیاز به اشتراک یا سکه دارد.")
                sys.exit(1)
            if not is_browser_required_url(CHAPTER_URL):
                print("[fallback] escalating standard download to smart_run_browser...")
                try:
                    smart_images, _, _, smart_report = smart_run_browser(CHAPTER_URL)
                    if len(smart_images) >= 2:
                        browser_images = merge_indexed_images(smart_images)
                        expected_count = int(smart_report.get("selected_count") or len(browser_images))
                except Exception as e:
                    print(f"[fallback] smart_run_browser failed: {e}")

        if len(img_urls) < 2 and len(browser_images) < 2:
            if not skip_cache:
                merge_delete_download_key(cache_key, only_if_pending=True)
            delete_status_messages_on_error(CHAT_ID, CLEANUP_MSG_IDS, is_stitch=is_stitch)
            send_message(CHAT_ID, "❌ نتوانستم صفحات این چپتر را استخراج کنم.")
            sys.exit(1)

        if not expected_count:
            expected_count = len(img_urls) if len(img_urls) >= 2 else len(browser_images)

        if len(img_urls) >= 2:
            print(f"Found {len(img_urls)} chapter pages (browser pre-collected {len(browser_images)}).")
            if len(browser_images) >= len(img_urls):
                images = merge_indexed_images(browser_images)
            elif browser_images:
                images = download_missing_images(img_urls, browser_images, CHAPTER_URL, cookies=cookies)
            else:
                images = download_all_images(img_urls, CHAPTER_URL, cookies=cookies)
        else:
            images = merge_indexed_images(browser_images)

        if not is_download_complete(len(images), expected_count) and use_browser and not is_browser_required_url(CHAPTER_URL):
            if not is_paywall_page(html, CHAPTER_URL, len(images)):
                print(f"[fallback] incomplete ({len(images)}/{expected_count}); retrying with smart_run_browser...")
                try:
                    smart_images, _, _, smart_report = smart_run_browser(CHAPTER_URL)
                    if len(smart_images) > len(images):
                        images = merge_indexed_images(smart_images)
                        sel_cnt = int(smart_report.get("selected_count") or len(images))
                        expected_count = sel_cnt if sel_cnt >= 2 else len(images)
                except Exception as e:
                    print(f"[fallback] smart_run_browser failed: {e}")

        if not is_download_complete(len(images), expected_count):
            if not use_browser:
                print(f"Fast image download incomplete ({len(images)}/{expected_count}); triggering browser fallback.")
                set_github_output("need_browser", "true")
                return
            if not skip_cache:
                merge_delete_download_key(cache_key, only_if_pending=True)
            delete_status_messages_on_error(CHAT_ID, CLEANUP_MSG_IDS, is_stitch=is_stitch)
            if is_paywall_page(html, CHAPTER_URL, len(images)):
                send_message(CHAT_ID, "🔒 این چپتر قفل یا پولی است و نیاز به اشتراک یا سکه دارد.")
            elif len(images) >= 2 and expected_count > len(images):
                send_message(CHAT_ID, f"❌ دانلود تصاویر چپتر ناقص بود (فقط {len(images)} از {expected_count} صفحه دریافت شد).")
            else:
                send_message(CHAT_ID, "❌ دانلود تصاویر چپتر ناموفق بود.")
            sys.exit(1)

    guessed_series, guessed_chap = guess_title_from_url(CHAPTER_URL) if CHAPTER_URL.startswith("http") else ("Manga", "")
    title = SERIES_TITLE or guessed_series
    chap = CHAPTER_LABEL or guessed_chap

    deliver_and_cache(
        downloads, CHAPTER_URL, cache_key, title, chap, images, is_stitch, target_width, target_height,
        expected_count=locals().get("expected_count", 0),
    )
    delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
    print(f"Done! Delivered {title} - {chap}.")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        print(f"[fatal] unhandled error: {exc}")
        try:
            ck = CACHE_KEY or (normalize_cache_key(CHAPTER_URL) if CHAPTER_URL.startswith("http") else "")
            if ck and ck != "__nocache__":
                merge_delete_download_key(ck, only_if_pending=True)
        except Exception:
            pass
        try:
            delete_status_messages_on_error(CHAT_ID, CLEANUP_MSG_IDS, is_stitch=bool(STITCH_WIDTH))
            send_message(CHAT_ID, f"❌ خطای غیرمنتظره هنگام پردازش: {str(exc)[:140]}")
        except Exception:
            pass
        raise
