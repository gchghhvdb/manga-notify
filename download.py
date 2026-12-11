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
import unicodedata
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

BAD_COVER_RE = re.compile(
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
    r"(?<![a-z])(?:chapter|chap|ch|episode|ep)[\s\-_.:#/]*(\d{1,5}(?:\.\d+)?)(?!\d)",
    re.I,
)

GSEARCH_PAID_RE = re.compile(
    r"(?<![a-z])(?:lock(?:ed)?|coins?|premium|paywall|early[\s_-]*access|"
    r"vip|paid)(?![a-z])"
    r"|asura\+|lucide-lock|fa-lock|bi-lock|bi-coin|fa-coins?|icon-lock|lock-icon"
    r"|data-locked\s*=\s*[\"']true[\"']|data-paid\s*=\s*[\"']true[\"']"
    r"|data-price\s*=\s*[\"'][1-9]"
    r"|M7\s+11V7a5\s+5|M16\.5\s+10\.5V6\.75|M12\s+1\.5a5\.25|M6\s+10V8a6\s+6|M8\s+11V7a4\s+4"
    r"|\U0001F512|\U0001FA99|\U0001F4B0|\U0001F48E|\U0001F451",
    re.I,
)

GSEARCH_OPEN_RE = re.compile(r"[\w-]*(?:unlock(?:ed)?|lock[\w-]*open)[\w-]*", re.I)
GSEARCH_HREF_RE = re.compile(r'\bhref\s*=\s*["\'][^"\']*["\']', re.I)

SHORTCUT_BTN_RE = re.compile(
    r"^(?:first\s*chapter|latest\s*chapter|read\s*first|read\s*latest|start\s*reading|continue\s*reading)$",
    re.I,
)

STATUS_VALUE_RE = re.compile(
    r"\b(Ongoing|Completed|Complete|Hiatus|Dropped|Season\s*End|Coming\s*Soon|Cancelled|Canceled|Publishing|Finished)\b",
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


def send_photo_bytes(chat_id, photo_bytes, caption, reply_markup=None):
    form_data = {"chat_id": str(chat_id), "caption": caption[:1024]}
    if reply_markup:
        form_data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
    try:
        r = requests.post(
            f"{TG_BASE}/sendPhoto",
            data=form_data,
            files={"photo": ("cover.jpg", photo_bytes, "image/jpeg")},
            timeout=45,
        )
        data = r.json()
        return bool(data.get("ok"))
    except Exception as e:
        print(f"[tg-photo] sendPhoto error: {e}")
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
        f"🌐 نتایج جستجوی سراسری برای «{query}» ({len(shown)} مورد):\nروی کار مورد نظرت بزن تا آخرین چپترش دریافت شود:",
        reply_markup={"inline_keyboard": kb},
    )


def _format_ch_num(num_str):
    try:
        val = float(num_str)
        if val.is_integer():
            return str(int(val))
        return f"{val:g}"
    except Exception:
        return str(num_str).strip()


def _extract_embedded_paid_numbers(html):
    """Detect paid/locked chapter numbers from inline JSON/Next.js scripts."""
    paid_nums = set()
    unescaped = html.replace('\\"', '"').replace("\\/", "/")

    lock_flag_patterns = (
        r'"(?:is_?locked|early_?access|is_?premium|locked|is_?paid)"\s*:\s*true',
        r'"(?:price|coin_?cost|coins)"\s*:\s*[1-9]\d*',
    )
    num_pattern = re.compile(
        r'"(?:number|chapter_?number|chapter_?num|chap_?num|name|slug|title)"\s*:\s*"?(?:chapter[\s\-_]*)?(\d{1,5}(?:\.\d+)?)"?',
        re.I,
    )

    for obj_match in re.finditer(r"\{[^{}]{10,700}\}", unescaped):
        chunk = obj_match.group(0)
        if any(re.search(pat, chunk, re.I) for pat in lock_flag_patterns):
            nm = num_pattern.search(chunk)
            if nm:
                try:
                    paid_nums.add(float(nm.group(1)))
                except Exception:
                    pass

    return paid_nums


