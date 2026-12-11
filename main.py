import os
import re
import json
import time
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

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
}
TG_BASE = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
TG_FILE = f"https://api.telegram.org/file/bot{TELEGRAM_TOKEN}"

SITE_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

CHAPTER_RE = re.compile(
    r"(?<![a-z])(?:chapter|chap|ch|episode|ep)[\s\-_.:#/]*(\d{1,5}(?:\.\d+)?)(?!\d)",
    re.I,
)

PAID_RE = re.compile(
    r"\b(?:lock(?:ed)?|coins?|premium|paywall|early[\s_-]*access)\b"
    r"|\bunlocks?\s+in\b"
    r"|data-locked\s*=\s*[\"']true[\"']|data-paid\s*=\s*[\"']true[\"']"
    r"|data-price\s*=\s*[\"'][1-9]"
    r"|asura\+|lucide-lock|fa-lock|bi-lock|bi-coin|fa-coins?"
    r"|\U0001F512|\U0001FA99",
    re.I,
)

OPEN_RE = re.compile(r"[\w-]*(?:unlocked|lock[\w-]*open)[\w-]*", re.I)
HREF_RE = re.compile(r'\bhref\s*=\s*["\'][^"\']*["\']', re.I)

ASURA_ROW_PAID_RE = re.compile(
    r"\b(?:early[\s_-]*access|lock(?:ed)?|coins?|tokens?|premium|paywall|paid|vip)\b"
    r"|\bunlocks?\s+in\b"
    r"|becomes\s+free\s+for\s+everyone"
    r"|available\s+early\s+for\s+asura"
    r"|asura\+|lucide-lock|fa-lock|bi-lock|bi-coin|fa-coins?|icon-lock|lock-icon"
    r"|data-locked\s*=\s*[\"']true[\"']|data-paid\s*=\s*[\"']true[\"']"
    r"|data-early-?access\s*=\s*[\"']true[\"']|data-price\s*=\s*[\"'][1-9]"
    r"|M7\s+11V7a5\s+5|M16\.5\s+10\.5V6\.75|M12\s+1\.5a5\.25|M6\s+10V8a6\s+6|M8\s+11V7a4\s+4"
    r"|\U0001F512|\U0001FA99|\U0001F4B0|\U0001F48E|\U0001F451",
    re.I,
)

ASURA_PAGE_PAYWALL_RE = re.compile(
    r"this\s+chapter\s+is\s+available\s+early"
    r"|becomes\s+free\s+for\s+everyone"
    r"|will\s+become\s+free\s+for\s+all\s+readers"
    r"|unlock\s+with\s+tokens?"
    r"|claim\s+\d+\s+free\s+token"
    r"|this\s+chapter\s+is\s+locked"
    r"|available\s+early\s+for\s+asura\+?"
    r"|\bunlocks?\s+in\s+\d+\s*[dhms]",
    re.I,
)

ASURA_SHORTCUT_RE = re.compile(
    r"^(?:first\s*chapter|latest\s*chapter|continue\s*reading|read\s*offline|"
    r"read\s*first|read\s*latest|start\s*reading|bookmark)$",
    re.I,
)

ASURA_BAD_IMG_RE = re.compile(
    r"(?:logo|avatar|icon|favicon|discord|patreon|ko-?fi|paypal|"
    r"banner|thumb|thumbnail|spinner|loading|placeholder|badge|"
    r"emoji|widget|/ads?/|/ads?\.|/_next/static/|blank\.|pixel\.|"
    r"\.svg(?:\?|$)|\.gif(?:\?|$))",
    re.I,
)

ASURA_IMG_EXT_RE = re.compile(r"\.(?:webp|jpe?g|png|avif)(?:\?|$)", re.I)

THUNDER_PAID_RE = re.compile(
    r"(?<![a-z])(?:lock(?:ed)?|coins?|premium|paywall|early[\s_-]*access|"
    r"vip|paid)(?![a-z])"
    r"|data-price\s*=\s*[\"'][1-9]"
    r"|fa-lock|fa-coins?|bi-lock|bi-coin|lucide-lock|"
    r"\U0001F512|\U0001FA99|\U0001F4B0|\U0001F48E|\U0001F451",
    re.I,
)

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


def norm(s):
    return unicodedata.normalize("NFKC", str(s or ""))


def looks_paid(text):
    cleaned = HREF_RE.sub("", str(text))
    return bool(PAID_RE.search(OPEN_RE.sub(" ", cleaned)))


def is_asura_url(url):
    try:
        host = urlparse(str(url or "")).netloc.lower()
        return "asura" in host
    except Exception:
        return False


