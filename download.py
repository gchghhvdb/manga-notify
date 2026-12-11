import io
import os
import re
import sys
import json
import math
import time
import base64
import hashlib
import zipfile
import tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse, urljoin, parse_qs, quote

import requests
from PIL import Image
from bs4 import BeautifulSoup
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

ADMIN_ONLY = False

DOWNLOADS_FILE = "downloads.json"
MAX_ZIP_BYTES = 45 * 1024 * 1024
MAX_SINGLE_JPG_BYTES = 48 * 1024 * 1024
MAX_JPEG_DIM = 65000
MAX_CACHE_ENTRIES = 2000
STITCH_TARGET_HEIGHT = 10000
STITCH_JPEG_QUALITY = 92

GLOBAL_SEARCH_TARGETS = [
    ("Asura", "https://asurascans.com/comics", "https://asurascans.com"),
    ("Omega", "https://omegascans.org", "https://omegascans.org"),
    ("Vortex", "https://vortexscans.org", "https://vortexscans.org"),
    ("Temple", "https://templecomic.com", "https://templecomic.com"),
    ("RawKuma", "https://rawkuma.net", "https://rawkuma.net"),
    ("Aster", "https://asterscans.com", "https://asterscans.com"),
    ("KingOfShojo", "https://kingofshojo.com", "https://kingofshojo.com"),
    ("GomuRaw", "https://gomuraw.space", "https://gomuraw.space"),
]

NOISE_TITLES_RE = re.compile(
    r"^(?:next|prev|previous|back|home|menu|login|register|page\s*\d*|چپتر\s*بعدی|بعدی|قبلی)$",
    re.I,
)

GSEARCH_PAID_RE = re.compile(
    r"(?<![a-z])(?:lock(?:ed)?|coins?|premium|paywall|early[\s_-]*access|"
    r"vip|paid|asura\+|asuraplus)(?![a-z])"
    r"|data-price\s*=\s*[\"'][1-9]"
    r"|lucide-lock|fa-lock|bi-lock|icon-lock|ti-lock"
    r"|\U0001F512|\U0001F510|\U0001FA99|\U0001F4B0|\U0001F48E|\U0001F451",
    re.I,
)

GSEARCH_OPEN_RE = re.compile(r"[\w-]*(?:unlock(?:ed)?|lock[\w-]*open)[\w-]*", re.I)
GSEARCH_HREF_RE = re.compile(r'\bhref\s*=\s*["\'][^"\']*["\']', re.I)
GSEARCH_STATUS_WORDS = (
    "Ongoing",
    "Completed",
    "Hiatus",
    "Dropped",
    "Season End",
    "Coming Soon",
    "Cancelled",
    "Canceled",
)
GSEARCH_STATUS_RE = re.compile(
    r"\b(" + "|".join(re.escape(w) for w in GSEARCH_STATUS_WORDS) + r")\b",
    re.I,
)

GIST_API = f"https://api.github.com/gists/{GIST_ID}"
GIST_HEADERS = {
    "Authorization": f"token {GIST_TOKEN}",
    "Accept": "application/vnd.github+json",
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
    r"(?:logo|avatar|icon|favicon|discord|patreon|ko-?fi|paypal|"
    r"banner|thumb|thumbnail|spinner|loading|placeholder|badge|"
    r"emoji|widget|/ads?/|/ads?\.|/_next/static/|blank\.|pixel\.|"
    r"\.svg(?:\?|$)|\.gif(?:\?|$))",
    re.I,
)

COVER_BAD_RE = re.compile(
    r"(?:logo|avatar|icon|favicon|discord|patreon|ko-?fi|paypal|"
    r"spinner|loading|placeholder|badge|emoji|widget|/ads?/|/ads?\.|"
    r"/_next/static/|blank\.|pixel\.|\.svg(?:\?|$)|\.gif(?:\?|$))",
    re.I,
)

IMG_EXT_RE = re.compile(r"\.(?:webp|jpe?g|png|avif)(?:\?|$)", re.I)

READER_SELECTORS = [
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

CHAPTER_LINK_RE = re.compile(
    r"(?:chapter|chap|ch|episode|ep)[\s\-_.:#/]*(\d{1,5}(?:\.\d+)?)",
    re.I,
)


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
    )


def is_browser_required_url(url):
    try:
        host = urlparse(url).netloc.lower()
        return "mangafire" in host
    except Exception:
        return False


def set_github_output(name, value):
    out_path = os.environ.get("GITHUB_OUTPUT")
    if out_path:
        with open(out_path, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def normalize_cache_key(url):
    p = urlparse(url.strip())
    base = f"{p.netloc.lower()}{p.path.rstrip('/')}"
    if "naver.com" in p.netloc.lower() and p.query:
        qs = parse_qs(p.query)
        tid = (qs.get("titleId") or [""])[0]
        no = (qs.get("no") or [""])[0]
        if tid or no:
            return f"{base}?titleId={tid}&no={no}"
    return base


def build_chapter_url(base_url, ch_num):
    clean_num = str(ch_num).strip()
    if "rawkuma" in base_url.lower():
        return None
    if "naver.com" in base_url.lower() and re.search(r"([?&]no=)(\d+)", base_url, re.I):
        return re.sub(
            r"([?&]no=)(\d+)",
            lambda m: f"{m.group(1)}{clean_num}",
            base_url,
            count=1,
            flags=re.I,
        )
    if re.search(r"(chapter|ch|ep)([-_/])(\d+(?:[.-]\d+)?)", base_url, re.I):
        return re.sub(
            r"(chapter|ch|ep)([-_/])(\d+(?:[.-]\d+)?)",
            lambda m: f"{m.group(1)}{m.group(2)}{clean_num}",
            base_url,
            count=1,
            flags=re.I,
        )
    if re.search(r"/(\d+(?:[.-]\d+)?)(/?)(?=$|[?#])", base_url):
        return re.sub(
            r"/(\d+(?:[.-]\d+)?)(/?)(?=$|[?#])",
            lambda m: f"/{clean_num}{m.group(2)}",
            base_url,
            count=1,
        )
    return None


def natural_sort_key(text):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text)]