def _row_has_lock_svg(container):
    """Check if a chapter row contains a padlock/amber-styled SVG icon."""
    if not container:
        return False
    for svg in container.find_all("svg"):
        svg_html = str(svg)
        if GSEARCH_PAID_RE.search(GSEARCH_OPEN_RE.sub(" ", svg_html)):
            return True
        classes = " ".join(svg.get("class") or []).lower()
        parent_cls = " ".join((svg.parent.get("class") or []) if svg.parent else []).lower()
        aria = (svg.get("aria-label") or svg.get("data-lucide") or "").lower()
        combined = f"{classes} {parent_cls} {aria}"
        if any(tok in combined for tok in ("lock", "coin", "amber", "yellow", "gold", "premium")):
            return True
    return False


def _row_looks_paid(row_el, href):
    if not href or href == "#" or href.lower().startswith("javascript:"):
        return True
    raw_html = GSEARCH_HREF_RE.sub("", str(row_el))
    if GSEARCH_PAID_RE.search(GSEARCH_OPEN_RE.sub(" ", raw_html)):
        return True
    if _row_has_lock_svg(row_el):
        return True
    return False


def _collect_chapters_from_soup(soup, series_url, embedded_paid):
    slug = urlparse(series_url).path.rstrip("/").split("/")[-1].lower()
    by_num = {}

    def register(num_val, num_str, full_url, is_paid):
        clean_str = _format_ch_num(num_str)
        existing = by_num.get(num_val)
        if existing:
            existing["paid"] = existing["paid"] or is_paid
            if (not existing["url"] or existing["url"] == series_url) and full_url and full_url != series_url:
                existing["url"] = full_url
        else:
            by_num[num_val] = {
                "num_val": num_val,
                "num_str": clean_str,
                "url": full_url,
                "paid": is_paid,
            }

    for a in soup.find_all("a"):
        a_text = unicodedata.normalize("NFKC", a.get_text(" ", strip=True))
        if SHORTCUT_BTN_RE.match(a_text):
            continue

        href = (a.get("href") or "").strip()
        full_url = urljoin(series_url, href) if href and href != "#" and not href.lower().startswith("javascript:") else series_url
        low_url = full_url.lower()

        row_el = a
        if a.parent and a.parent.name in ("li", "div", "article", "tr"):
            if len(a.parent.find_all("a")) <= 2:
                row_el = a.parent

        row_text = unicodedata.normalize("NFKC", row_el.get_text(" ", strip=True))
        m = CHAPTER_LINK_RE.search(a_text) or CHAPTER_LINK_RE.search(row_text) or CHAPTER_LINK_RE.search(href)
        if not m:
            continue

        if (
            full_url != series_url
            and slug
            and len(slug) >= 4
            and slug not in low_url
            and "chapter" not in low_url
            and "/ch" not in low_url
            and "ep" not in low_url
        ):
            continue

        try:
            num_val = float(m.group(1))
        except Exception:
            continue

        is_paid = (num_val in embedded_paid) or _row_looks_paid(row_el, href)
        register(num_val, m.group(1), full_url, is_paid)

    for el in soup.find_all(["li", "div", "button"]):
        if el.find("a"):
            continue
        if len(el.find_all(["li", "div"])) > 6:
            continue
        el_text = unicodedata.normalize("NFKC", el.get_text(" ", strip=True))
        if len(el_text) > 180 or SHORTCUT_BTN_RE.match(el_text):
            continue
        m = CHAPTER_LINK_RE.search(el_text)
        if not m:
            continue
        try:
            num_val = float(m.group(1))
        except Exception:
            continue
        if num_val in by_num:
            continue
        if (num_val in embedded_paid) or _row_looks_paid(el, "#"):
            register(num_val, m.group(1), series_url, True)

    return list(by_num.values())