def extract_chapter_number(label):
    m = CHAPTER_RE.search(norm(label))
    if not m:
        return None
    try:
        return float(m.group(1))
    except Exception:
        return None


def load_state():
    r = requests.get(GIST_API, headers=GIST_HEADERS, timeout=30)
    r.raise_for_status()
    files = r.json()["files"]

    if STATE_FILE not in files:
        return {"series": {}, "subscribers": [], "tg_update_offset": None}

    state = json.loads(files[STATE_FILE]["content"])
    state.setdefault("series", {})
    state.setdefault("subscribers", [])
    state.setdefault("tg_update_offset", None)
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


def send_message(chat_id, text):
    r = requests.post(
        f"{TG_BASE}/sendMessage",
        json={"chat_id": str(chat_id), "text": text},
        timeout=30,
    )
    data = r.json()
    if not data.get("ok"):
        if data.get("error_code") in (400, 403):
            return "remove"
        return "error"
    return "ok"


def send_photo(chat_id, photo_file_id, caption):
    r = requests.post(
        f"{TG_BASE}/sendPhoto",
        json={
            "chat_id": str(chat_id),
            "photo": photo_file_id,
            "caption": caption,
        },
        timeout=30,
    )

    data = r.json()

    if not data.get("ok"):
        if data.get("error_code") in (400, 403):
            return "remove"
        return "error"

    return "ok"


def send_long(chat_id, text):
    limit = 3500
    while text:
        part = text[:limit]
        text = text[limit:]
        send_message(chat_id, part)
        time.sleep(0.2)


def broadcast(subscribers, text):
    dead = []
    for chat_id in subscribers:
        if send_message(chat_id, text) == "remove":
            dead.append(str(chat_id))
        time.sleep(0.05)
    return dead


def tg_post(method, payload):
    r = requests.post(f"{TG_BASE}/{method}", json=payload, timeout=30)
    data = r.json()
    if data.get("ok"):
        return "ok"
    desc = str(data.get("description", "")).lower()
    if data.get("error_code") == 403 or "chat not found" in desc:
        return "remove"
    return "error"


DOWNLOAD_SITES = (
    "asura",
    "omega",
    "vortex",
    "templetoons",
    "templecomic",
    "naver",
    "thunderscans",
    "rawkuma",
    "asterscans",
    "kingofshojo",
    "gomuraw",
)


def chapter_buttons(url):
    rows = [
        [{"text": "📖 مطالعه", "url": url}]
    ]
    host = urlparse(url).netloc.lower()
    if any(site in host for site in DOWNLOAD_SITES):
        if "rawkuma" in host:
            rows.append([
                {"text": "📥 دانلود چپتر", "callback_data": "dl:asura"},
            ])
        else:
            rows.append([
                {"text": "📥 دانلود چپتر", "callback_data": "dl:asura"},
                {"text": "🔍 سرچ چپتر", "callback_data": "search:ch"},
            ])
    else:
        rows.append([
            {"text": "📩 درخواست آپلود به ادمین", "callback_data": "req:start"},
        ])
    return {"inline_keyboard": rows}



def broadcast_chapter(subscribers, text, poster_file_id=None, url=None):
    dead = []
    markup = chapter_buttons(url) if url else None

    for chat_id in subscribers:
        payload = {"chat_id": str(chat_id)}
        if markup:
            payload["reply_markup"] = markup

        result = "error"

        if poster_file_id:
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


def slugify(text):
    text = norm(text).lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "series"


def make_key(title, url):
    m = re.search(r"title(?:Id|_no)=(\d+)", url)
    if m:
        return slugify(title) + "-" + m.group(1)
    path = urlparse(url).path.rstrip("/")
    last = path.split("/")[-1] if path else ""
    if last and last.lower() not in ("rss", "feed", "list", "detail"):
        return slugify(last)
    return slugify(title)


# ==================== AsuraScans Dedicated Free-Chapter Logic ====================

def _asura_format_num(num_str):
    try:
        val = float(num_str)
        return str(int(val)) if val.is_integer() else f"{val:g}"
    except Exception:
        return str(num_str).strip()


def _asura_parse_future_ts(raw_val):
    """Return True if raw_val is a timestamp strictly in the future."""
    if raw_val is None:
        return False
    now_ts = time.time()
    s = str(raw_val).strip().strip('"').strip("'")
    if not s or s.lower() in ("null", "none", "false", "0"):
        return False
    if re.fullmatch(r"\d{10,13}", s):
        ts = float(s)
        if ts > 1e12:
            ts /= 1000.0
        return ts > (now_ts + 30)
    try:
        iso = s.replace("Z", "+00:00").replace(" ", "T")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp() > (now_ts + 30)
    except Exception:
        return False