def load_downloads():
    r = requests.get(GIST_API, headers=GIST_HEADERS, timeout=30)
    r.raise_for_status()
    files = r.json().get("files", {})
    if DOWNLOADS_FILE not in files:
        return {}
    try:
        return json.loads(files[DOWNLOADS_FILE]["content"])
    except Exception:
        return {}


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


def send_message(chat_id, text, reply_markup=None):
    payload = {"chat_id": str(chat_id), "text": text, "disable_web_page_preview": True}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    requests.post(f"{TG_BASE}/sendMessage", json=payload, timeout=30)


def send_photo_bytes(chat_id, img_bytes, caption, reply_markup=None):
    form_data = {
        "chat_id": str(chat_id),
        "caption": (caption or "")[:1020],
    }
    if reply_markup:
        form_data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
    try:
        r = requests.post(
            f"{TG_BASE}/sendPhoto",
            data=form_data,
            files={"photo": ("cover.jpg", img_bytes, "image/jpeg")},
            timeout=60,
        )
        data = r.json()
        if not data.get("ok"):
            print(f"[photo] sendPhoto failed: {data.get('description')}")
            return False
        return True
    except Exception as e:
        print(f"[photo] sendPhoto error: {e}")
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
        payload["caption"] = caption
    if reply_markup:
        payload["reply_markup"] = reply_markup
    requests.post(f"{TG_BASE}/sendDocument", json=payload, timeout=30)


def send_document(chat_id, file_path, caption, reply_markup=None, mime_type="application/zip"):
    form_data = {"chat_id": str(chat_id), "caption": caption}
    if reply_markup:
        form_data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
    with open(file_path, "rb") as f:
        r = requests.post(
            f"{TG_BASE}/sendDocument",
            data=form_data,
            files={"document": (file_path.name, f, mime_type)},
            timeout=180,
        )
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegram sendDocument failed: {data.get('description')}")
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


def _search_tokens(query):
    clean = re.sub(r"[^\w\s]+", " ", (query or "").lower(), flags=re.U)
    return [t for t in clean.split() if len(t) >= 2]


def _matches_query(title, url, query):
    q_low = (query or "").lower().strip()
    if not q_low:
        return False
    t_low = (title or "").lower().strip()
    u_low = (url or "").lower()
    if q_low in t_low:
        return True
    tokens = _search_tokens(q_low)
    if not tokens:
        return q_low in u_low
    return all(tok in t_low or tok in u_low for tok in tokens)


def _is_series_candidate_url(url, origin):
    try:
        p = urlparse(url)
        if p.scheme not in ("http", "https"):
            return False
        if urlparse(origin).netloc.lower() not in p.netloc.lower():
            return False
        path_low = p.path.lower()
        if any(
            x in path_low
            for x in (
                "/chapter", "/chap-", "/ch-", "/ep-", "/episode",
                "/login", "/register", "/dmca", "/privacy", "/terms",
                "/contact", "/bookmark", "/search", "/page/", "/tag/",
                "/genre/", "/genres/", "/author/", "/artist/", "/feed",
                "?page=", "&page=", "/next", "/prev",
            )
        ):
            return False
        if re.search(r"-(?:chapter|chap|ch|ep)-\d+", path_low):
            return False
        segs = [s for s in p.path.split("/") if s]
        if not segs:
            return False
        last_seg = segs[-1].lower()
        if last_seg.isdigit() or last_seg in ("next", "prev", "previous"):
            return False
        return True
    except Exception:
        return False


def _clean_candidate_title(raw_title):
    t = re.sub(r"\s+", " ", (raw_title or "")).strip()
    t = re.sub(r"\s*[-|–—]\s*(?:chapter|chap|ch|ep)\.?\s*\d+.*$", "", t, flags=re.I).strip()
    if len(t) < 2 or t.isdigit() or NOISE_TITLES_RE.match(t):
        return ""
    return t[:90]


def _extract_search_matches_from_html(html, origin, query):
    soup = BeautifulSoup(html, "html.parser")
    found = []
    seen = set()

    for a in soup.find_all("a"):
        href = (a.get("href") or "").strip()
        if not href or href.startswith("#") or href.lower().startswith("javascript:"):
            continue
        full_url = urljoin(origin + "/", href)
        if not _is_series_candidate_url(full_url, origin):
            continue

        title_cand = (
            a.get("title")
            or a.get("data-title")
            or a.get("aria-label")
            or ""
        ).strip()
        if not title_cand:
            img = a.find("img")
            if img:
                title_cand = (img.get("alt") or img.get("title") or "").strip()
        if not title_cand:
            title_cand = a.get_text(" ", strip=True)

        title_clean = _clean_candidate_title(title_cand)
        if not title_clean:
            continue

        if _matches_query(title_clean, full_url, query):
            norm_u = full_url.rstrip("/").lower()
            if norm_u not in seen:
                seen.add(norm_u)
                found.append({"title": title_clean, "url": full_url})
                if len(found) >= 5:
                    break

    return found