def _extract_cover_url(soup, series_url, title=""):
    title_tokens = _search_tokens(title)

    def valid_cover(raw_url):
        if not raw_url or raw_url.startswith("data:"):
            return ""
        full = urljoin(series_url, raw_url.strip())
        if not full.startswith("http") or BAD_COVER_RE.search(full):
            return ""
        return full

    cover_selectors = [
        ".summary_image img",
        ".thumb img",
        ".series-thumb img",
        ".seriestucontl img",
        ".info-left img",
        ".wp-post-image",
        "img[alt*='poster' i]",
        "img[alt*='cover' i]",
        "img[class*='cover' i]",
        "img[class*='poster' i]",
    ]
    for sel in cover_selectors:
        for img in soup.select(sel):
            for attr in ("data-src", "data-lazy-src", "data-original", "src"):
                u = valid_cover(img.get(attr) or "")
                if u:
                    return u

    if title_tokens:
        for img in soup.find_all("img"):
            alt = (img.get("alt") or img.get("title") or "").lower()
            if alt and sum(1 for t in title_tokens if t in alt) >= max(1, min(2, len(title_tokens))):
                for attr in ("data-src", "data-lazy-src", "data-original", "src"):
                    u = valid_cover(img.get(attr) or "")
                    if u:
                        return u

    for attr_key, attr_val in (("property", "og:image"), ("name", "twitter:image")):
        meta = soup.find("meta", attrs={attr_key: attr_val})
        if meta:
            u = valid_cover(meta.get("content") or "")
            if u:
                return u

    return ""


def _download_cover_jpeg(session, cover_url, referer):
    if not cover_url:
        return None
    try:
        r = session.get(
            cover_url,
            headers={
                "Referer": referer,
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
            timeout=20,
        )
        if r.status_code != 200 or len(r.content) < 2000:
            return None
        if r.content[:20].lstrip().lower().startswith((b"<!doctype", b"<html")):
            return None

        im = Image.open(io.BytesIO(r.content))
        if im.width < 80 or im.height < 80:
            im.close()
            return None
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            if im.mode == "P":
                im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1] if im.mode in ("RGBA", "LA") else None)
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
        if max(im.width, im.height) > 1600:
            im.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=90, optimize=True)
        im.close()
        return buf.getvalue()
    except Exception as e:
        print(f"[gsearch] cover download error: {e}")
        return None


def _extract_series_meta(soup, html):
    """Extract basic info (rating and status only; no genres)."""
    rating = ""
    status = ""

    for sel in ('[itemprop="ratingValue"]', ".rating .num", ".score", ".numscore", ".rating-prc .num"):
        el = soup.select_one(sel)
        if el:
            m = re.search(r"\b(\d(?:\.\d{1,2})?|10(?:\.0)?)\b", el.get_text(" ", strip=True))
            if m:
                val = float(m.group(1))
                if 0 < val <= 10:
                    rating = m.group(1)
                    break

    if not rating:
        m = re.search(r'"ratingValue"\s*:\s*"?(\d(?:\.\d{1,2})?|10(?:\.0)?)"?', html)
        if m and 0 < float(m.group(1)) <= 10:
            rating = m.group(1)

    if not rating:
        body_text = unicodedata.normalize("NFKC", soup.get_text("\n", strip=True))
        m = re.search(
            r"(?:★|⭐|rating)\s*[:\-]?\s*(\d(?:\.\d{1,2})?|10(?:\.0)?)\b"
            r"|\b(\d(?:\.\d{1,2})?|10(?:\.0)?)\s*\n\s*rating\b",
            body_text,
            re.I,
        )
        if m:
            raw_r = m.group(1) or m.group(2)
            if raw_r and 0 < float(raw_r) <= 10:
                rating = raw_r

    for el in soup.select(".tsinfo .imptdt, .post-status .post-content_item, .spe span, .fmed, tr, div, p, li"):
        txt = unicodedata.normalize("NFKC", el.get_text(" ", strip=True))
        if len(txt) > 80 or "status" not in txt.lower():
            continue
        sm = STATUS_VALUE_RE.search(txt)
        if sm:
            status = sm.group(1).title()
            break

    if not status:
        unescaped = html.replace('\\"', '"')
        m = re.search(r'"status"\s*:\s*"([a-zA-Z\s]{3,20})"', unescaped, re.I)
        if m:
            sm = STATUS_VALUE_RE.search(m.group(1))
            if sm:
                status = sm.group(1).title()

    return rating, status