def _asura_extract_embedded_paid_nums(html):
    """Detect locked / early-access chapter numbers from inline JSON / Next.js scripts."""
    paid_nums = set()
    unescaped = str(html or "").replace('\\"', '"').replace("\\/", "/")

    true_lock_re = re.compile(
        r'"(?:is_?early_?access|early_?access|earlyAccess|is_?locked|locked|isLocked|'
        r'is_?premium|premium|isPremium|requires_?premium|premium_?only|asura_?plus|'
        r'is_?paid|paid|isPaid)"\s*:\s*true\b',
        re.I,
    )
    false_free_re = re.compile(
        r'"(?:is_?free|free|isFree|is_?public|isPublic|is_?unlocked|unlocked)"\s*:\s*false\b',
        re.I,
    )
    price_re = re.compile(
        r'"(?:price|coin_?price|coins|token_?price|tokens|cost|unlock_?price|unlock_?tokens)"\s*:\s*[1-9]\d*',
        re.I,
    )
    ts_re = re.compile(
        r'"(?:unlock_?at|unlocks_?at|unlockAt|unlocksAt|free_?at|freeAt|'
        r'public_?at|publicAt|early_?access_?until|earlyAccessUntil|early_?access_?ends_?at)"\s*:\s*"?([^",}\]]+)"?',
        re.I,
    )
    num_re = re.compile(
        r'"(?:chapter_?number|chapter_?num|chap_?num|number|name|slug|title)"\s*:\s*"?(?:chapter[\s\-_]*)?(\d{1,5}(?:\.\d+)?)"?(?=[\s,}"\'])',
        re.I,
    )

    for obj_m in re.finditer(r"\{[^{}]{8,900}\}", unescaped):
        chunk = obj_m.group(0)
        is_paid = bool(
            true_lock_re.search(chunk)
            or false_free_re.search(chunk)
            or price_re.search(chunk)
        )
        if not is_paid:
            for tm in ts_re.finditer(chunk):
                if _asura_parse_future_ts(tm.group(1)):
                    is_paid = True
                    break
        if is_paid:
            nm = num_re.search(chunk)
            if nm:
                try:
                    paid_nums.add(float(nm.group(1)))
                except Exception:
                    pass

    return paid_nums


def _asura_row_has_lock_icon(container):
    if not container:
        return False
    for svg in container.find_all("svg"):
        svg_html = OPEN_RE.sub(" ", str(svg))
        if ASURA_ROW_PAID_RE.search(svg_html):
            return True
        classes = " ".join(svg.get("class") or []).lower()
        parent_cls = " ".join((svg.parent.get("class") or []) if svg.parent else []).lower()
        aria = (svg.get("aria-label") or svg.get("data-lucide") or "").lower()
        combined = f"{classes} {parent_cls} {aria}"
        if any(tok in combined for tok in ("lock", "coin", "token", "amber", "yellow", "orange", "gold", "premium")):
            return True
    return False


def _asura_row_looks_paid(row_el, href):
    if not href or href == "#" or href.lower().startswith("javascript:"):
        return True
    raw_html = HREF_RE.sub("", str(row_el))
    if ASURA_ROW_PAID_RE.search(OPEN_RE.sub(" ", raw_html)):
        return True
    if _asura_row_has_lock_icon(row_el):
        return True
    return False


def _asura_find_row_container(el, num_val):
    """Walk up to 4 ancestors to capture the exact chapter row without merging neighboring chapters."""
    row = el
    cur = el.parent
    for _ in range(4):
        if not cur or cur.name in ("body", "html", "main", "ul", "ol", "table", "tbody", "section"):
            break
        txt = norm(cur.get_text(" ", strip=True))
        if len(txt) > 450:
            break
        found_nums = set()
        for m in CHAPTER_RE.finditer(txt):
            try:
                found_nums.add(float(m.group(1)))
            except Exception:
                pass
        if len(found_nums) > 1 or (found_nums and num_val not in found_nums):
            break
        row = cur
        cur = cur.parent
    return row