def _search_single_site(site_label, base_url, origin, query):
    session = creq.Session(impersonate="chrome124")
    q_enc = quote(query)
    search_urls = [
        f"{origin}/?s={q_enc}",
        f"{base_url.rstrip('/')}/?s={q_enc}",
        f"{origin}/series?search={q_enc}",
        f"{origin}/comics?search={q_enc}",
        f"{origin}/manga?search={q_enc}",
        f"{base_url.rstrip('/')}/?search={q_enc}",
        f"{origin}/?q={q_enc}",
    ]
    seen_req = set()
    for s_url in search_urls:
        if s_url in seen_req:
            continue
        seen_req.add(s_url)
        try:
            r = session.get(
                s_url,
                headers={**PAGE_HEADERS, "Referer": origin + "/"},
                timeout=18,
            )
            if r.status_code != 200 or not r.text:
                continue
            matches = _extract_search_matches_from_html(r.text, origin, query)
            if matches:
                return [
                    {"site": site_label, "title": m["title"], "url": m["url"]}
                    for m in matches[:4]
                ]
        except Exception:
            continue
    return []


def run_global_search_job(job_id):
    dl_data = load_downloads()
    jobs = dl_data.get("_gsearch_jobs") or {}
    job = jobs.get(job_id)
    if not isinstance(job, dict) or not (job.get("query") or "").strip():
        delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
        send_message(CHAT_ID, "❌ درخواست جستجو پیدا نشد یا منقضی شده است.")
        sys.exit(1)

    query = job["query"].strip()
    del jobs[job_id]
    dl_data["_gsearch_jobs"] = jobs
    try:
        save_downloads(dl_data)
    except Exception as e:
        print(f"[gsearch] cleanup warning: {e}")

    all_hits = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [
            pool.submit(_search_single_site, label, b_url, orig, query)
            for label, b_url, orig in GLOBAL_SEARCH_TARGETS
        ]
        for fut in as_completed(futures):
            try:
                res_list = fut.result()
                if res_list:
                    all_hits.extend(res_list)
            except Exception as e:
                print(f"[gsearch] worker err: {e}")

    delete_messages(CHAT_ID, CLEANUP_MSG_IDS)

    if not all_hits:
        send_message(
            CHAT_ID,
            f"❌ نتیجه‌ای برای «{query}» در سایت‌های پشتیبانی‌شده پیدا نشد."
        )
        return

    shown = all_hits[:12]
    results_store = dl_data.get("_gsearch_results")
    if not isinstance(results_store, dict):
        results_store = {}

    now_ts = int(time.time())
    for k in [k for k, v in results_store.items() if not isinstance(v, dict) or (now_ts - v.get("updated_at", 0)) > 3600]:
        del results_store[k]

    kb = []
    for item in shown:
        pick_id = hashlib.md5(f"{item['site']}|{item['url']}|{now_ts}".encode()).hexdigest()[:10]
        results_store[pick_id] = {
            "site": item["site"],
            "title": item["title"],
            "url": item["url"],
            "updated_at": now_ts,
        }
        btn_txt = f"{item['site']} • {item['title']}"
        if len(btn_txt) > 58:
            btn_txt = btn_txt[:57] + "…"
        kb.append([{"text": btn_txt, "callback_data": f"gsel:{pick_id}"}])

    dl_data["_gsearch_results"] = results_store
    try:
        save_downloads(dl_data)
    except Exception as e:
        print(f"[gsearch] save results warning: {e}")

    send_message(
        CHAT_ID,
        f"🌐 نتایج جستجوی سراسری برای «{query}» ({len(shown)} مورد):\nروی کار مورد نظرت بزن تا مشخصات و آخرین چپتر رایگانش دریافت شود:",
        reply_markup={"inline_keyboard": kb},
    )


def _fmt_ch_num(val):
    try:
        f = float(val)
        if f.is_integer():
            return str(int(f))
        return f"{f:g}"
    except Exception:
        return str(val)


def _has_lock_svg(el):
    for svg in el.find_all("svg"):
        s_html = str(svg).lower()
        if "unlock" in s_html:
            continue
        if "lock" in s_html:
            return True
        if "<rect" in s_html and re.search(
            r"m7\s*11v7|v7a5\s*5|a5\s*5\s*0\s*0\s*1\s*10|m8\s*11v7|a4\s*4\s*0\s*0\s*1\s*8",
            s_html,
        ):
            return True
        if re.search(
            r"m12\s*15v2|m16\.5\s*10\.5v6\.75|m18\s*8h-1v-2|m12\s*1a5\s*5|m144\s*144v48|m80\s*192v-48",
            s_html,
        ):
            return True
        parent_cls = " ".join(svg.parent.get("class") or []).lower() if svg.parent else ""
        combined = s_html + " " + parent_cls
        if (
            not re.search(r"star|flame|fire|sparkle|eye|clock|calendar", combined)
            and re.search(
                r"(?:text|stroke|fill|bg)-(?:yellow|amber|gold)-|#(?:eab308|f59e0b|fbbf24|d97706|facc15)",
                combined,
            )
        ):
            return True
    return False


def _extract_json_locked_chapters(html):
    locked = set()
    unescaped = html.replace('\\"', '"').replace("\\/", "/")
    paid_flag_re = re.compile(
        r'"(?:is_locked|locked|is_premium|premium|early_access|is_paid|is_early_access)"\s*:\s*true'
        r'|"(?:price|coins?|coin_cost|unlock_price)"\s*:\s*[1-9]\d*',
        re.I,
    )
    num_field_re = re.compile(
        r'"(?:chapter_number|number|chap_num|index)"\s*:\s*"?(\d{1,5}(?:\.\d+)?)"?'
        r'|"(?:name|title|slug)"\s*:\s*"[^"]*(?:chapter|chap|ch|ep)[\s\-_]*(\d{1,5}(?:\.\d+)?)"',
        re.I,
    )
    for m in re.finditer(r"\{[^{}]{10,1200}\}", unescaped):
        chunk = m.group(0)
        if not paid_flag_re.search(chunk):
            continue
        nm = num_field_re.search(chunk)
        if nm:
            raw_num = nm.group(1) or nm.group(2)
            try:
                locked.add(float(raw_num))
            except Exception:
                pass
    return locked