def _extract_series_details(series_url, title=""):
    session = creq.Session(impersonate="chrome124")
    try:
        r = session.get(
            series_url,
            headers={**PAGE_HEADERS, "Referer": series_url},
            timeout=25,
        )
        if r.status_code != 200 or not r.text:
            return None
    except Exception:
        return None

    html = r.text
    soup = BeautifulSoup(html, "html.parser")
    embedded_paid = _extract_embedded_paid_numbers(html)
    chapters = _collect_chapters_from_soup(soup, series_url, embedded_paid)

    if not chapters:
        try:
            ajax_headers = {**PAGE_HEADERS, "Referer": series_url, "X-Requested-With": "XMLHttpRequest"}
            ar = session.post(series_url.rstrip("/") + "/ajax/chapters/", headers=ajax_headers, timeout=20)
            if ar.status_code == 200 and ar.text.strip():
                ajax_soup = BeautifulSoup(ar.text, "html.parser")
                chapters = _collect_chapters_from_soup(ajax_soup, series_url, embedded_paid)
        except Exception:
            pass

    free_chs = [c for c in chapters if not c["paid"]]
    paid_chs = [c for c in chapters if c["paid"]]

    rating, status = _extract_series_meta(soup, html)
    cover_url = _extract_cover_url(soup, series_url, title=title)
    cover_bytes = _download_cover_jpeg(session, cover_url, series_url) if cover_url else None

    return {
        "free": free_chs,
        "paid": paid_chs,
        "rating": rating,
        "status": status,
        "cover_bytes": cover_bytes,
    }


def _format_range_line(icon, label, ch_list):
    if not ch_list:
        return ""
    lo = min(ch_list, key=lambda x: x["num_val"])["num_str"]
    hi = max(ch_list, key=lambda x: x["num_val"])["num_str"]
    if lo == hi:
        return f"{icon} {label}: {hi}"
    return f"{icon} {label}: {lo} تا {hi}"


def handle_global_search_pick(pick_id):
    dl_data = load_downloads()
    results_store = dl_data.get("_gsearch_results") or {}
    item = results_store.get(pick_id)

    delete_messages(CHAT_ID, CLEANUP_MSG_IDS)

    if not isinstance(item, dict) or not item.get("url"):
        send_message(CHAT_ID, "❌ این نتیجه منقضی شده است؛ دوباره جستجوی سراسری را بزن.")
        return

    series_url = item["url"]
    title = item.get("title") or "Manga"
    site = item.get("site") or ""

    details = _extract_series_details(series_url, title=title) or {}
    free_chs = details.get("free") or []
    paid_chs = details.get("paid") or []
    rating = details.get("rating") or ""
    status = details.get("status") or ""
    cover_bytes = details.get("cover_bytes")

    if free_chs:
        best_free = max(free_chs, key=lambda x: x["num_val"])
        target_url = best_free["url"]
        chap_label = f"Chapter {best_free['num_str']}"
    elif paid_chs:
        best_paid = max(paid_chs, key=lambda x: x["num_val"])
        target_url = best_paid["url"] or series_url
        chap_label = f"Chapter {best_paid['num_str']} (پولی)"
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

    extra_lines = []
    if free_chs:
        extra_lines.append(_format_range_line("🆓", "رایگان", free_chs))
    elif paid_chs:
        extra_lines.append("🆓 رایگان: ندارد")
    if paid_chs:
        extra_lines.append(_format_range_line("🔒", "پولی", paid_chs))

    info_parts = []
    if rating:
        info_parts.append(f"⭐ امتیاز: {rating}")
    if status:
        info_parts.append(f"📌 وضعیت: {status}")
    if info_parts:
        extra_lines.append("  |  ".join(info_parts))

    if extra_lines:
        lines.append("")
        lines.extend(extra_lines)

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
    if cover_bytes:
        sent_ok = send_photo_bytes(CHAT_ID, cover_bytes, card_text, reply_markup=markup)
        if sent_ok:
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
                        ext = MIME_EXT.get(ctype) or Path(urlparse(url).path).suffix.lower() or ".jpg"
                        if ext not in (".jpg", ".jpeg", ".png", ".webp", ".avif"):
                            ext = ".jpg"
                        break
            except Exception:
                pass
            time.sleep(0.5)

        if content:
            downloaded.append((f"{idx:03d}{ext}", content))

    return downloaded