def _asura_collect_candidates(html, base_url):
    soup = BeautifulSoup(norm(html), "html.parser")
    embedded_paid = _asura_extract_embedded_paid_nums(html)
    slug = urlparse(base_url).path.rstrip("/").split("/")[-1].lower()
    by_num = {}

    def register(num_val, num_str, full_url, is_paid):
        clean_num = _asura_format_num(num_str)
        existing = by_num.get(num_val)
        if existing:
            existing["paid"] = existing["paid"] or is_paid
            if existing["url"] == base_url and full_url != base_url:
                existing["url"] = full_url
        else:
            by_num[num_val] = {
                "num_val": num_val,
                "num_str": clean_num,
                "chapter": f"Chapter {clean_num}",
                "url": full_url,
                "paid": is_paid,
            }

    for a in soup.find_all("a"):
        a_text = norm(a.get_text(" ", strip=True))
        if ASURA_SHORTCUT_RE.match(a_text):
            continue

        href = (a.get("href") or "").strip()
        low = href.lower()
        if href and href != "#" and not low.startswith("javascript:"):
            if slug and len(slug) >= 4 and slug not in low and "chapter" not in low:
                continue

        m = CHAPTER_RE.search(a_text) or CHAPTER_RE.search(href)
        if not m:
            continue

        try:
            num_val = float(m.group(1))
        except Exception:
            continue

        row_el = _asura_find_row_container(a, num_val)
        is_paid = (num_val in embedded_paid) or _asura_row_looks_paid(row_el, href)
        full_url = urljoin(base_url, href) if href and href != "#" and not low.startswith("javascript:") else base_url
        register(num_val, m.group(1), full_url, is_paid)

    for el in soup.find_all(["li", "div", "button"]):
        if el.find("a"):
            continue
        el_text = norm(el.get_text(" ", strip=True))
        if not el_text or len(el_text) > 320 or ASURA_SHORTCUT_RE.match(el_text):
            continue
        matches = list(CHAPTER_RE.finditer(el_text))
        if not matches:
            continue
        distinct_nums = set()
        for m in matches:
            try:
                distinct_nums.add(float(m.group(1)))
            except Exception:
                pass
        if len(distinct_nums) != 1:
            continue
        num_val = next(iter(distinct_nums))
        if (num_val in embedded_paid) or _asura_row_looks_paid(el, "#"):
            register(num_val, matches[0].group(1), base_url, True)

    for pnum in embedded_paid:
        if pnum in by_num:
            by_num[pnum]["paid"] = True

    cands = list(by_num.values())
    cands.sort(key=lambda x: x["num_val"], reverse=True)
    return cands


def _asura_count_chapter_images(html):
    unescaped = str(html or "").replace('\\"', '"').replace("\\/", "/")
    urls = set()

    for m in re.finditer(r'"pages"\s*:\s*(\[\s*\{.*?\}\s*\])', unescaped, re.S):
        try:
            arr = json.loads(m.group(1))
        except Exception:
            continue
        if isinstance(arr, list):
            for item in arr:
                if isinstance(item, dict) and isinstance(item.get("url"), str):
                    u = item["url"]
                    if u.startswith("http") and not ASURA_BAD_IMG_RE.search(u):
                        urls.add(u)

    if len(urls) >= 2:
        return len(urls)

    for m in re.finditer(r'"url"\s*:\s*"(https?://[^"]+)"', unescaped):
        u = m.group(1)
        if (ASURA_IMG_EXT_RE.search(u) or "/storage/media/" in u or "/uploads/" in u) and not ASURA_BAD_IMG_RE.search(u):
            if "cover" not in u.lower() and "poster" not in u.lower():
                urls.add(u)

    if len(urls) >= 2:
        return len(urls)

    soup = BeautifulSoup(str(html or ""), "html.parser")
    for tag in soup.find_all(["header", "footer", "nav", "aside", "script", "style"]):
        tag.decompose()
    for img in soup.find_all("img"):
        if img.find_parent("a"):
            continue
        alt = (img.get("alt") or "").lower()
        src = (img.get("data-src") or img.get("src") or "").strip()
        if not src or src.startswith("data:") or ASURA_BAD_IMG_RE.search(src):
            continue
        if "chapter" in alt or "page" in alt or "/storage/media/" in src.lower():
            urls.add(src)

    return len(urls)


def _asura_chapter_html_status(html, expected_num):
    """Inspect a fetched Asura chapter page and return 'free', 'paid', or 'unknown'."""
    soup = BeautifulSoup(norm(html), "html.parser")
    title = soup.title.get_text(" ", strip=True).lower() if soup.title else ""
    if any(x in title for x in ("just a moment", "attention required", "access denied", "security check")):
        return "unknown"

    embedded_paid = _asura_extract_embedded_paid_nums(html)
    if expected_num in embedded_paid:
        return "paid"

    for tag in soup.find_all(["header", "footer", "nav", "script", "style"]):
        tag.decompose()
    body_text = norm(soup.get_text(" ", strip=True))

    if ASURA_PAGE_PAYWALL_RE.search(body_text):
        return "paid"

    img_count = _asura_count_chapter_images(html)
    if img_count >= 2:
        return "free"

    if re.search(r"\bearly\s+access\b", body_text, re.I) and re.search(r"\b(?:premium|tokens?|asura\+)\b", body_text, re.I):
        return "paid"

    return "unknown"