def _parse_gsearch_chapters_from_html(html, series_url):
    soup = BeautifulSoup(html, "html.parser")
    slug = urlparse(series_url).path.rstrip("/").split("/")[-1].lower()
    json_locked = _extract_json_locked_chapters(html)

    # num_val -> {"num_str": str, "url": str, "paid": bool}
    by_num = {}

    for a in soup.find_all("a"):
        href = (a.get("href") or "").strip()
        txt = a.get_text(" ", strip=True)
        txt_low = txt.lower()

        # Skip generic hero buttons like "First Chapter" / "Latest Chapter"
        if txt_low in ("first chapter", "latest chapter", "read first", "read last", "start reading"):
            continue

        full = urljoin(series_url, href) if href and not href.startswith("#") and not href.lower().startswith("javascript:") else ""
        m = CHAPTER_LINK_RE.search(txt) or (CHAPTER_LINK_RE.search(full) if full else None)
        if not m:
            continue

        if full and slug and len(slug) >= 4:
            low_full = full.lower()
            if slug not in low_full and "chapter" not in low_full and "/ch" not in low_full:
                continue

        num_str = m.group(1)
        try:
            num_val = float(num_str)
        except Exception:
            continue

        row_el = a
        if a.parent and a.parent.name in ("li", "div", "article", "tr"):
            if len(a.parent.find_all("a", href=True)) <= 2:
                row_el = a.parent

        row_html_clean = GSEARCH_OPEN_RE.sub(" ", GSEARCH_HREF_RE.sub("", str(row_el)))
        is_paid = (
            num_val in json_locked
            or bool(GSEARCH_PAID_RE.search(row_html_clean))
            or _has_lock_svg(row_el)
            or not full
            or any(x in full.lower() for x in ("/login", "/subscribe", "/premium"))
        )

        prev = by_num.get(num_val)
        if prev:
            prev["paid"] = prev["paid"] or is_paid
            if not prev["url"] and full:
                prev["url"] = full
        else:
            by_num[num_val] = {
                "num_val": num_val,
                "num_str": _fmt_ch_num(num_val),
                "url": full,
                "paid": is_paid,
            }

    return list(by_num.values())


def _extract_cover_candidates(soup, base_url, title=""):
    cands = []

    def add_url(raw):
        raw = (raw or "").strip()
        if not raw or raw.startswith("data:"):
            return
        full = urljoin(base_url, raw)
        if full.startswith("http") and not COVER_BAD_RE.search(full):
            if full not in cands:
                cands.append(full)

    cover_selectors = [
        ".summary_image img",
        ".thumb img",
        ".series-thumb img",
        ".comic-cover img",
        ".post-thumb img",
        "img.wp-post-image",
        'img[alt*="poster" i]',
        'img[alt*="cover" i]',
        'img[class*="cover" i]',
        'img[class*="poster" i]',
    ]
    for sel in cover_selectors:
        for img in soup.select(sel):
            for attr in ("data-src", "data-lazy-src", "data-original", "src"):
                val = img.get(attr)
                if val:
                    add_url(val)
                    break

    title_words = [w for w in re.split(r"\W+", (title or "").lower()) if len(w) >= 4][:3]
    if title_words:
        for img in soup.find_all("img"):
            alt = (img.get("alt") or "").lower()
            if any(w in alt for w in title_words):
                for attr in ("data-src", "data-lazy-src", "data-original", "src"):
                    val = img.get(attr)
                    if val:
                        add_url(val)
                        break

    for prop in ("og:image", "twitter:image"):
        meta = soup.find("meta", attrs={"property": prop}) or soup.find("meta", attrs={"name": prop})
        if meta and meta.get("content"):
            add_url(meta.get("content"))

    return cands[:6]


def _download_cover_jpeg(cover_urls, referer, cookies=None):
    if not cover_urls:
        return None
    session = creq.Session(impersonate="chrome124")
    if cookies:
        session.cookies.update(cookies)
    parsed = urlparse(referer)
    headers = {
        "Referer": referer,
        "Origin": f"{parsed.scheme}://{parsed.netloc}",
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    for img_url in cover_urls:
        try:
            r = session.get(img_url, headers=headers, timeout=20)
            if r.status_code != 200 or len(r.content) < 3000:
                continue
            if r.content[:20].lstrip().lower().startswith((b"<!doctype", b"<html")):
                continue
            im = Image.open(io.BytesIO(r.content))
            w, h = im.size
            if w < 100 or h < 100:
                im.close()
                continue
            if im.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", im.size, (255, 255, 255))
                if im.mode == "P":
                    im = im.convert("RGBA")
                bg.paste(im, mask=im.split()[-1] if im.mode in ("RGBA", "LA") else None)
                im = bg
            elif im.mode != "RGB":
                im = im.convert("RGB")
            if max(im.size) > 1600:
                im.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=90, optimize=True)
            im.close()
            return buf.getvalue()
        except Exception:
            continue
    return None


