import os
import re
import sys
import json
import time
import zipfile
import tempfile
from pathlib import Path
from urllib.parse import urlparse, urljoin

import requests
from bs4 import BeautifulSoup
from curl_cffi import requests as creq

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
ADMIN_CHAT_ID = str(os.environ["ADMIN_CHAT_ID"])
GIST_ID = os.environ["GIST_ID"]
GIST_TOKEN = os.environ["GIST_TOKEN"]

CHAPTER_URL = os.environ.get("CHAPTER_URL", "").strip()
CHAT_ID = (os.environ.get("CHAT_ID") or ADMIN_CHAT_ID).strip()
SERIES_TITLE = os.environ.get("SERIES_TITLE", "").strip()
CHAPTER_LABEL = os.environ.get("CHAPTER_LABEL", "").strip()
CACHE_KEY = os.environ.get("CACHE_KEY", "").strip()

ADMIN_ONLY = False

DOWNLOADS_FILE = "downloads.json"
MAX_ZIP_BYTES = 45 * 1024 * 1024
MAX_CACHE_ENTRIES = 300

GIST_API = f"https://api.github.com/gists/{GIST_ID}"
GIST_HEADERS = {
    "Authorization": f"token {GIST_TOKEN}",
    "Accept": "application/vnd.github+json",
}
TG_BASE = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

PAGE_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

BAD_URL_RE = re.compile(
    r"(?:logo|avatar|icon|favicon|discord|patreon|ko-?fi|paypal|"
    r"banner|thumb|thumbnail|spinner|loading|placeholder|badge|"
    r"emoji|widget|/ads?/|/ads?\.|/_next/static/|\.svg(?:\?|$)|\.gif(?:\?|$))",
    re.I,
)

IMG_EXT_RE = re.compile(r"\.(?:webp|jpe?g|png|avif)(?:\?|$)", re.I)

MIME_EXT = {
    "image/webp": ".webp",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/avif": ".avif",
}


def is_valid_image_url(url):
    return bool(IMG_EXT_RE.search(url) or "/uploads/series/" in url)