def download_all_images(img_urls, referer, cookies=None):
    if img_urls and (
        "hivetoon" in urlparse(referer).netloc.lower()
        or "hivetoon" in img_urls[0].lower()
    ):
        return download_hivetoon_images(img_urls, referer, cookies=cookies)

    session = creq.Session(impersonate="chrome124")
    if cookies:
        session.cookies.update(cookies)

    parsed_ref = urlparse(referer)
    headers = {
        "Referer": referer,
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if "naver.com" not in parsed_ref.netloc.lower():
        headers["Origin"] = f"{parsed_ref.scheme}://{parsed_ref.netloc}"

    downloaded = []
    for idx, url in enumerate(img_urls, start=1):
        content = None
        ext = ".webp"
        last_status = None
        for attempt in range(3):
            try:
                hdrs = headers if attempt < 2 else {
                    "Referer": f"{parsed_ref.scheme}://{parsed_ref.netloc}/",
                    "Accept": headers["Accept"],
                    "Accept-Language": headers["Accept-Language"],
                }
                r = session.get(url, headers=hdrs, timeout=30)
                last_status = r.status_code
                if r.status_code == 200 and len(r.content) >= 3000:
                    ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                    if ctype.startswith("image/") or not r.content[:20].lstrip().lower().startswith((b"<!doctype", b"<html")):
                        content = r.content
                        ext = MIME_EXT.get(ctype) or Path(urlparse(url).path).suffix.lower() or ".jpg"
                        if ext not in (".jpg", ".jpeg", ".png", ".webp", ".avif"):
                            ext = ".jpg"
                        break
            except Exception as e:
                last_status = str(e)[:40]
            if attempt < 2:
                time.sleep(1 + attempt)

        if content:
            downloaded.append((f"{idx:03d}{ext}", content))
        else:
            if idx <= 3:
                print(f"[dl] img {idx} failed (status={last_status}): {url[:90]}")
            if idx >= 3 and len(downloaded) == 0:
                print("[dl] first 3 images failed; stopping fast download early.")
                break

    return downloaded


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
                and "__MACOSX" not in n
                and re.search(r"\.(?:jpe?g|png|webp|bmp|avif|gif)$", n, re.I)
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
    except zipfile.BadZipFile:
        return [], "فایل CBZ معتبر نیست یا خراب است"
    return images, None


def fetch_images_from_telegram(file_ids):
    images = []
    for fid in file_ids:
        r = requests.get(f"{TG_BASE}/getFile", params={"file_id": fid}, timeout=30)
        data = r.json()
        if not data.get("ok"):
            print(f"[tg-zip] getFile failed (probably >20MB): {data.get('description')}")
            return None
        file_path = data["result"]["file_path"]
        dl = requests.get(f"{TG_FILE_BASE}/{file_path}", timeout=120)
        if dl.status_code != 200:
            return None
        with zipfile.ZipFile(io.BytesIO(dl.content), "r") as zf:
            names = [
                n for n in zf.namelist()
                if not n.endswith("/")
                and "__MACOSX" not in n
                and re.search(r"\.(jpe?g|png|webp|bmp|avif)$", n, re.I)
            ]
            names.sort(key=natural_sort_key)
            for name in names:
                images.append((name, zf.read(name)))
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

    W = max(p.width for p in pil_pages)
    scaled_heights = [max(1, round(W * p.height / p.width)) for p in pil_pages]
    total = sum(scaled_heights)

    if total > MAX_JPEG_DIM:
        scale = MAX_JPEG_DIM / total
        W = max(1, round(W * scale))
        scaled_heights = [max(1, round(W * p.height / p.width)) for p in pil_pages]
        total = sum(scaled_heights)

    canvas = Image.new("RGB", (W, total), (255, 255, 255))
    y = 0
    for p, sh in zip(pil_pages, scaled_heights):
        if p.width != W or p.height != sh:
            resized = p.resize((W, sh), Image.Resampling.LANCZOS)
            canvas.paste(resized, (0, y))
            resized.close()
        else:
            canvas.paste(p, (0, y))
        y += sh
        p.close()

    result_bytes = None
    for q, subsamp in ((98, 0), (95, 0), (92, 2), (88, 2)):
        buf = io.BytesIO()
        canvas.save(buf, format="JPEG", quality=q, subsampling=subsamp, optimize=True)
        data = buf.getvalue()
        result_bytes = data
        if len(data) <= MAX_SINGLE_JPG_BYTES:
            break

    canvas.close()
    return result_bytes, W, total


def stitch_images_balanced(images, target_width=0, target_height=STITCH_TARGET_HEIGHT):
    pil_pages = _open_rgb_pages(images)
    if len(pil_pages) < 1:
        raise RuntimeError("No valid images to stitch.")

    W = target_width if target_width > 0 else max(p.width for p in pil_pages)
    y = 0.0
    items = []
    for p in pil_pages:
        sh = W * p.height / p.width
        items.append({"img": p, "s": y, "e": y + sh, "sh": sh, "oh": p.height, "ow": p.width})
        y += sh

    total = round(y)
    safe_h = max(1000, int(target_height or STITCH_TARGET_HEIGHT))
    N = max(1, round(total / safe_h))
    H = math.ceil(total / N)

    stitched = []
    for k in range(N):
        a = k * H
        b = total if k == N - 1 else (k + 1) * H
        ch = max(1, round(b - a))
        canvas = Image.new("RGB", (W, ch), (255, 255, 255))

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
                dest_h = max(1, round(oe_y - os_y))
                if crop.width != W or crop.height != dest_h:
                    crop = crop.resize((W, dest_h), Image.Resampling.LANCZOS)
                canvas.paste(crop, (0, round(os_y - a)))

        buf = io.BytesIO()
        canvas.save(buf, format="JPEG", quality=STITCH_JPEG_QUALITY, optimize=True)
        stitched.append((f"manhwa_page_{k + 1:02d}.jpg", buf.getvalue()))
        canvas.close()

    for p in pil_pages:
        p.close()

    return stitched, W, total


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
):
    base_name = clean_filename(f"{title}_{chap}" if chap else title)
    skip_cache = (item_cache_key == "__nocache__")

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
                    f"🖼 {len(stitched_imgs)} صفحه متوازن • عرض {final_w}px{h_note}"
                )
                fid = send_document(CHAT_ID, zpath, caption)
                file_ids.append(fid)

        if not skip_cache:
            downloads[item_cache_key] = {
                "status": "done",
                "file_ids": file_ids,
                "pages": len(stitched_imgs),
                "title": f"{title} - {chap} (چسبیده {final_w}px)",
                "updated_at": int(time.time()),
            }
            save_downloads(downloads)
        return

    file_ids = []
    with tempfile.TemporaryDirectory() as tmp_dir:
        zip_paths = build_zip_parts(images, base_name, tmp_dir)
        total_parts = len(zip_paths)
        for i, zpath in enumerate(zip_paths, start=1):
            part_note = f" (پارت {i} از {total_parts})" if total_parts > 1 else ""
            caption = f"📥 {title}\n{chap}{part_note}\n🖼 {len(images)} صفحه"
            fid = send_document(CHAT_ID, zpath, caption, reply_markup=STITCH_MARKUP)
            file_ids.append(fid)

    if not skip_cache:
        downloads[item_cache_key] = {
            "status": "done",
            "url": ch_url,
            "file_ids": file_ids,
            "pages": len(images),
            "title": f"{title} - {chap}",
            "updated_at": int(time.time()),
        }
        save_downloads(downloads)