def _extract_series_meta_info(soup, html):
    rating = ""
    status = ""
    unescaped = html.replace('\\"', '"')

    # Rating extraction
    for pat in (
        r'"ratingValue"\s*:\s*"?(\d(?:\.\d{1,2})?|10(?:\.0)?)"?',
        r'"rating"\s*:\s*"?(\d(?:\.\d{1,2})?|10(?:\.0)?)"?',
    ):
        m = re.search(pat, unescaped, re.I)
        if m:
            try:
                val = float(m.group(1))
                if 0.5 <= val <= 10.0:
                    rating = f"{val:g}"
                    break
            except Exception:
                pass

    if not rating:
        for sel in ('[itemprop="ratingValue"]', ".numscore", ".rating-prc .num", ".score"):
            el = soup.select_one(sel)
            if el:
                m = re.search(r"(\d(?:\.\d{1,2})?|10(?:\.0)?)", el.get_text(" ", strip=True))
                if m:
                    try:
                        val = float(m.group(1))
                        if 0.5 <= val <= 10.0:
                            rating = f"{val:g}"
                            break
                    except Exception:
                        pass

    if not rating:
        page_txt = soup.get_text(" ", strip=True)[:5000]
        for pat in (
            r"★\s*(\d(?:\.\d{1,2})?|10(?:\.0)?)\b",
            r"\b(\d\.\d{1,2})\s*(?:/\s*10)?\s*Rating\b",
            r"\bRating\s*[:\-]?\s*(\d(?:\.\d{1,2})?|10(?:\.0)?)\b",
        ):
            m = re.search(pat, page_txt, re.I)
            if m:
                try:
                    val = float(m.group(1))
                    if 0.5 <= val <= 10.0:
                        rating = f"{val:g}"
                        break
                except Exception:
                    pass

    # Status extraction
    m_st = re.search(
        r'"status"\s*:\s*"(' + "|".join(re.escape(w) for w in GSEARCH_STATUS_WORDS) + r')"',
        unescaped,
        re.I,
    )
    if m_st:
        status = m_st.group(1).title()

    if not status:
        page_txt = soup.get_text(" ", strip=True)[:5000]
        m_st2 = re.search(
            r"\bStatus\s*[:\-]?\s*(" + "|".join(re.escape(w) for w in GSEARCH_STATUS_WORDS) + r")\b",
            page_txt,
            re.I,
        )
        if m_st2:
            status = m_st2.group(1).title()

    if not status:
        for sel in (".status", ".imptdt", ".tsinfo .imptdt", ".post-status"):
            for el in soup.select(sel):
                txt = el.get_text(" ", strip=True)
                if "status" in txt.lower() or len(txt) <= 25:
                    m_st3 = GSEARCH_STATUS_RE.search(txt)
                    if m_st3:
                        status = m_st3.group(1).title()
                        break
            if status:
                break

    return rating, status


def _fetch_series_details(series_url, title, use_browser=False):
    html = None
    cookies = None

    if use_browser:
        try:
            from camoufox.sync_api import Camoufox
            with Camoufox(headless=True, geoip=True) as browser:
                page = browser.new_page()
                safe_goto(page, series_url, timeout=60000)
                page.wait_for_timeout(5000)
                html = page.content()
                cookies = {c["name"]: c["value"] for c in page.context.cookies()}
                page.close()
        except Exception as e:
            print(f"[gsearch-pick][browser] error: {e}")
    else:
        session = creq.Session(impersonate="chrome124")
        try:
            r = session.get(
                series_url,
                headers={**PAGE_HEADERS, "Referer": series_url},
                timeout=25,
            )
            if r.status_code == 200 and r.text:
                html = r.text
                cookies = dict(session.cookies)
        except Exception as e:
            print(f"[gsearch-pick][fast] error: {e}")

    if not html:
        return None, True

    head_soup = BeautifulSoup(html[:4000], "html.parser")
    page_title = (head_soup.title.get_text(strip=True) if head_soup.title else "").lower()
    if any(x in page_title for x in ("just a moment", "attention required", "access denied")):
        return None, True

    soup = BeautifulSoup(html, "html.parser")
    chapters = _parse_gsearch_chapters_from_html(html, series_url)

    # Madara AJAX chapters fallback if none found in main HTML
    if not chapters and not use_browser:
        try:
            ajax_headers = {**PAGE_HEADERS, "X-Requested-With": "XMLHttpRequest", "Referer": series_url}
            r_ajax = creq.post(
                series_url.rstrip("/") + "/ajax/chapters/",
                headers=ajax_headers,
                impersonate="chrome124",
                timeout=20,
            )
            if r_ajax.status_code == 200 and r_ajax.text.strip():
                chapters = _parse_gsearch_chapters_from_html(r_ajax.text, series_url)
        except Exception:
            pass

    rating, status = _extract_series_meta_info(soup, html)
    cover_cands = _extract_cover_candidates(soup, series_url, title=title)
    cover_bytes = _download_cover_jpeg(cover_cands, series_url, cookies=cookies)

    free_chs = [c for c in chapters if not c["paid"] and c["url"]]
    paid_chs = [c for c in chapters if c["paid"]]

    return {
        "free_chs": free_chs,
        "paid_chs": paid_chs,
        "all_chs": chapters,
        "rating": rating,
        "status": status,
        "cover_bytes": cover_bytes,
    }, False


