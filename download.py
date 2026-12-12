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


def send_message(chat_id, text, parse_mode=None):
    payload = {"chat_id": str(chat_id), "text": text, "disable_web_page_preview": True}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    requests.post(
        f"{TG_BASE}/sendMessage",
        json=payload,
        timeout=30,
    )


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
                and not _is_zip_junk(n)
                and re.search(r"\.(?:jpe?g|jfif|png|webp|bmp|avif|gif)$", n, re.I)
            ]
            names.sort(key=natural_sort_key)
            if names:
                print(f"[tg-zip] sorted {len(names)} images: {names[:5]} ... {names[-3:]}")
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

    pad = max(3, len(str(N)))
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
        stitched.append((f"manhwa_page_{k + 1:0{pad}d}.jpg", buf.getvalue()))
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



# ============================================================================
# SMART DOWNLOADER ENGINE (AI + Universal Cloudflare + Network Sniffer)
# Activated ONLY when SMART_MODE=true (currently isolated to /testdl tests)
# ============================================================================

PREFERRED_GEMINI_MODELS = (
    "gemini-2.5-flash",
    "gemini-flash-latest",
    "gemini-3-flash-preview",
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
    try:
        r = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            params={"key": GEMINI_API_KEY, "pageSize": 100},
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
    except Exception as e:
        api_err = str(e)[:70]

    if not discovered and not api_err:
        discovered = list(PREFERRED_GEMINI_MODELS)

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
    """Calls Gemini Flash and returns (parsed_json_or_None, model_name, err_str)."""
    models, list_err = _discover_gemini_models()
    if not models:
        return None, "", list_err or "مدل فعالی پیدا نشد"

    parts = [{"text": prompt_text}]
    if image_jpeg_bytes:
        parts.append({
            "inline_data": {
                "mime_type": "image/jpeg",
                "data": base64.b64encode(image_jpeg_bytes).decode("ascii"),
            }
        })

    body = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    errors = []
    for model in models[:4]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            r = requests.post(url, params={"key": GEMINI_API_KEY}, json=body, timeout=45)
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


def smart_extract_candidates_from_html(html_text, base_url):
    """Broadly extracts candidate chapter images from scripts, JSON payloads, and DOM."""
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

    unescaped = html_text.replace('\\"', '"').replace("\\/", "/")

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
    for u in extract_json_pages(html_text):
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

        # Build concise container path hint (nearest 2 ancestors with id/class)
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

    # 5. Regex sweep inside <script> tags if very few candidates found
    if len(candidates) < 4:
        for sc in soup.find_all("script"):
            stxt = sc.string or sc.get_text() or ""
            if len(stxt) < 40:
                continue
            stxt_u = stxt.replace("\\/", "/")
            for m in re.finditer(r"https?://[^\s\"'<>\\]+\.(?:webp|jpe?g|png|avif)(?:\?[^\s\"'<>\\]*)?", stxt_u, re.I):
                u = m.group(0)
                if not BAD_URL_RE.search(u):
                    add_cand(u, "script_regex", "script")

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

    # Cap payload at 180 items to keep prompt fast & clean
    capped = candidates[:180]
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
        if isinstance(idx, int) and 0 <= idx < len(capped) and idx not in used:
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
        if BAD_URL_RE.search(u):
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

        # Must share container context (if reader container hints exist on selected pages)
        valid_ctxs = {x for x in pattern_containers.get(pkey, set()) if x and x != "network_sniffer"}
        c_ctx = (c.get("container") or "").strip()
        if valid_ctxs and c_ctx and c_ctx != "network_sniffer" and c_ctx not in valid_ctxs:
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
    if isinstance(parsed, dict) and isinstance(parsed.get("click_id"), int):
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

        if not is_challenge:
            return cf_seen, True

        cf_seen = True
        cookie_names = [c["name"] for c in page.context.cookies()]
        has_cf_cookie = "cf_clearance" in cookie_names
        print(
            f"[smart-cf][{label}] attempt {attempt}/{max_attempts}: "
            f"title={title[:45]} turnstile={has_turnstile} cf_clearance={has_cf_cookie}"
        )

        # Wait a bit for auto-JS challenge on attempt 1 before trying clicks
        page.wait_for_timeout(3500 if attempt == 1 else 4500)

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
                        page.mouse.move(cx - 28, cy - 12, steps=8)
                        page.mouse.move(cx, cy, steps=12)
                        page.wait_for_timeout(280)
                        page.mouse.click(cx, cy)
                        clicked = True
                        print(f"[smart-cf][{label}] clicked Turnstile frame at ({int(cx)}, {int(cy)})")
                        break
                except Exception as e:
                    print(f"[smart-cf][{label}] frame click err: {str(e)[:60]}")

        if not clicked:
            try:
                box = page.evaluate(
                    """() => {
                        const sels = [
                            'iframe[src*="challenges.cloudflare.com"]',
                            'iframe[src*="turnstile"]',
                            '.cf-turnstile',
                            '#turnstile-wrapper',
                            '#challenge-stage',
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
                    page.mouse.move(cx - 22, cy - 10, steps=8)
                    page.mouse.move(cx, cy, steps=12)
                    page.wait_for_timeout(280)
                    page.mouse.click(cx, cy)
                    print(f"[smart-cf][{label}] clicked Turnstile box at ({int(cx)}, {int(cy)})")
            except Exception as e:
                print(f"[smart-cf][{label}] box click err: {str(e)[:60]}")

    # Final check after loop
    try:
        final_title = page.title() or ""
        still_cf = bool(CF_CHALLENGE_TITLE_RE.search(final_title))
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
    probe_url = img_urls[0]
    for label, hdrs in variants:
        try:
            r = session.get(probe_url, headers=hdrs, timeout=20)
            if r.status_code == 200 and _is_valid_image_bytes(r.content):
                chosen_hdrs = hdrs
                chosen_label = label
                break
        except Exception:
            pass

    if not chosen_hdrs:
        return [], ""

    downloaded = []
    for idx, u in enumerate(img_urls, start=1):
        content = None
        ext = ".jpg"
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

    if len(images) < 2:
        print(f"[smart-fast] fast image download got {len(images)}/{len(selected_urls)}; escalating to browser.")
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
                        if not BAD_URL_RE.search(u):
                            str_urls.append(u)
                    elif u.startswith("/") and IMG_EXT_RE.search(u) and not BAD_URL_RE.search(u):
                        str_urls.append(urljoin(base_url, u))
                elif isinstance(el, dict):
                    for k in ("url", "src", "image", "img", "original", "file", "link", "path"):
                        val = el.get(k)
                        if isinstance(val, str):
                            u = val.strip()
                            if u.startswith("//"):
                                u = "https:" + u
                            if u.startswith("http") and not BAD_URL_RE.search(u):
                                if IMG_EXT_RE.search(u) or "/uploads/" in u or "cdn" in u.lower() or "img" in u.lower():
                                    obj_urls.append(u)
                                    break
                            elif u.startswith("/") and IMG_EXT_RE.search(u) and not BAD_URL_RE.search(u):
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
    Viewport-aware smooth scroll so EVERY single page enters the viewport (never skipping
    middle pages on lazy-load / IntersectionObserver / virtualized readers).
    Also captures periodic DOM snapshots during scroll so virtualized readers don't lose offscreen pages.
    """
    # Force eager loading on all existing DOM <img> tags before scrolling
    try:
        page.evaluate(
            """() => {
                document.querySelectorAll('img').forEach(img => {
                    try {
                        if (img.getAttribute('loading') === 'lazy') {
                            img.removeAttribute('loading');
                            img.loading = 'eager';
                        }
                    } catch (e) {}
                });
            }"""
        )
    except Exception:
        pass

    # Reset to top first so we never miss page 1
    try:
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(400)
    except Exception:
        pass

    if cand_map is not None:
        try:
            _merge_cand_snapshot(cand_map, _smart_collect_rendered_candidates(page, captured or {}))
        except Exception:
            pass

    t_start = time.time()
    last_h = 0
    stable_ticks = 0

    for step in range(220):
        if (time.time() - t_start) > 45:
            print("[smart-scroll] reached 45s scroll budget, finishing.")
            break

        info = page.evaluate(
            """() => {
                const vh = window.innerHeight || 768;
                const sh = Math.max(
                    document.body ? document.body.scrollHeight : 0,
                    document.documentElement ? document.documentElement.scrollHeight : 0
                );
                // Always step strictly LESS than viewport height so NO page can be skipped!
                const factor = sh > 45000 ? 0.88 : 0.72;
                const stepPx = Math.max(420, Math.floor(vh * factor));
                window.scrollBy(0, stepPx);

                const sy = window.scrollY || window.pageYOffset || 0;
                const atBottom = (sy + vh) >= (sh - 120);

                // Check if any non-UI image near the current viewport is still loading
                let visiblePending = 0;
                const imgs = document.querySelectorAll('img');
                for (const img of imgs) {
                    if (img.closest('header, footer, nav, aside')) continue;
                    const r = img.getBoundingClientRect();
                    if (r.bottom < -300 || r.top > vh + 300) continue;
                    const src = img.currentSrc || img.src || img.getAttribute('data-src') || '';
                    if (src && !src.startsWith('data:image/svg') && !src.startsWith('data:image/gif')) {
                        if (!img.complete || img.naturalWidth === 0) {
                            visiblePending++;
                        }
                    }
                }
                return { sh, sy, vh, atBottom, visiblePending };
            }"""
        )

        # Wait briefly; if images in viewport are actively downloading, wait a bit longer for decode
        wait_ms = 240
        if info.get("visiblePending", 0) > 0:
            for _ in range(4):
                page.wait_for_timeout(250)
                still_pending = page.evaluate(
                    """() => {
                        const vh = window.innerHeight || 768;
                        let p = 0;
                        for (const img of document.querySelectorAll('img')) {
                            if (img.closest('header, footer, nav, aside')) continue;
                            const r = img.getBoundingClientRect();
                            if (r.bottom < -200 || r.top > vh + 200) continue;
                            const src = img.currentSrc || img.src || '';
                            if (src && !src.startsWith('data:') && (!img.complete || img.naturalWidth === 0)) p++;
                        }
                        return p;
                    }"""
                )
                if still_pending == 0:
                    break
        else:
            page.wait_for_timeout(wait_ms)

        # Snapshot DOM every 3 steps (or at bottom) to catch virtualized/recycled pages
        if cand_map is not None and (step % 3 == 0 or info.get("atBottom")):
            try:
                _merge_cand_snapshot(cand_map, _smart_collect_rendered_candidates(page, captured or {}))
            except Exception:
                pass

        sh = info.get("sh") or 0
        if info.get("atBottom"):
            if sh == last_h:
                stable_ticks += 1
                if stable_ticks >= 2:
                    break
            else:
                stable_ticks = 0
                page.wait_for_timeout(600)
        else:
            stable_ticks = 0
        last_h = sh

    # Second pass: explicitly scroll any still-unloaded <img> (including placeholder data: ones with large box) into view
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
                return idxs.slice(0, 50);
            }"""
        )
        if unloaded_indices:
            print(f"[smart-scroll] second pass scrolling {len(unloaded_indices)} unloaded images into view...")
        for idx in unloaded_indices:
            try:
                page.locator("img").nth(idx).evaluate(
                    "el => { el.loading = 'eager'; el.scrollIntoView({ behavior: 'instant', block: 'center' }); }"
                )
                page.wait_for_timeout(450)
            except Exception:
                pass
    except Exception:
        pass

    page.wait_for_timeout(1500)
    if cand_map is not None:
        try:
            _merge_cand_snapshot(cand_map, _smart_collect_rendered_candidates(page, captured or {}))
        except Exception:
            pass


def _smart_collect_rendered_candidates(page, captured):
    """Collects all rendered <img>, <canvas>, and large CSS background images with geometry & DOM hints."""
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
                        const cls = p.className.trim().split(/\s+/).filter(Boolean).slice(0, 2);
                        if (cls.length) h += '.' + cls.map(c => c.slice(0, 18)).join('.');
                    }
                    if (h.includes('#') || h.includes('.') || ['main','article','header','footer','nav','aside'].includes(h)) {
                        hints.push(h);
                    }
                    if (hints.length >= 2) break;
                }
                return hints.join(' < ');
            }

            // 1. All <img> elements
            const imgs = Array.from(document.querySelectorAll('img'));
            imgs.forEach((img, domIdx) => {
                const src = img.currentSrc || img.src || img.getAttribute('data-src') ||
                            img.getAttribute('data-lazy-src') || img.getAttribute('data-original') || '';
                if (!src || src.startsWith('data:image/svg') || src.startsWith('data:image/gif')) return;
                const rect = img.getBoundingClientRect();
                const nw = img.naturalWidth || 0;
                const nh = img.naturalHeight || 0;
                const rw = Math.round(rect.width || 0);
                const rh = Math.round(rect.height || 0);
                const w = nw || rw;
                const h = nh || rh;
                if (w > 0 && w < 180 && h > 0 && h < 180) return;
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

            out.sort((a, b) => (a.y || 0) - (b.y || 0));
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
    from camoufox.sync_api import Camoufox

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
    }

    camo_kwargs = {"headless": (False if use_headed else True), "geoip": True}
    if use_headed:
        camo_kwargs["humanize"] = True

    try:
        ctx_mgr = Camoufox(**camo_kwargs)
    except TypeError:
        camo_kwargs.pop("humanize", None)
        ctx_mgr = Camoufox(**camo_kwargs)

    with ctx_mgr as browser:
        page = browser.new_page()
        captured = {}
        api_image_lists = []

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
                    elif "json" in ctype and not any(x in resp.url.lower() for x in ("analytics", "google", "facebook", "doubleclick", "ads")):
                        raw_txt = resp.text()
                        if raw_txt and len(raw_txt) < 2_000_000 and ("http" in raw_txt or ".webp" in raw_txt or ".jpg" in raw_txt or ".png" in raw_txt):
                            try:
                                parsed_j = json.loads(raw_txt)
                                found_lists = []
                                _extract_image_lists_from_json_obj(parsed_j, resp.url, found_lists)
                                for fl in found_lists:
                                    if len(fl) >= 2:
                                        api_image_lists.append(fl)
                            except Exception:
                                pass
            except Exception:
                pass

        page.on("response", handle_response)
        try:
            # Special MangaFire rendered canvas handler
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
            _smart_scroll_page(page, captured=captured, cand_map=cand_map)
            cur_url = page.url or url
            page_title = page.title() or ""
            rendered_cands = list(cand_map.values())
            rendered_cands.sort(key=lambda c: (c.get("y") or 0, c.get("dom_idx", 0)))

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
                        _smart_scroll_page(page, captured=captured, cand_map=cand_map)
                        cur_url = page.url or cur_url
                        page_title = page.title() or page_title
                        rendered_cands = list(cand_map.values())
                        rendered_cands.sort(key=lambda c: (c.get("y") or 0, c.get("dom_idx", 0)))
                        report["note_fa"] = f"تعامل هوشمند انجام شد ({reason[:60]})"
                    except Exception as ce:
                        print(f"[smart-ai] click failed: {ce}")

            # Refresh captured flags on all collected DOM candidates
            for c in rendered_cands:
                c["captured"] = (c.get("url") or "") in captured

            # ALWAYS merge intercepted JSON API lists & embedded HTML/script JSON arrays
            # (catches complete chapter lists even on virtualized / ultra-lazy SPA readers!)
            html_content = page.content()
            _, html_cands = smart_extract_candidates_from_html(html_content, cur_url)
            existing_urls = {c.get("url") for c in rendered_cands}

            # Merge API JSON lists first (they have authoritative chapter sequence!)
            best_api_list = max(api_image_lists, key=len) if api_image_lists else []
            if len(best_api_list) >= 2:
                print(f"[smart-browser] intercepted API JSON image list with {len(best_api_list)} URLs.")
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
                # Keep exact API reading order for items present in best_api_list
                in_api = [c for c in rendered_cands if c.get("url") in api_order]
                not_in_api = [c for c in rendered_cands if c.get("url") not in api_order]
                in_api.sort(key=lambda c: api_order[c["url"]])
                rendered_cands = in_api + not_in_api

            # Merge structured script/JSON candidates from HTML (ts_reader, script_json, json_pages, etc.)
            script_sources = ("ts_reader", "script_array", "script_json", "json_pages", "noscript")
            for hc in html_cands:
                if hc["url"] not in existing_urls and (len(rendered_cands) < 4 or hc.get("source") in script_sources):
                    hc["captured"] = hc["url"] in captured
                    rendered_cands.append(hc)
                    existing_urls.add(hc["url"])

            # Also include any large captured network images missed by DOM (e.g. shadow DOM / WebGL)
            existing_urls = {c.get("url") for c in rendered_cands}
            for net_url, (ctype, body) in captured.items():
                if net_url not in existing_urls and len(body) >= 15000 and not BAD_URL_RE.search(net_url):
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
            print(f"[smart-browser] title={page_title[:65]} cands={len(rendered_cands)} captured={len(captured)}")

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
                        and not BAD_URL_RE.search(c.get("url") or "")
                        and (c.get("w", 0) >= 400 or c.get("source") in ("ts_reader", "json_pages", "script_array"))
                    )
                ]
                if len(wide_dom) >= 2:
                    img_urls_only = [c["url"] for c in wide_dom if c.get("kind") == "img"]
                    if len(img_urls_only) >= 2:
                        best_set = set(pick_best_cluster(img_urls_only))
                        selected = [c for c in wide_dom if c.get("kind") == "canvas" or c["url"] in best_set]
                    else:
                        selected = wide_dom
                else:
                    fb_urls = extract_json_pages(html_content) or extract_dom_images(html_content, cur_url)
                    selected = [{"kind": "img", "url": u, "dom_idx": -1} for u in fb_urls]

            report["selected_count"] = len(selected)

            if len(selected) < 2:
                # Multimodal diagnosis on failure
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

            # Acquire bytes for each selected page via 5-tier strategy
            parsed_ref = urlparse(cur_url)
            req_headers = {
                "Referer": cur_url,
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            }
            if "naver.com" not in parsed_ref.netloc.lower():
                req_headers["Origin"] = f"{parsed_ref.scheme}://{parsed_ref.netloc}"

            images = []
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
                            images.append((f"{idx:03d}{ext}", body))
                            methods_used.add("Canvas")
                    continue

                # Tier 1: Network sniffer cache
                if u in captured:
                    ctype, body = captured[u]
                    ext = _detect_image_ext(body, ctype, u)
                    images.append((f"{idx:03d}{ext}", body))
                    methods_used.add("شنود شبکه")
                    continue

                # Tier 2: In-page fetch()
                body, ctype = _smart_fetch_in_page(page, u)
                if body:
                    ext = _detect_image_ext(body, ctype, u)
                    images.append((f"{idx:03d}{ext}", body))
                    methods_used.add("Fetch مرورگر")
                    continue

                # Tier 3: Playwright context request
                fetched = False
                if u.startswith("http"):
                    try:
                        resp = page.context.request.get(u, headers=req_headers, timeout=25000)
                        if resp.status == 200:
                            raw = resp.body()
                            if _is_valid_image_bytes(raw):
                                ctype = resp.headers.get("content-type", "")
                                ext = _detect_image_ext(raw, ctype, u)
                                images.append((f"{idx:03d}{ext}", raw))
                                methods_used.add("درخواست مرورگر")
                                fetched = True
                    except Exception:
                        pass
                if fetched:
                    continue

                # Tier 4: Direct element screenshot if loaded in DOM
                dom_idx = item.get("dom_idx", -1)
                if dom_idx >= 0 and item.get("loaded"):
                    try:
                        loc = page.locator("img").nth(dom_idx)
                        loc.evaluate("el => el.scrollIntoView({ behavior: 'instant', block: 'center' })")
                        page.wait_for_timeout(150)
                        raw = loc.screenshot(type="jpeg", quality=92)
                        if _is_valid_image_bytes(raw):
                            images.append((f"{idx:03d}.jpg", raw))
                            methods_used.add("اسکرین‌شات DOM")
                            continue
                    except Exception:
                        pass

                missing_urls.append((idx, u))

            # Tier 5: Separate CDN host behind its own Cloudflare Turnstile (like Hivetoon storage or similar CDNs)
            if len(images) < 2 and len(missing_urls) >= 2:
                first_missing_url = missing_urls[0][1]
                if first_missing_url.startswith("http"):
                    cdn_host = urlparse(first_missing_url).netloc.lower()
                    print(f"[smart-browser] images failed on {cdn_host}; trying direct CDN Cloudflare clearance...")
                    try:
                        safe_goto(page, first_missing_url, timeout=45000)
                        cdn_cf_seen, cdn_cf_ok = smart_clear_cloudflare(page, label="cdn", max_attempts=7)
                        if cdn_cf_seen:
                            report["cf_status"] = "عبور موفق از کلودفلر CDN ✅" if cdn_cf_ok else "قفل روی کلودفلر CDN ❌"
                        cdn_images = []
                        for idx, u in missing_urls:
                            if u in captured:
                                ctype, body = captured[u]
                                cdn_images.append((f"{idx:03d}{_detect_image_ext(body, ctype, u)}", body))
                                continue
                            body, ctype = _smart_fetch_in_page(page, u)
                            if body:
                                cdn_images.append((f"{idx:03d}{_detect_image_ext(body, ctype, u)}", body))
                            elif len(cdn_images) == 0 and idx >= 3:
                                break
                        if len(cdn_images) >= 2:
                            images = cdn_images
                            methods_used.add("عبور مستقیم CDN")
                    except Exception as e:
                        print(f"[smart-browser] CDN clearance error: {e}")

            # Tier 6: External curl_cffi with browser cookies / wsrv proxy fallback
            if len(images) < 2 and len(missing_urls) >= 2:
                cookies = {c["name"]: c["value"] for c in page.context.cookies()}
                url_list = [u for _, u in missing_urls if u.startswith("http")]
                ext_imgs, ext_m = smart_download_images_fast(url_list, cur_url, cookies=cookies)
                if len(ext_imgs) >= 2:
                    images = ext_imgs
                    methods_used.add(ext_m or "curl_cffi+Cookies")
                else:
                    # Last resort: wsrv.nl proxy
                    wsrv_imgs = []
                    for idx, u in enumerate(url_list, start=1):
                        try:
                            r = requests.get(
                                f"https://wsrv.nl/?url={quote(u, safe='')}&q=95",
                                headers={"Accept": "image/*,*/*;q=0.8"},
                                timeout=25,
                            )
                            if r.status_code == 200 and _is_valid_image_bytes(r.content):
                                wsrv_imgs.append((f"{idx:03d}{_detect_image_ext(r.content, r.headers.get('content-type', ''), u)}", r.content))
                            elif idx >= 2 and not wsrv_imgs:
                                break
                        except Exception:
                            if idx >= 2 and not wsrv_imgs:
                                break
                    if len(wsrv_imgs) >= 2:
                        images = wsrv_imgs
                        methods_used.add("پروکسی wsrv")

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
    if report.get("dl_method"):
        lines.append(f"📥 <b>روش دریافت:</b> {_smart_escape_html(report['dl_method'])}")
    if report.get("elapsed"):
        lines.append(f"⏱ <b>زمان:</b> {report['elapsed']} ثانیه")
    if report.get("note_fa"):
        lines.append(f"\n💬 <b>توضیح هوش مصنوعی:</b> {_smart_escape_html(report['note_fa'])}")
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
        if not images or len(images) < 2:
            delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
            send_smart_report(CHAPTER_URL, False, len(images or []), report)
            return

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