def _asura_verify_chapter_fast(session, ch_url, expected_num, referer):
    try:
        r = session.get(
            ch_url,
            headers={**SITE_HEADERS, "Referer": referer},
            timeout=25,
        )
        if r.status_code in (401, 402, 403):
            if r.text and ASURA_PAGE_PAYWALL_RE.search(norm(r.text)):
                return "paid"
            return "unknown"
        if r.status_code != 200 or not r.text:
            return "unknown"
        return _asura_chapter_html_status(r.text, expected_num)
    except Exception:
        return "unknown"


def _asura_verify_chapter_browser(page, ch_url, expected_num):
    try:
        page.goto(ch_url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(4500)
        html = page.content()
        status = _asura_chapter_html_status(html, expected_num)
        if status in ("free", "paid"):
            return status

        wide_count = page.evaluate(
            """() => {
                let count = 0;
                for (const img of document.querySelectorAll('img')) {
                    if (img.closest('a, header, footer, nav, aside')) continue;
                    if (img.complete && img.naturalWidth >= 400 && img.naturalHeight >= 150) {
                        count++;
                    }
                }
                return count;
            }"""
        )
        return "free" if wide_count >= 2 else "paid"
    except Exception:
        return "paid"


def m_asura_html(series):
    from curl_cffi import requests as creq

    session = creq.Session(impersonate="chrome124")
    r = session.get(series["url"], headers=SITE_HEADERS, timeout=30)
    if r.status_code != 200 or not r.text:
        return None

    free_only = series.get("free_only", True)
    cands = _asura_collect_candidates(r.text, series["url"])
    if not cands:
        return None

    if free_only:
        cands = [c for c in cands if not c["paid"]]
        if not cands:
            return None

    old_num = extract_chapter_number(series.get("last_chapter"))

    for cand in cands[:6]:
        if not free_only:
            return {"chapter": cand["chapter"], "url": cand["url"]}

        if old_num is not None and cand["num_val"] <= old_num:
            return {"chapter": cand["chapter"], "url": cand["url"]}

        if cand["url"] == series["url"]:
            continue

        verdict = _asura_verify_chapter_fast(session, cand["url"], cand["num_val"], series["url"])
        if verdict == "free":
            return {"chapter": cand["chapter"], "url": cand["url"]}
        if verdict == "unknown":
            return None

    return None


def m_asura_browser(series, page):
    free_only = series.get("free_only", True)
    old_num = extract_chapter_number(series.get("last_chapter"))
    title = ""

    for attempt in range(3):
        page.goto(series["url"], wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000 + attempt * 7000)
        title = page.title()
        cands = _asura_collect_candidates(page.content(), series["url"])
        if not cands:
            continue

        if free_only:
            cands = [c for c in cands if not c["paid"]]
            if not cands:
                continue

        for cand in cands[:6]:
            if not free_only:
                return {"chapter": cand["chapter"], "url": cand["url"]}

            if old_num is not None and cand["num_val"] <= old_num:
                return {"chapter": cand["chapter"], "url": cand["url"]}

            if cand["url"] == series["url"]:
                continue

            verdict = _asura_verify_chapter_browser(page, cand["url"], cand["num_val"])
            if verdict == "free":
                return {"chapter": cand["chapter"], "url": cand["url"]}

    raise Exception("no free asura chapters, page title: " + title[:40])


# ==================== Other Sites Logic ====================

def parse_thunderscans_chapters(html, base_url, free_only=True):
    soup = BeautifulSoup(norm(html), "html.parser")
    container = (
        soup.select_one("#chapterlist")
        or soup.select_one(".eplister")
        or soup.select_one("ul.clstyle")
    )
    if not container:
        return None

    cands = []
    for li in container.find_all("li"):
        a = None
        for link in li.find_all("a"):
            cls = " ".join(link.get("class") or []).lower()
            if "dload" in cls:
                continue
            a = link
            break
        if not a:
            continue

        href = (a.get("href") or "").strip()
        num = None
        data_num = (li.get("data-num") or "").strip()
        if data_num and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]+)?", data_num):
            num = data_num

        chap_el = li.select_one(".chapternum")
        chap_text = (
            norm(chap_el.get_text(" ", strip=True))
            if chap_el
            else norm(a.get_text(" ", strip=True))
        )
        if not num:
            m = CHAPTER_RE.search(chap_text) or CHAPTER_RE.search(href)
            if not m:
                continue
            num = m.group(1)

        li_html_no_href = THUNDER_HREF_RE.sub("", str(li))
        paid = bool(
            THUNDER_PAID_RE.search(THUNDER_OPEN_RE.sub(" ", li_html_no_href))
        )

        if not paid and (
            not href or href == "#" or href.lower().startswith("javascript:")
        ):
            paid = True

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

        full_url = urljoin(base_url, href) if href and href != "#" else base_url
        cands.append((float(num), num, full_url, paid))

    if not cands:
        return None

    if free_only and any(not c[3] for c in cands):
        cands = [c for c in cands if not c[3]]

    best = max(cands, key=lambda x: x[0])
    return {"chapter": f"Chapter {best[1]}", "url": best[2]}