def handle_global_search_pick(pick_id, use_browser=False):
    dl_data = load_downloads()
    results_store = dl_data.get("_gsearch_results") or {}
    item = results_store.get(pick_id)

    if not isinstance(item, dict) or not item.get("url"):
        delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
        send_message(CHAT_ID, "❌ این نتیجه منقضی شده است؛ دوباره جستجوی سراسری را بزن.")
        return

    series_url = item["url"]
    title = item.get("title") or "Manga"
    site = item.get("site") or ""

    details, blocked = _fetch_series_details(series_url, title, use_browser=use_browser)
    if blocked and not use_browser:
        print("[gsearch-pick] blocked or failed in fast mode; triggering browser fallback.")
        set_github_output("need_browser", "true")
        return

    delete_messages(CHAT_ID, CLEANUP_MSG_IDS)

    free_chs = (details or {}).get("free_chs") or []
    paid_chs = (details or {}).get("paid_chs") or []
    all_chs = (details or {}).get("all_chs") or []
    rating = (details or {}).get("rating") or ""
    status = (details or {}).get("status") or ""
    cover_bytes = (details or {}).get("cover_bytes")

    if free_chs:
        best_free = max(free_chs, key=lambda x: x["num_val"])
        target_url = best_free["url"]
        chap_label = f"Chapter {best_free['num_str']}"
    elif all_chs:
        with_url = [c for c in all_chs if c["url"]]
        best_any = max(with_url, key=lambda x: x["num_val"]) if with_url else None
        target_url = best_any["url"] if best_any else series_url
        chap_label = f"Chapter {best_any['num_str']}" if best_any else "صفحه کار"
    else:
        target_url = series_url
        chap_label = "صفحه کار"

    site_line = f" ({site})" if site else ""
    lines = [
        f"📚 مشخصات کار{site_line}",
        "",
        title,
        chap_label,
    ]

    info_lines = []
    if free_chs:
        min_f = min(free_chs, key=lambda x: x["num_val"])["num_str"]
        max_f = max(free_chs, key=lambda x: x["num_val"])["num_str"]
        if min_f == max_f:
            info_lines.append(f"🆓 رایگان: چپتر {max_f}")
        else:
            info_lines.append(f"🆓 رایگان: {min_f} تا {max_f}")

    if paid_chs:
        min_p = min(paid_chs, key=lambda x: x["num_val"])["num_str"]
        max_p = max(paid_chs, key=lambda x: x["num_val"])["num_str"]
        if min_p == max_p:
            info_lines.append(f"🔒 پولی: چپتر {max_p}")
        else:
            info_lines.append(f"🔒 پولی: {min_p} تا {max_p}")

    meta_parts = []
    if rating:
        meta_parts.append(f"⭐ امتیاز: {rating}")
    if status:
        meta_parts.append(f"📌 وضعیت: {status}")
    if meta_parts:
        info_lines.append(" | ".join(meta_parts))

    if info_lines:
        lines.append("")
        lines.extend(info_lines)

    card_text = "\n".join(lines)

    rows = [[{"text": "📖 مطالعه", "url": target_url}]]
    low_host = urlparse(target_url).netloc.lower()
    if any(
        s in low_host
        for s in (
            "asura", "omega", "vortex", "templetoons", "templecomic",
            "thunderscans", "rawkuma", "asterscans", "kingofshojo", "gomuraw",
        )
    ):
        if "rawkuma" in low_host:
            rows.append([{"text": "📥 دانلود چپتر", "callback_data": "dl:asura"}])
        else:
            rows.append([
                {"text": "📥 دانلود چپتر", "callback_data": "dl:asura"},
                {"text": "🔍 سرچ چپتر", "callback_data": "search:ch"},
            ])
    else:
        rows.append([{"text": "📩 درخواست آپلود به ادمین", "callback_data": "req:start"}])

    markup = {"inline_keyboard": rows}
    if cover_bytes and send_photo_bytes(CHAT_ID, cover_bytes, card_text, reply_markup=markup):
        return
    send_message(CHAT_ID, card_text, reply_markup=markup)


def guess_title_from_url(url):
    p = urlparse(url)
    if "naver.com" in p.netloc.lower():
        qs = parse_qs(p.query)
        no = (qs.get("no") or [""])[0]
        return "Webtoon", (f"Chapter {no}" if no else "Chapter")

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
                    and not BAD_URL_RE.search(full)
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
            if not BAD_URL_RE.search(u):
                urls.append(u)

    return dedupe_keep_order(urls)


def extract_json_pages(html):
    unescaped = html.replace('\\"', '"').replace("\\/", "/")

    for match in re.finditer(r'"pages"\s*:\s*(\[\s*\{.*?\}\s*\])', unescaped, re.S):
        try:
            arr = json.loads(match.group(1))
        except Exception:
            continue
        if not isinstance(arr, list) or len(arr) < 2:
            continue
        valid = [
            item for item in arr
            if isinstance(item, dict)
            and isinstance(item.get("url"), str)
            and item["url"].startswith("http")
        ]
        if len(valid) >= 2:
            valid.sort(key=lambda x: float(x.get("order", 0)))
            urls = [x["url"] for x in valid if not BAD_URL_RE.search(x["url"])]
            if len(urls) >= 2:
                return dedupe_keep_order(urls)

    for match in re.finditer(r'"(?:pages|images)"\s*:\s*(\[\s*"https?://[^\]]+\])', unescaped, re.S):
        try:
            arr = json.loads(match.group(1))
        except Exception:
            continue
        if isinstance(arr, list) and len(arr) >= 2:
            urls = [u for u in arr if isinstance(u, str) and u.startswith("http") and not BAD_URL_RE.search(u)]
            if len(urls) >= 2:
                return dedupe_keep_order(urls)

    pairs = []
    for m in re.finditer(
        r'\{[^{}]*"order"\s*:\s*(\d+)[^{}]*"url"\s*:\s*"(https?://[^"]+)"[^{}]*\}',
        unescaped,
    ):
        if is_valid_image_url(m.group(2)) and not BAD_URL_RE.search(m.group(2)):
            pairs.append((int(m.group(1)), m.group(2)))
    if not pairs:
        for m in re.finditer(
            r'\{[^{}]*"url"\s*:\s*"(https?://[^"]+)"[^{}]*"order"\s*:\s*(\d+)[^{}]*\}',
            unescaped,
        ):
            if is_valid_image_url(m.group(1)) and not BAD_URL_RE.search(m.group(1)):
                pairs.append((int(m.group(2)), m.group(1)))

    if len(pairs) >= 2:
        pairs.sort(key=lambda x: x[0])
        return dedupe_keep_order([u for _, u in pairs])

    return []