def send_cached_entry(entry, is_stitch):
    fids = entry.get("file_ids") or []
    total = len(fids)
    for i, fid in enumerate(fids):
        part_note = f" (پارت {i + 1} از {total})" if total > 1 else ""
        if is_stitch:
            cap = f"✂️ {entry.get('title', '')}{part_note}"
            if entry.get("pages"):
                cap += f"\n🖼 {entry['pages']} صفحه متوازن"
            send_document_by_id(CHAT_ID, fid, cap)
        else:
            cap = f"📥 {entry.get('title', '')}{part_note}"
            if entry.get("pages"):
                cap += f"\n🖼 {entry['pages']} صفحه"
            send_document_by_id(CHAT_ID, fid, cap, reply_markup=STITCH_MARKUP)


def run_batch(use_browser, is_stitch, target_width, target_height):
    m = re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", CHAPTER_RANGE)
    if not m:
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
            if is_stitch:
                raw_cached = downloads.get(raw_key)
                if isinstance(raw_cached, dict) and raw_cached.get("status") == "done" and raw_cached.get("file_ids"):
                    images = fetch_images_from_telegram(raw_cached["file_ids"])

            if not images and not is_browser_required_url(ch_url):
                html = fetch_html_fast(ch_url)
                if html:
                    img_urls = extract_json_pages(html) or extract_dom_images(html, ch_url)
                    if len(img_urls) >= 2:
                        images = download_all_images(img_urls, ch_url)

            if not images or len(images) < 2:
                need_browser_chs.append(ch_num)
                continue

            deliver_and_cache(
                downloads, ch_url, item_key, title, f"Chapter {ch_num}", images, is_stitch, target_width, target_height
            )
            time.sleep(0.5)

        if need_browser_chs:
            print(f"[batch] triggering browser fallback for chapters: {need_browser_chs}")
            set_github_output("need_browser", "true")
            return

        if CACHE_KEY and CACHE_KEY in downloads:
            del downloads[CACHE_KEY]
            save_downloads(downloads)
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
    if todo:
        from camoufox.sync_api import Camoufox
        with Camoufox(headless=True, geoip=True) as browser:
            page = browser.new_page()
            for ch_num, ch_url, item_key in todo:
                try:
                    _, img_urls, cookies, browser_images = fetch_browser_on_page(page, ch_url)
                    images = browser_images if len(browser_images) >= 2 else (
                        download_all_images(img_urls, ch_url, cookies=cookies) if len(img_urls) >= 2 else []
                    )
                    if len(images) < 2:
                        failed_chs.append(ch_num)
                        continue
                    deliver_and_cache(
                        downloads, ch_url, item_key, title, f"Chapter {ch_num}", images, is_stitch, target_width, target_height
                    )
                    time.sleep(0.5)
                except Exception as e:
                    print(f"[batch-browser] ch {ch_num} failed: {e}")
                    failed_chs.append(ch_num)
            page.close()

    if CACHE_KEY and CACHE_KEY in downloads:
        del downloads[CACHE_KEY]
        save_downloads(downloads)
    delete_messages(CHAT_ID, CLEANUP_MSG_IDS)

    if failed_chs:
        send_message(CHAT_ID, "⚠️ این چپترها پیدا یا دانلود نشدند: " + ", ".join(str(x) for x in failed_chs))