def parse_chapters(html, base_url, free_only=True):
    if "thunderscans" in urlparse(base_url).netloc.lower():
        res = parse_thunderscans_chapters(html, base_url, free_only=free_only)
        if res:
            return res

    soup = BeautifulSoup(norm(html), "html.parser")
    slug = urlparse(base_url).path.rstrip("/").split("/")[-1].lower()
    by_num = {}

    for a in soup.find_all("a"):
        href = (a.get("href") or "").strip()
        low = href.lower()
        if slug and len(slug) >= 4 and slug not in low and "chapter" not in low:
            continue

        row_el = a
        if a.parent and a.parent.name in ("li", "div", "article", "tr"):
            if len(a.parent.find_all("a")) <= 2:
                row_el = a.parent

        a_text = norm(a.get_text(" ", strip=True))
        row_text = norm(row_el.get_text(" ", strip=True))
        m = CHAPTER_RE.search(a_text) or CHAPTER_RE.search(row_text) or CHAPTER_RE.search(href)
        if not m:
            continue

        num = m.group(1)
        num_val = float(num)
        is_paid = (
            not href
            or href == "#"
            or low.startswith("javascript:")
            or looks_paid(str(row_el))
        )
        full_url = urljoin(base_url, href) if href and href != "#" and not low.startswith("javascript:") else base_url

        existing = by_num.get(num_val)
        if existing:
            existing[3] = existing[3] or is_paid
            if existing[2] == base_url and full_url != base_url:
                existing[2] = full_url
        else:
            by_num[num_val] = [num_val, num, full_url, is_paid]

    if by_num:
        for el in soup.find_all(["li", "div", "button"]):
            if el.find("a") or len(el.find_all(["li", "div"])) > 6:
                continue
            el_text = norm(el.get_text(" ", strip=True))
            if len(el_text) > 200:
                continue
            m = CHAPTER_RE.search(el_text)
            if not m:
                continue
            num_val = float(m.group(1))
            if num_val in by_num and looks_paid(str(el)):
                by_num[num_val][3] = True

    cands = [tuple(v) for v in by_num.values()]
    if not cands:
        return None

    if free_only and any(not c[3] for c in cands):
        cands = [c for c in cands if not c[3]]

    best = max(cands, key=lambda x: x[0])
    return {"chapter": f"Chapter {best[1]}", "url": best[2]}


def m_rss(series):
    feed = feedparser.parse(series["url"])
    if not feed.entries:
        return None
    latest = feed.entries[0]
    return {"chapter": latest.title, "url": latest.link}


def m_rss_guess(series):
    base = series["url"].rstrip("/")
    for suffix in ("/feed", "/feed/"):
        feed = feedparser.parse(base + suffix)
        if feed.entries:
            latest = feed.entries[0]
            return {"chapter": latest.title, "url": latest.link}
    return None


def m_html(series):
    from curl_cffi import requests as creq
    r = creq.get(
        series["url"],
        headers=SITE_HEADERS,
        impersonate="chrome124",
        timeout=30,
    )
    if r.status_code != 200:
        return None
    return parse_chapters(r.text, series["url"], series.get("free_only", True))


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
    articles = r.json().get("articleList", [])
    for article in articles:
        if not article.get("charge", True):
            no = article["no"]
            ch_url = f"https://m.comic.naver.com/webtoon/detail?titleId={title_id}&no={no}"
            return {"chapter": f"Chapter {no}", "url": ch_url}
    return None