def pick_img_src(img, base_url):
    for attr in ("data-src", "data-lazy-src", "data-original", "data-src-url", "src"):
        raw = (img.get(attr) or "").strip()
        if not raw or raw.startswith("data:"):
            continue
        full = urljoin(base_url, raw)
        if full.startswith("http") and not BAD_URL_RE.search(full):
            return full
    return ""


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
    headers = dict(PAGE_HEADERS)
    if "naver.com" in urlparse(url).netloc.lower():
        headers["Referer"] = "https://m.comic.naver.com/"
    try:
        r = creq.get(url, headers=headers, impersonate="chrome124", timeout=30)
    except Exception as e:
        print(f"[fast] error: {e}")
        return None
    print(f"[fast] status={r.status_code}, len={len(r.text)}")
    if r.status_code != 200:
        return None
    soup = BeautifulSoup(r.text[:4000], "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else "(no title)"
    print(f"[fast] title={title[:80]}")
    return r.text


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


def fetch_hivetoon_in_browser(page, target_urls, captured):
    browser_images = []
    for idx, img_url in enumerate(target_urls, start=1):
        if img_url in captured:
            ctype, body = captured[img_url]
            ext = MIME_EXT.get(ctype) or Path(urlparse(img_url).path).suffix.lower() or ".jpg"
            if ext not in (".jpg", ".jpeg", ".png", ".webp", ".avif"):
                ext = ".jpg"
            browser_images.append((f"{idx:03d}{ext}", body))
    if len(browser_images) >= 2:
        print(f"[browser][hivetoon] captured {len(browser_images)}/{len(target_urls)} directly.")
        return browser_images

    print("[browser][hivetoon] opening storage host directly for Turnstile clearance...")
    safe_goto(page, target_urls[0], timeout=45000)

    cleared = False
    for attempt in range(1, 8):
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

        cookie_names = [c["name"] for c in page.context.cookies()]
        has_cf = "cf_clearance" in cookie_names
        title_low = (state.get("title") or "").lower()
        ctype_low = (state.get("ctype") or "").lower()
        is_challenge = (
            "just a moment" in title_low
            or "attention required" in title_low
            or "security" in title_low
        )

        print(
            f"[browser][hivetoon] attempt {attempt}/7: "
            f"title={state.get('title', '')[:45]} ctype={ctype_low} "
            f"imgLoaded={state.get('imgLoaded')} cf_clearance={has_cf}"
        )

        if ctype_low.startswith("image/") or state.get("imgLoaded") or (has_cf and not is_challenge):
            cleared = True
            break

        clicked = False
        for frame in page.frames:
            f_url = (frame.url or "").lower()
            if "challenges.cloudflare.com" in f_url or "turnstile" in f_url:
                try:
                    el = frame.frame_element()
                    box = el.bounding_box()
                    if box and box["width"] > 10 and box["height"] > 10:
                        cx = box["x"] + min(30.0, box["width"] * 0.2)
                        cy = box["y"] + box["height"] / 2.0
                        page.mouse.move(cx - 25, cy - 10, steps=8)
                        page.mouse.move(cx, cy, steps=12)
                        page.wait_for_timeout(300)
                        page.mouse.click(cx, cy)
                        clicked = True
                        print(f"[browser][hivetoon] clicked turnstile frame at ({int(cx)}, {int(cy)})")
                        break
                except Exception as e:
                    print(f"[browser][hivetoon] frame click err: {str(e)[:60]}")

        if not clicked:
            try:
                box = page.evaluate(
                    """() => {
                        const sels = [
                            'iframe[src*="challenges.cloudflare.com"]',
                            'iframe[src*="turnstile"]',
                            '.cf-turnstile',
                            '#turnstile-wrapper',
                            'input[name="cf-turnstile-response"]',
                        ];
                        for (const s of sels) {
                            const el = document.querySelector(s);
                            if (el) {
                                const target = el.tagName === 'INPUT' && el.parentElement ? el.parentElement : el;
                                const r = target.getBoundingClientRect();
                                if (r.width > 10 && r.height > 10) {
                                    return { x: r.x, y: r.y, width: r.width, height: r.height };
                                }
                            }
                        }
                        return null;
                    }"""
                )
                if box:
                    cx = box["x"] + min(30.0, box["width"] * 0.2)
                    cy = box["y"] + box["height"] / 2.0
                    page.mouse.move(cx - 20, cy - 8, steps=8)
                    page.mouse.move(cx, cy, steps=12)
                    page.wait_for_timeout(300)
                    page.mouse.click(cx, cy)
                    print(f"[browser][hivetoon] clicked turnstile box at ({int(cx)}, {int(cy)})")
            except Exception as e:
                print(f"[browser][hivetoon] box click err: {str(e)[:60]}")

    print(f"[browser][hivetoon] clearance_passed={cleared}, fetching {len(target_urls)} images in-page...")
    browser_images = []
    for idx, img_url in enumerate(target_urls, start=1):
        if img_url in captured:
            ctype, body = captured[img_url]
            ext = MIME_EXT.get(ctype) or Path(urlparse(img_url).path).suffix.lower() or ".jpg"
            if ext not in (".jpg", ".jpeg", ".png", ".webp", ".avif"):
                ext = ".jpg"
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
            if len(body) >= 3000 and not body[:20].lstrip().lower().startswith((b"<!doctype", b"<html")):
                ctype = res.get("ctype") or ""
                ext = MIME_EXT.get(ctype) or Path(urlparse(img_url).path).suffix.lower() or ".jpg"
                if ext not in (".jpg", ".jpeg", ".png", ".webp", ".avif"):
                    ext = ".jpg"
                browser_images.append((f"{idx:03d}{ext}", body))
                continue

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
                    if len(body) >= 3000 and not body[:20].lstrip().lower().startswith((b"<!doctype", b"<html")):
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
        page.wait_for_timeout(6000)

        for _ in range(30):
            at_bottom = page.evaluate(
                """() => {
                    window.scrollBy(0, 3500);
                    return (window.scrollY + window.innerHeight) >= (document.body.scrollHeight - 200);
                }"""
            )
            page.wait_for_timeout(450)
            if at_bottom:
                break
        page.wait_for_timeout(2000)

        title = page.title()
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
        wide_clean = dedupe_keep_order([u for u in js_info["wide"] if not BAD_URL_RE.search(u)])
        if len(wide_clean) >= 2:
            best = pick_best_cluster(wide_clean)
            if len(best) >= 2:
                wide_clean = best

        target_urls = wide_clean if len(wide_clean) >= 2 else (extract_json_pages(html) or extract_dom_images(html, url))
        browser_images = []

        if len(target_urls) >= 2 and (
            "hivetoon" in urlparse(url).netloc.lower()
            or "hivetoon" in target_urls[0].lower()
        ):
            browser_images = fetch_hivetoon_in_browser(page, target_urls, captured)
            cookies = {c["name"]: c["value"] for c in page.context.cookies()}
            return html, target_urls, cookies, browser_images

        if len(target_urls) >= 2:
            parsed_ref = urlparse(url)
            req_headers = {
                "Referer": url,
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            }
            if "naver.com" not in parsed_ref.netloc.lower():
                req_headers["Origin"] = f"{parsed_ref.scheme}://{parsed_ref.netloc}"

            for idx, img_url in enumerate(target_urls, start=1):
                if img_url in captured:
                    ctype, body = captured[img_url]
                    ext = MIME_EXT.get(ctype) or Path(urlparse(img_url).path).suffix.lower() or ".jpg"
                    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".avif"):
                        ext = ".jpg"
                    browser_images.append((f"{idx:03d}{ext}", body))
                    continue

                for attempt in range(2):
                    try:
                        hdrs = req_headers if attempt == 0 else {
                            "Referer": url,
                            "Accept": req_headers["Accept"],
                        }
                        resp = page.context.request.get(img_url, headers=hdrs, timeout=30000)
                        if resp.status == 200:
                            body = resp.body()
                            if len(body) >= 3000 and not body[:20].lstrip().lower().startswith((b"<!doctype", b"<html")):
                                ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                                ext = MIME_EXT.get(ctype) or Path(urlparse(img_url).path).suffix.lower() or ".jpg"
                                if ext not in (".jpg", ".jpeg", ".png", ".webp", ".avif"):
                                    ext = ".jpg"
                                browser_images.append((f"{idx:03d}{ext}", body))
                                break
                    except Exception:
                        pass
                    time.sleep(0.5)
            print(f"[browser] collected {len(browser_images)}/{len(target_urls)} images.")

        return html, target_urls, cookies, browser_images
    finally:
        try:
            page.remove_listener("response", handle_response)
        except Exception:
            pass