def main():
    use_browser = "--browser" in sys.argv

    if ADMIN_ONLY and str(CHAT_ID) != ADMIN_CHAT_ID:
        send_message(CHAT_ID, "این قابلیت فعلاً فقط برای مدیر فعال است.")
        return

    if CHAPTER_URL.startswith("tggsearch:"):
        job_id = CHAPTER_URL[len("tggsearch:"):].strip()
        run_global_search_job(job_id)
        return

    if CHAPTER_URL.startswith("tgsearchpick:"):
        pick_id = CHAPTER_URL[len("tgsearchpick:"):].strip()
        handle_global_search_pick(pick_id)
        return

    if CHAPTER_URL.startswith("tgextract:"):
        job_id = CHAPTER_URL[len("tgextract:"):].strip()
        dl_data = load_downloads()
        jobs = dl_data.get("_extract_jobs") or {}
        job = jobs.get(job_id)
        if not isinstance(job, dict) or not job.get("files"):
            delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
            send_message(CHAT_ID, "❌ لیست فایل‌ها پیدا نشد یا منقضی شده است. لطفاً دوباره امتحان کن.")
            sys.exit(1)

        items = list(job["files"])[:10]
        del jobs[job_id]
        dl_data["_extract_jobs"] = jobs
        try:
            save_downloads(dl_data)
        except Exception as e:
            print(f"[extract] cleanup warning: {e}")

        failed = []
        delivered = 0

        for idx, item in enumerate(items, start=1):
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
        dl_data = load_downloads()
        jobs = dl_data.get("_gallery_jobs") or {}
        job = jobs.get(job_id)
        if not isinstance(job, dict) or not job.get("file_ids"):
            delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
            send_message(CHAT_ID, "❌ لیست تصاویر پیدا نشد یا منقضی شده است. لطفاً دوباره امتحان کن.")
            sys.exit(1)

        file_ids = list(job["file_ids"])[:10]
        del jobs[job_id]
        dl_data["_gallery_jobs"] = jobs
        try:
            save_downloads(dl_data)
        except Exception as e:
            print(f"[gallery] cleanup warning: {e}")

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
            send_cached_entry(cached, is_stitch)
            delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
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
            if not skip_cache and cache_key in downloads and downloads[cache_key].get("status") == "pending":
                del downloads[cache_key]
                save_downloads(downloads)
            send_message(CHAT_ID, "❌ فایل اصلی بالای ۲۰ مگابایت است و لینک چپتر در کش ثبت نشده. لطفاً یک‌بار دیگر «دانلود چپتر» را بزن.")
            sys.exit(1)

        if not use_browser and is_browser_required_url(CHAPTER_URL):
            print("Site requires browser rendering; triggering browser fallback.")
            set_github_output("need_browser", "true")
            return

        cookies = None
        img_urls = []
        browser_images = []

        if use_browser:
            html, img_urls, cookies, browser_images = fetch_browser_data(CHAPTER_URL)
        else:
            html = fetch_html_fast(CHAPTER_URL)
            if html:
                img_urls = extract_json_pages(html) or extract_dom_images(html, CHAPTER_URL)

        if len(img_urls) < 2 and len(browser_images) < 2:
            if not use_browser:
                print("Fast method did not find enough images; triggering browser fallback.")
                set_github_output("need_browser", "true")
                return
            if not skip_cache and cache_key in downloads and downloads[cache_key].get("status") == "pending":
                del downloads[cache_key]
                save_downloads(downloads)
            send_message(CHAT_ID, "❌ نتوانستم صفحات این چپتر را استخراج کنم.")
            sys.exit(1)

        if len(browser_images) >= 2:
            images = browser_images
        else:
            print(f"Found {len(img_urls)} chapter pages.")
            images = download_all_images(img_urls, CHAPTER_URL, cookies=cookies)

        if len(images) < 2:
            if not use_browser:
                print("Fast image download failed; triggering browser fallback.")
                set_github_output("need_browser", "true")
                return
            if not skip_cache and cache_key in downloads and downloads[cache_key].get("status") == "pending":
                del downloads[cache_key]
                save_downloads(downloads)
            send_message(CHAT_ID, "❌ دانلود تصاویر چپتر ناموفق بود.")
            sys.exit(1)

    guessed_series, guessed_chap = guess_title_from_url(CHAPTER_URL) if CHAPTER_URL.startswith("http") else ("Manga", "")
    title = SERIES_TITLE or guessed_series
    chap = CHAPTER_LABEL or guessed_chap

    deliver_and_cache(
        downloads, CHAPTER_URL, cache_key, title, chap, images, is_stitch, target_width, target_height
    )
    delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
    print(f"Done! Delivered {title} - {chap}.")


if __name__ == "__main__":
    main()
