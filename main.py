import os
import re
import json
import time
import unicodedata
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
    r"(?<![a-z])(?:lock(?:ed)?|coins?|premium|paywall|early[\s_-]*access|"
    r"vip|paid|ch[\s_-]*price|coin[\s_-]*price|purchase|cost|price)(?![a-z])"
    r"|asura\+|lucide-lock|fa-lock|fa-coins?|bi-lock|bi-coin|"
    r"\U0001F512|\U0001FA99|\U0001F4B0|\U0001F48E|\U0001F451",
    re.I,
)

OPEN_RE = re.compile(r"[\w-]*(?:unlock|lock[\w-]*open)[\w-]*", re.I)
SHORTCUT_RE = re.compile(r"\b(?:new|first|latest)\s+chapter\b", re.I)
HREF_ATTR_RE = re.compile(r'\bhref\s*=\s*["\'][^"\']*["\']', re.I)

DOWNLOAD_SITES = (
    "asura",
    "omega",
    "vortex",
    "templetoons",
    "hivetoons",
    "thunderscans",
    "rawkuma",
    "asterscans",
    "kingofshojo",
    "gomuraw",
    "naver.com",
    "mangafire",
)


def norm(s):
    return unicodedata.normalize("NFKC", str(s or ""))


def looks_paid(text):
    return bool(PAID_RE.search(OPEN_RE.sub(" ", str(text))))


def has_coin_badge(el, chap_num):
    if el is None:
        return False
    chap_str = str(chap_num).strip()
    for tag in el.find_all(["span", "div", "p", "small", "b", "strong"]):
        txt = norm(tag.get_text(" ", strip=True))
        if re.fullmatch(r"\d{1,3}", txt) and txt != chap_str:
            if tag.find(["svg", "i", "img"]):
                return True
            parent = tag.parent
            if parent and parent.find(["svg", "i", "img"]):
                p_txt = norm(parent.get_text(" ", strip=True))
                if len(p_txt) <= 25:
                    return True
    for icon in el.find_all(["svg", "i", "img"]):
        sib = icon.next_sibling
        if sib and isinstance(sib, str):
            m = re.fullmatch(r"\s*(\d{1,3})\s*", norm(sib))
            if m and m.group(1) != chap_str:
                return True
        prev = icon.previous_sibling
        if prev and isinstance(prev, str):
            m = re.fullmatch(r"\s*(\d{1,3})\s*", norm(prev))
            if m and m.group(1) != chap_str:
                return True
    return False


def find_row_container(a):
    li = a.find_parent("li")
    if li and len(li.find_all("a")) <= 2:
        return li
    parent = a.parent
    if parent and len(parent.find_all("a")) <= 2:
        return parent
    return a


def is_shortcut_link(row_el, row_text):
    if SHORTCUT_RE.search(row_text):
        return True
    el = row_el
    for _ in range(3):
        if not el or not getattr(el, "attrs", None):
            break
        cls = " ".join(el.get("class") or []).lower()
        if any(x in cls for x in ("lastend", "inepcx", "first-chapter", "latest-chapter")):
            return True
        el = el.parent
    return False


def can_search_chapter(url):
    low = str(url or "").lower()
    if "rawkuma" in low:
        return False
    if "naver.com" in low and re.search(r"([?&]no=)(\d+)", url, re.I):
        return True
    if re.search(r"(chapter|ch|ep)([-_/])(\d+(?:[.-]\d+)?)", url, re.I):
        return True
    if re.search(r"/(\d+(?:[.-]\d+)?)(/?)(?=$|[?#])", url):
        return True
    return False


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


def chapter_buttons(url):
    rows = [
        [{"text": "📖 مطالعه", "url": url}]
    ]
    host = urlparse(url).netloc.lower()
    if any(site in host for site in DOWNLOAD_SITES):
        action_row = [{"text": "📥 دانلود چپتر", "callback_data": "dl:asura"}]
        if can_search_chapter(url):
            action_row.append({"text": "🔍 سرچ چپتر", "callback_data": "search:ch"})
        rows.append(action_row)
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


def parse_chapters(html, base_url, free_only=True):
    soup = BeautifulSoup(norm(html), "html.parser")
    slug = urlparse(base_url).path.rstrip("/").split("/")[-1].lower()
    cands = []

    for a in soup.find_all("a"):
        href = a.get("href") or ""
        low = href.lower()
        if slug and len(slug) >= 4 and slug not in low and "chapter" not in low:
            continue
        row_el = find_row_container(a)
        row_text = norm(row_el.get_text(" ", strip=True))
        m = CHAPTER_RE.search(row_text) or CHAPTER_RE.search(href)
        if not m:
            continue
        num = m.group(1)
        full_url = urljoin(base_url, href)
        row_html = HREF_ATTR_RE.sub("", str(row_el))
        paid = looks_paid(row_html) or has_coin_badge(row_el, num)
        shortcut = is_shortcut_link(row_el, row_text)
        cands.append((float(num), num, full_url, paid, shortcut))

    if not cands:
        return None

    paid_nums = {c[0] for c in cands if c[3]}
    paid_urls = {c[2].rstrip("/") for c in cands if c[3]}

    normalized = []
    for fnum, num, full_url, paid, shortcut in cands:
        is_paid = paid or (fnum in paid_nums) or (full_url.rstrip("/") in paid_urls)
        normalized.append((fnum, num, full_url, is_paid, shortcut))

    non_shortcuts = [c for c in normalized if not c[4]]
    pool = non_shortcuts if non_shortcuts else normalized

    if free_only and any(not c[3] for c in pool):
        pool = [c for c in pool if not c[3]]

    best = max(pool, key=lambda x: x[0])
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