def fetch_browser_data(url):
    from camoufox.sync_api import Camoufox

    with Camoufox(headless=True, geoip=True) as browser:
        page = browser.new_page()
        result = fetch_browser_on_page(page, url)
        page.close()
        return result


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
                print(f"[hivetoon] direct mode worked: {name}")
                break
            srv = r.headers.get("server", "")
            cf = r.headers.get("cf-mitigated", "")
            print(f"[hivetoon] probe {name} -> status={r.status_code} server={srv} cf={cf}")
        except Exception as e:
            print(f"[hivetoon] probe {name} error: {str(e)[:60]}")

    if not chosen_mode:
        try:
            wsrv_probe = f"https://wsrv.nl/?url={quote(probe_url, safe='')}&q=95"
            r = requests.get(wsrv_probe, headers={"Accept": "image/*,*/*;q=0.8"}, timeout=25)
            ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
            if r.status_code == 200 and len(r.content) >= 3000 and ctype.startswith("image/"):
                chosen_mode = "wsrv"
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
        for attempt in range(2):
            try:
                if chosen_mode == "direct":
                    r = session.get(url, headers=chosen_headers, timeout=25)
                else:
                    wsrv_url = f"https://wsrv.nl/?url={quote(url, safe='')}&q=95"
                    r = requests.get(wsrv_url, headers={"Accept": "image/*,*/*;q=0.8"}, timeout=30)
                if r.status_code == 200 and len(r.content) >= 3000:
                    ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                    if ctype.startswith("image/") or not r.content[:20].lstrip().lower().startswith((b"<!doctype", b"<html")):
                        content = r.content
                        ext = MIME_EXT.get(ctype) or Path(urlparse(url).path).suffix.lower
