import io
import os
import re
import sys
import json
import math
import time
import zipfile
import tempfile
from pathlib import Path
from urllib.parse import urlparse, urljoin

import requests
from PIL import Image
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
STITCH_WIDTH = os.environ.get("STITCH_WIDTH", "").strip()
SOURCE_CACHE_KEY = os.environ.get("SOURCE_CACHE_KEY", "").strip()
CLEANUP_MSG_IDS = os.environ.get("CLEANUP_MSG_IDS", "").strip()
CHAPTER_RANGE = os.environ.get("CHAPTER_RANGE", "").strip()

ADMIN_ONLY = False

DOWNLOADS_FILE = "downloads.json"
MAX_ZIP_BYTES = 45 * 1024 * 1024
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


def build_chapter_url(base_url, ch_num):
    clean_num = str(ch_num).strip()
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


def send_message(chat_id, text):
    requests.post(
        f"{TG_BASE}/sendMessage",
        json={"chat_id": str(chat_id), "text": text},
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


def send_document(chat_id, file_path, caption, reply_markup=None):
    form_data = {"chat_id": str(chat_id), "caption": caption}
    if reply_markup:
        form_data["reply_markup"] = json.dumps(reply_markup, ensure_ascii=False)
    with open(file_path, "rb") as f:
        r = requests.post(
            f"{TG_BASE}/sendDocument",
            data=form_data,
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
        low = part.lower()
        if low in ("series", "comics", "comic", "manga") and i + 1 < len(parts):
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


def extract_dom_images(html, base_url):
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all(["header", "footer", "nav", "aside", "script", "style"]):
        tag.decompose()

    alt_pages = []
    plain_imgs = []

    for img in soup.find_all("img"):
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
    try:
        r = creq.get(url, headers=PAGE_HEADERS, impersonate="chrome124", timeout=30)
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
        except Exception:
            pass

    page.on("response", handle_response)
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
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

        if len(target_urls) >= 2:
            parsed_ref = urlparse(url)
            req_headers = {
                "Referer": url,
                "Origin": f"{parsed_ref.scheme}://{parsed_ref.netloc}",
                "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            }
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
                        resp = page.context.request.get(img_url, headers=req_headers, timeout=30000)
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


def stitch_images_balanced(images, target_width=0):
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
    N = max(1, round(total / STITCH_TARGET_HEIGHT))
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


def deliver_and_cache(downloads, ch_url, item_cache_key, title, chap, images, is_stitch, target_width):
    base_name = clean_filename(f"{title}_{chap}")
    if is_stitch:
        stitched_imgs, final_w, _ = stitch_images_balanced(images, target_width=target_width)
        w_tag = f"{final_w}px" if target_width > 0 else "orig"
        out_base = f"{base_name}_stitched_{w_tag}"
        file_ids = []
        with tempfile.TemporaryDirectory() as tmp_dir:
            zip_paths = build_zip_parts(stitched_imgs, out_base, tmp_dir)
            total_parts = len(zip_paths)
            for i, zpath in enumerate(zip_paths, start=1):
                part_note = f" (پارت {i} از {total_parts})" if total_parts > 1 else ""
                caption = (
                    f"✂️ {title}\n{chap}{part_note}\n"
                    f"🖼 {len(stitched_imgs)} صفحه متوازن • عرض {final_w}px"
                )
                fid = send_document(CHAT_ID, zpath, caption)
                file_ids.append(fid)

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


def run_batch(use_browser, is_stitch, target_width):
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

            if not images:
                html = fetch_html_fast(ch_url)
                if html:
                    img_urls = extract_json_pages(html) or extract_dom_images(html, ch_url)
                    if len(img_urls) >= 2:
                        images = download_all_images(img_urls, ch_url)

            if not images or len(images) < 2:
                need_browser_chs.append(ch_num)
                continue

            deliver_and_cache(downloads, ch_url, item_key, title, f"Chapter {ch_num}", images, is_stitch, target_width)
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

    # مرورگر (فقط یک‌بار باز می‌شود برای تمام چپترهای باقی‌مانده)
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
                    deliver_and_cache(downloads, ch_url, item_key, title, f"Chapter {ch_num}", images, is_stitch, target_width)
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
    is_stitch = STITCH_WIDTH != ""
    target_width = int(STITCH_WIDTH) if is_stitch and STITCH_WIDTH.isdigit() else 0

    if ADMIN_ONLY and str(CHAT_ID) != ADMIN_CHAT_ID:
        send_message(CHAT_ID, "این قابلیت فعلاً فقط برای مدیر فعال است.")
        return

    if CHAPTER_RANGE:
        run_batch(use_browser, is_stitch, target_width)
        return

    if not CHAPTER_URL and not is_stitch:
        print("CHAPTER_URL is empty.")
        sys.exit(1)

    cache_key = CACHE_KEY or normalize_cache_key(CHAPTER_URL)
    downloads = load_downloads()

    cached = downloads.get(cache_key)
    if isinstance(cached, dict) and cached.get("status") == "done" and cached.get("file_ids"):
        send_cached_entry(cached, is_stitch)
        delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
        return

    images = None

    if is_stitch and SOURCE_CACHE_KEY:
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
            if cache_key in downloads and downloads[cache_key].get("status") == "pending":
                del downloads[cache_key]
                save_downloads(downloads)
            send_message(CHAT_ID, "❌ فایل اصلی بالای ۲۰ مگابایت است و لینک چپتر در کش ثبت نشده. لطفاً یک‌بار دیگر «دانلود چپتر» را بزن.")
            sys.exit(1)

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
            if cache_key in downloads and downloads[cache_key].get("status") == "pending":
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
            if cache_key in downloads and downloads[cache_key].get("status") == "pending":
                del downloads[cache_key]
                save_downloads(downloads)
            send_message(CHAT_ID, "❌ دانلود تصاویر چپتر ناموفق بود.")
            sys.exit(1)

    guessed_series, guessed_chap = guess_title_from_url(CHAPTER_URL) if CHAPTER_URL.startswith("http") else ("Manga", "Chapter")
    title = SERIES_TITLE or guessed_series
    chap = CHAPTER_LABEL or guessed_chap

    deliver_and_cache(downloads, CHAPTER_URL, cache_key, title, chap, images, is_stitch, target_width)
    delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
    print(f"Done! Delivered {title} - {chap}.")


if __name__ == "__main__":
    main()