def set_github_output(name, value):
    out_path = os.environ.get("GITHUB_OUTPUT")
    if out_path:
        with open(out_path, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def normalize_cache_key(url):
    p = urlparse(url.strip())
    return f"{p.netloc.lower()}{p.path.rstrip('/')}"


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
        items = sorted(
            data.items(),
            key=lambda kv: kv[1].get("updated_at", 0) if isinstance(kv[1], dict) else 0,
            reverse=True,
        )
        data = dict(items[:MAX_CACHE_ENTRIES])

    body = {
        "files": {
            DOWNLOADS_FILE: {
                "content": json.dumps(data, ensure_ascii=False, indent=2)
            }
        }
    }
    r = requests.patch(GIST_API, headers=GIST_HEADERS, json=body, timeout=30)
    r.raise_for_status()


def send_message(chat_id, text):
    requests.post(
        f"{TG_BASE}/sendMessage",
        json={"chat_id": str(chat_id), "text": text},
        timeout=30,
    )


def send_document(chat_id, file_path, caption):
    with open(file_path, "rb") as f:
        r = requests.post(
            f"{TG_BASE}/sendDocument",
            data={"chat_id": str(chat_id), "caption": caption},
            files={"document": (file_path.name, f, "application/zip")},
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


def guess_title_from_url(url):
    parts = [p for p in urlparse(url).path.split("/") if p]
    series_part = ""
    chap_part = ""
    for i, part in enumerate(parts):
        if part.lower() in ("series", "comics", "comic", "manga") and i + 1 < len(parts):
            raw = re.sub(r"-[0-9a-f]{6,}$", "", parts[i + 1], flags=re.I)
            series_part = raw.replace("-", " ").title()
        elif part.lower() in ("chapter", "ch") and i + 1 < len(parts):
            chap_part = f"Chapter {parts[i + 1]}"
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
    """ساخت الگوی مسیر پوشه برای گروه‌بندی صفحات اصلی یک چپتر"""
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


def extract_json_pages(html):
    """استخراج لیست صفحات از دیتای JSON/Next.js داخل HTML"""
    unescaped = html.replace('\\"', '"').replace("\\/", "/")

    # اولویت ۱: آرایه pages شامل آبجکت‌های url و order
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

    # اولویت ۲: آرایه ساده لینک عکس در کلیدهایی مثل pages یا images
    for match in re.finditer(r'"(?:pages|images)"\s*:\s*(\[\s*"https?://[^\]]+\])', unescaped, re.S):
        try:
            arr = json.loads(match.group(1))
        except Exception:
            continue
        if isinstance(arr, list) and len(arr) >= 2:
            urls = [u for u in arr if isinstance(u, str) and u.startswith("http") and not BAD_URL_RE.search(u)]
            if len(urls) >= 2:
                return dedupe_keep_order(urls)

    # اولویت ۳: آبجکت‌های {order, url} برای هر آدرس عکس معتبر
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


def extract_dom_images(html, base_url):
    """استخراج عکس‌های چپتر از تگ‌های img بدون محدودیت به مسیر خاص"""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(["header", "footer", "nav", "aside", "script", "style"]):
        tag.decompose()

    alt_pages = []
    plain_imgs = []

    for img in soup.find_all("img"):
        # کاور مانگاهای پیشنهادی و تبلیغات معمولاً داخل لینک <a> هستند
        if img.find_parent("a"):
            continue
        src = (
            img.get("src")
            or img.get("data-src")
            or img.get("data-lazy-src")
            or img.get("data-original")
            or ""
        ).strip()
        if not src or src.startswith("data:"):
            continue
        full = urljoin(base_url, src)
        if not full.startswith("http") or BAD_URL_RE.search(full):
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
    r = creq.get(url, headers=PAGE_HEADERS, impersonate="chrome124", timeout=30)
    print(f"[fast] status={r.status_code}, len={len(r.text)}")
    if r.status_code != 200:
        return None
    soup = BeautifulSoup(r.text[:4000], "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else "(no title)"
    print(f"[fast] title={title[:80]}")
    return r.text


def fetch_browser_data(url):
    from camoufox.sync_api import Camoufox

    with Camoufox(headless=True, geoip=True) as browser:
        page = browser.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000)

        # اسکرول کامل تا انتهای صفحه برای لود شدن نوارهای بلند (مثل Omega Scans)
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
                const samples = [];
                for (const img of allImgs) {
                    const src = img.currentSrc || img.src || img.getAttribute('data-src') || '';
                    if (samples.length < 8 && src) {
                        samples.push({src: src.slice(0, 120), w: img.naturalWidth, h: img.naturalHeight, inA: !!img.closest('a')});
                    }
                    if (!src || src.startsWith('data:')) continue;
                    if (img.closest('a, header, footer, nav, aside')) continue;
                    if (img.naturalWidth >= 450 && img.naturalHeight >= 80) {
                        wide.push(src);
                    }
                }
                return { total: allImgs.length, wide, samples };
            }"""
        )

        html = page.content()
        cookies = {c["name"]: c["value"] for c in page.context.cookies()}
        page.close()

        print(f"[browser] title={title[:80]}")
        print(f"[browser] total_imgs={js_info['total']}, wide_imgs={len(js_info['wide'])}")
        for s in js_info["samples"][:5]:
            print(f"[browser] sample: w={s['w']} h={s['h']} inA={s['inA']} url={s['src']}")

        wide_clean = dedupe_keep_order([u for u in js_info["wide"] if not BAD_URL_RE.search(u)])
        if len(wide_clean) >= 2:
            best = pick_best_cluster(wide_clean)
            if len(best) >= 2:
                wide_clean = best
        return html, wide_clean, cookies


def download_all_images(img_urls, referer, cookies=None):
    session = creq.Session(impersonate="chrome124")
    if cookies:
        session.cookies.update(cookies)

    parsed_ref = urlparse(referer)
    headers = {
        "Referer": referer,
        "Origin": f"{parsed_ref.scheme}://{parsed_ref.netloc}",
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    downloaded = []
    for idx, url in enumerate(img_urls, start=1):
        content = None
        ext = ".webp"
        for attempt in range(3):
            try:
                r = session.get(url, headers=headers, timeout=30)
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
            time.sleep(1 + attempt)

        if content:
            downloaded.append((f"{idx:03d}{ext}", content))

    return downloaded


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


def main():
    use_browser = "--browser" in sys.argv

    if not CHAPTER_URL:
        print("CHAPTER_URL is empty.")
        sys.exit(1)

    if ADMIN_ONLY and str(CHAT_ID) != ADMIN_CHAT_ID:
        send_message(CHAT_ID, "این قابلیت فعلاً فقط برای مدیر فعال است.")
        return

    cache_key = CACHE_KEY or normalize_cache_key(CHAPTER_URL)
    downloads = load_downloads()

    cached = downloads.get(cache_key)
    if isinstance(cached, dict) and cached.get("status") == "done" and cached.get("file_ids"):
        for fid in cached["file_ids"]:
            requests.post(
                f"{TG_BASE}/sendDocument",
                json={"chat_id": str(CHAT_ID), "document": fid},
                timeout=30,
            )
        return

    cookies = None
    img_urls = []

    if use_browser:
        html, wide_imgs, cookies = fetch_browser_data(CHAPTER_URL)
        if len(wide_imgs) >= 2:
            img_urls = wide_imgs
        elif html:
            img_urls = extract_json_pages(html) or extract_dom_images(html, CHAPTER_URL)
    else:
        html = fetch_html_fast(CHAPTER_URL)
        if html:
            img_urls = extract_json_pages(html) or extract_dom_images(html, CHAPTER_URL)
            if not img_urls:
                soup = BeautifulSoup(html, "html.parser")
                all_imgs = [img.get("src") or img.get("data-src") or "" for img in soup.find_all("img")]
                print(f"[fast] total_imgs={len(all_imgs)}, samples={all_imgs[:5]}")

    if len(img_urls) < 2:
        if not use_browser:
            print("Fast method did not find enough images; triggering browser fallback.")
            set_github_output("need_browser", "true")
            return
        if cache_key in downloads and downloads[cache_key].get("status") == "pending":
            del downloads[cache_key]
            save_downloads(downloads)
        send_message(CHAT_ID, "❌ نتوانستم صفحات این چپتر را استخراج کنم.")
        sys.exit(1)

    print(f"Found {len(img_urls)} chapter pages. First: {img_urls[0][:100]}")
    images = download_all_images(img_urls, CHAPTER_URL, cookies=cookies)
    if len(images) < 2:
        if cache_key in downloads and downloads[cache_key].get("status") == "pending":
            del downloads[cache_key]
            save_downloads(downloads)
        send_message(CHAT_ID, "❌ دانلود تصاویر چپتر ناموفق بود.")
        sys.exit(1)

    guessed_series, guessed_chap = guess_title_from_url(CHAPTER_URL)
    title = SERIES_TITLE or guessed_series
    chap = CHAPTER_LABEL or guessed_chap
    base_name = clean_filename(f"{title}_{chap}")

    file_ids = []
    with tempfile.TemporaryDirectory() as tmp_dir:
        zip_paths = build_zip_parts(images, base_name, tmp_dir)
        total_parts = len(zip_paths)
        for i, zpath in enumerate(zip_paths, start=1):
            part_note = f" (پارت {i} از {total_parts})" if total_parts > 1 else ""
            caption = f"📥 {title}\n{chap}{part_note}\n🖼 {len(images)} صفحه"
            fid = send_document(CHAT_ID, zpath, caption)
            file_ids.append(fid)

    downloads[cache_key] = {
        "status": "done",
        "file_ids": file_ids,
        "pages": len(images),
        "title": f"{title} - {chap}",
        "updated_at": int(time.time()),
    }
    save_downloads(downloads)
    print(f"Done! Sent {len(file_ids)} ZIP part(s) with {len(images)} pages.")


if __name__ == "__main__":
    main()