def m_madara(series):
    from curl_cffi import requests as creq
    base = series["url"].rstrip("/")
    headers = dict(SITE_HEADERS)
    headers["X-Requested-With"] = "XMLHttpRequest"
    r = creq.post(
        base + "/ajax/chapters/",
        headers=headers,
        impersonate="chrome124",
        timeout=30,
    )
    if r.status_code != 200 or not r.text.strip():
        return None
    return parse_chapters(r.text, series["url"], series.get("free_only", True))


def m_browser(series, page):
    if is_asura_url(series["url"]):
        return m_asura_browser(series, page)

    title = ""
    for attempt in range(3):
        page.goto(series["url"], wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000 + attempt * 7000)
        title = page.title()
        result = parse_chapters(
            page.content(), series["url"], series.get("free_only", True)
        )
        if result:
            return result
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
    if is_asura_url(series["url"]):
        errors = []
        try:
            result = m_asura_html(series)
            if result:
                return result, "asura", errors
        except Exception as e:
            errors.append(f"asura: {str(e)[:60]}")
        return None, None, errors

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


def get_updates(offset):
    params = {"timeout": 0, "limit": 100}
    if offset:
        params["offset"] = offset
    r = requests.get(f"{TG_BASE}/getUpdates", params=params, timeout=30)
    data = r.json()
    if not data.get("ok"):
        return []
    return data.get("result", [])


def download_document(file_id):
    r = requests.get(f"{TG_BASE}/getFile", params={"file_id": file_id}, timeout=30)
    data = r.json()
    if not data.get("ok"):
        return None
    path = data["result"]["file_path"]
    f = requests.get(f"{TG_FILE}/{path}", timeout=60)
    if f.status_code != 200:
        return None
    return f.text


def import_json(raw, series_map):
    data = json.loads(raw)

    if isinstance(data, dict):
        if "series" in data and isinstance(data["series"], dict):
            items = list(data["series"].values())
        else:
            items = list(data.values())
    else:
        items = data

    added = 0
    skipped = 0

    for item in items:
        if not isinstance(item, dict):
            skipped += 1
            continue
        title = item.get("title") or item.get("name")
        url = item.get("url") or item.get("link") or item.get("series_url")
        if not title or not url:
            skipped += 1
            continue
        key = make_key(title, url)
        if key in series_map:
            skipped += 1
            continue
        series_map[key] = {
            "title": str(title),
            "kind": "auto",
            "url": str(url),
            "free_only": True,
            "last_chapter": None,
            "fail_count": 0,
        }
        added += 1

    return added, skipped


def format_list(series_map):
    if not series_map:
        return "Manga list is empty."
    lines = [f"Manga list ({len(series_map)}):"]
    for key, item in series_map.items():
        lines.append("")
        lines.append(f"key: {key}")
        lines.append(f"title: {item.get('title', '-')}")
        lines.append(f"method: {item.get('method', 'auto')}")
        lines.append(f"last: {item.get('last_chapter', '-')}")
    return "\n".join(lines)


def process_telegram_commands(state):
    changed = False
    series_map = state["series"]
    subscribers = [str(x) for x in state["subscribers"]]
    updates = get_updates(state.get("tg_update_offset"))

    if not updates:
        return changed

    max_id = None

    for update in updates:
        if update.get("update_id") is not None:
            max_id = update["update_id"]

        message = update.get("message") or update.get("edited_message")
        if not message:
            continue

        chat_id = str(message.get("chat", {}).get("id"))
        document = message.get("document")

        if document:
            if chat_id != ADMIN_CHAT_ID:
                send_message(chat_id, "Not allowed.")
                continue
            raw = download_document(document["file_id"])
            if not raw:
                send_message(chat_id, "Could not read the file.")
                continue
            try:
                added, skipped = import_json(raw, series_map)
            except Exception as e:
                send_message(chat_id, f"Import failed: {str(e)[:200]}")
                continue
            state["series"] = series_map
            changed = True
            send_message(chat_id, f"Import done.\n\nadded: {added}\nskipped: {skipped}")
            continue

        text = (message.get("text") or "").strip()
        if not text:
            continue

        command = text.split()[0].split("@")[0].lower()

        if command == "/start":
            if chat_id not in subscribers:
                subscribers.append(chat_id)
                state["subscribers"] = subscribers
                changed = True
            send_message(chat_id, "You are subscribed.\n\nUse /list to see the manga list.")

        elif command == "/stop":
            if chat_id in subscribers:
                subscribers = [x for x in subscribers if x != chat_id]
                state["subscribers"] = subscribers
                changed = True
            send_message(chat_id, "You are unsubscribed.")

        elif command == "/help":
            send_message(
                chat_id,
                "Commands:\n\n/start\n/stop\n/list\n\n"
                "Admin only:\n"
                "/add Title | URL\n"
                "/remove key\n\n"
                "Send a JSON file to import many series at once.",
            )

        elif command == "/list":
            send_long(chat_id, format_list(series_map))

        elif command == "/add":
            if chat_id != ADMIN_CHAT_ID:
                send_message(chat_id, "Not allowed.")
                continue
            body = text[4:].strip()
            parts = [p.strip() for p in body.split("|") if p.strip()]
            if len(parts) < 2:
                send_message(chat_id, "Wrong format.\n\nUse:\n/add Title | URL")
                continue
            title, url = parts[0], parts[1]
            key = make_key(title, url)
            series_map[key] = {
                "title": title,
                "kind": "auto",
                "url": url,
                "free_only": True,
                "last_chapter": None,
                "fail_count": 0,
            }
            state["series"] = series_map
            changed = True
            send_message(chat_id, f"Added.\n\nkey: {key}\ntitle: {title}")

        elif command == "/remove":
            if chat_id != ADMIN_CHAT_ID:
                send_message(chat_id, "Not allowed.")
                continue
            parts = text.split(maxsplit=1)
            if len(parts) < 2:
                send_message(chat_id, "Wrong format.\n\nUse:\n/remove key")
                continue
            key = parts[1].strip()
            if key not in series_map:
                send_message(chat_id, f"Not found: {key}")
                continue
            title = series_map[key].get("title", key)
            del series_map[key]
            state["series"] = series_map
            changed = True
            send_message(chat_id, f"Removed.\n\nkey: {key}\ntitle: {title}")

    if max_id is not None:
        state["tg_update_offset"] = max_id + 1
        changed = True

    return changed


def apply_result(state, key, series, result, method, report):
    title = series.get("title", key)
    series["fail_count"] = 0
    series["method"] = method

    if series.get("last_chapter") is None:
        series["last_chapter"] = result["chapter"]
        series["last_url"] = result["url"]
        series["updated_at"] = int(time.time())
        report.append(f"SEEDED | {title} | {result['chapter']} | {method}")
        return

    old_num = extract_chapter_number(series["last_chapter"])
    new_num = extract_chapter_number(result["chapter"])
    if old_num is not None and new_num is not None and new_num <= old_num:
        if new_num == old_num:
            series["last_url"] = result["url"]
        report.append(f"OK | {title} | {method}")
        return

    if result["chapter"] != series["last_chapter"]:
        text = f"New chapter\n\n{title}\n{result['chapter']}"

        dead = broadcast_chapter(
            state["subscribers"],
            text,
            series.get("poster_file_id"),
            result["url"],
        )

        if dead:
            state["subscribers"] = [
                c for c in state["subscribers"] if str(c) not in dead
            ]

        series["last_chapter"] = result["chapter"]
        series["last_url"] = result["url"]
        series["updated_at"] = int(time.time())
        report.append(f"NEW | {title} | {result['chapter']} | {method}")

    else:
        series["last_url"] = result["url"]
        report.append(f"OK | {title} | {method}")


def check_manga(state):
    series_map = state["series"]
    report = []
    pending = []

    for key, series in series_map.items():
        result, method, errors = try_cheap(series)
        if result:
            apply_result(state, key, series, result, method, report)
        else:
            pending.append((key, series, errors))

    if pending:
        try:
            from camoufox.sync_api import Camoufox
            with Camoufox(headless=True, geoip=True) as browser:
                page = browser.new_page()
                for key, series, errors in pending:
                    title = series.get("title", key)
                    try:
                        result = m_browser(series, page)
                    except Exception as e:
                        result = None
                        errors.append(f"browser: {str(e)[:60]}")
                    if result:
                        apply_result(state, key, series, result, "browser", report)
                    else:
                        series["fail_count"] = series.get("fail_count", 0) + 1
                        report.append(f"FAILED | {title} | {' / '.join(errors[-2:])}")
                page.close()
        except Exception as e:
            for key, series, errors in pending:
                series["fail_count"] = series.get("fail_count", 0) + 1
                report.append(f"FAILED | {series.get('title', key)} | no browser: {str(e)[:60]}")

    important = [line for line in report if not line.startswith("OK | ")]

    if important:
        send_long(ADMIN_CHAT_ID, "Check report\n\n" + "\n".join(important))

    return True


def run():
    state = load_state()
    process_telegram_commands(state)
    check_manga(state)
    save_state(state)


if __name__ == "__main__":
    run()
