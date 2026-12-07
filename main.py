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

SITE_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

CHAPTER_RE = re.compile(
    r"(?<![a-z])(?:chapter|chap|ch|episode|ep)[\s\-_.:#/]*(\d{1,5}(?:\.\d+)?)(?!\d)",
    re.I,
)

PAID_RE = re.compile(
    r"\b(?:lock(?:ed)?|coins?|premium|paywall|early\s*access)\b"
    r"|asura\+|lucide-lock|fa-lock|\U0001F512|\U0001FA99",
    re.I,
)

OPEN_RE = re.compile(r"[\w-]*(?:unlock|lock[\w-]*open)[\w-]*", re.I)


def norm(s):
    return unicodedata.normalize("NFKC", str(s or ""))


def looks_paid(text):
    return bool(PAID_RE.search(OPEN_RE.sub(" ", str(text))))


def load_state():
    r = requests.get(GIST_API, headers=GIST_HEADERS, timeout=30)
    r.raise_for_status()
    files = r.json()["files"]

    if STATE_FILE not in files:
        return {
            "series": {},
            "subscribers": [],
            "tg_update_offset": None
        }

    state = json.loads(files[STATE_FILE]["content"])

    if "series" not in state:
        state["series"] = {}

    if "subscribers" not in state:
        state["subscribers"] = []

    if "tg_update_offset" not in state:
        state["tg_update_offset"] = None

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
        json={
            "chat_id": str(chat_id),
            "text": text,
            "disable_web_page_preview": False
        },
        timeout=30,
    )

    data = r.json()

    if not data.get("ok"):
        if data.get("error_code") in (400, 403):
            return "remove"
        return "error"

    return "ok"


def broadcast(subscribers, text):
    dead = []

    for chat_id in subscribers:
        result = send_message(chat_id, text)

        if result == "remove":
            dead.append(str(chat_id))

        time.sleep(0.05)

    return dead


def slugify(text):
    text = norm(text).lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    text = text.strip("-")
    return text or "series"


def make_key(title, url):
    path = urlparse(url).path.rstrip("/")
    last = path.split("/")[-1] if path else ""

    if last and last.lower() not in ("rss", "feed"):
        return slugify(last)

    return slugify(title)


def infer_kind(url):
    low = url.lower()

    if "/rss" in low or low.endswith(".xml"):
        return "rss"

    return "html"


def parse_add_command(text):
    body = text.strip()

    if body.startswith("/add"):
        body = body[4:].strip()

    if "|" in body:
        parts = [p.strip() for p in body.split("|") if p.strip()]
    else:
        lines = [line.strip() for line in body.splitlines() if line.strip()]
        parts = lines

    if len(parts) < 2:
        return None

    title = parts[0]
    url = parts[1]
    kind = parts[2].lower() if len(parts) >= 3 else infer_kind(url)

    if kind not in ("rss", "html"):
        kind = infer_kind(url)

    return title, url, kind


def get_updates(offset):
    params = {
        "timeout": 0,
        "limit": 100
    }

    if offset:
        params["offset"] = offset

    r = requests.get(
        f"{TG_BASE}/getUpdates",
        params=params,
        timeout=30,
    )

    data = r.json()

    if not data.get("ok"):
        return []

    return data.get("result", [])


def format_list(series_map):
    if not series_map:
        return "Manga list is empty."

    lines = ["Manga list:"]

    for key, item in series_map.items():
        lines.append("")
        lines.append(f"key: {key}")
        lines.append(f"title: {item.get('title', '-')}")
        lines.append(f"kind: {item.get('kind', 'rss')}")
        lines.append(f"last: {item.get('last_chapter', '-')}")

    return "\n".join(lines)


def process_telegram_commands(state):
    changed = False
    series_map = state.get("series", {})
    subscribers = [str(x) for x in state.get("subscribers", [])]
    offset = state.get("tg_update_offset")

    updates = get_updates(offset)

    if not updates:
        return changed

    max_update_id = None

    for update in updates:
        update_id = update.get("update_id")
        if update_id is not None:
            max_update_id = update_id

        message = update.get("message") or update.get("edited_message")

        if not message:
            continue

        chat = message.get("chat", {})
        chat_id = str(chat.get("id"))
        text = message.get("text", "").strip()

        if not text:
            continue

        command = text.split()[0].split("@")[0].lower()

        if command == "/start":
            if chat_id not in subscribers:
                subscribers.append(chat_id)
                state["subscribers"] = subscribers
                changed = True

            send_message(
                chat_id,
                "You are subscribed.\n\nUse /list to see manga list."
            )

        elif command == "/stop":
            if chat_id in subscribers:
                subscribers = [x for x in subscribers if x != chat_id]
                state["subscribers"] = subscribers
                changed = True

            send_message(chat_id, "You are unsubscribed.")

        elif command == "/help":
            send_message(
                chat_id,
                "Commands:\n\n"
                "/start\n"
                "/stop\n"
                "/list\n\n"
                "Admin only:\n"
                "/add Title | URL | html\n"
                "/remove key"
            )

        elif command == "/list":
            send_message(chat_id, format_list(series_map))

        elif command == "/add":
            if chat_id != ADMIN_CHAT_ID:
                send_message(chat_id, "Not allowed.")
                continue

            parsed = parse_add_command(text)

            if not parsed:
                send_message(
                    chat_id,
                    "Wrong format.\n\n"
                    "Use:\n"
                    "/add Title | URL | html\n\n"
                    "Example:\n"
                    "/add Fighting is Too Easy | https://vortexscans.org/series/fighting-is-too-easy | html"
                )
                continue

            title, url, kind = parsed
            key = make_key(title, url)

            series_map[key] = {
                "title": title,
                "kind": kind,
                "url": url,
                "last_chapter": None,
                "fail_count": 0
            }

            if kind == "html":
                series_map[key]["free_only"] = True

            state["series"] = series_map
            changed = True

            send_message(
                chat_id,
                "Added.\n\n"
                f"key: {key}\n"
                f"title: {title}\n"
                f"kind: {kind}"
            )

        elif command == "/remove":
            if chat_id != ADMIN_CHAT_ID:
                send_message(chat_id, "Not allowed.")
                continue

            parts = text.split(maxsplit=1)

            if len(parts) < 2:
                send_message(
                    chat_id,
                    "Wrong format.\n\nUse:\n/remove key"
                )
                continue

            key = parts[1].strip()

            if key not in series_map:
                send_message(chat_id, f"Not found: {key}")
                continue

            title = series_map[key].get("title", key)
            del series_map[key]
            state["series"] = series_map
            changed = True

            send_message(
                chat_id,
                "Removed.\n\n"
                f"key: {key}\n"
                f"title: {title}"
            )

    if max_update_id is not None:
        state["tg_update_offset"] = max_update_id + 1
        changed = True

    return changed


def parse_chapters(html, base_url, free_only=True):
    soup = BeautifulSoup(norm(html), "html.parser")
    slug = urlparse(base_url).path.rstrip("/").split("/")[-1].lower()
    cands = []

    for a in soup.find_all("a"):
        href = a.get("href") or ""
        low = href.lower()

        if slug and len(slug) >= 4 and slug not in low and "chapter" not in low:
            continue

        parent_text = a.parent.get_text(" ", strip=True) if a.parent else ""
        row_text = norm(a.get_text(" ", strip=True) + " " + parent_text)

        m = CHAPTER_RE.search(row_text) or CHAPTER_RE.search(href)

        if not m:
            continue

        num = m.group(1)
        row_html = str(a) + " " + (str(a.parent) if a.parent else "")
        paid = looks_paid(row_html)

        cands.append(
            (
                float(num),
                num,
                urljoin(base_url, href),
                paid
            )
        )

    if not cands:
        return None

    if free_only and any(not c[3] for c in cands):
        cands = [c for c in cands if not c[3]]

    best = max(cands, key=lambda x: x[0])

    return {
        "chapter": f"Chapter {best[1]}",
        "url": best[2]
    }


def check_rss(series):
    feed = feedparser.parse(series["url"])

    if not feed.entries:
        return None

    latest = feed.entries[0]

    return {
        "chapter": latest.title,
        "url": latest.link
    }


def check_html(series):
    from curl_cffi import requests as creq

    r = creq.get(
        series["url"],
        headers=SITE_HEADERS,
        impersonate="chrome124",
        timeout=30,
    )

    if r.status_code != 200:
        return None

    return parse_chapters(
        r.text,
        series["url"],
        series.get("free_only", True)
    )


CHECKERS = {
    "rss": check_rss,
    "html": check_html
}


def check_manga(state):
    series_map = state.get("series", {})
    subscribers = [str(x) for x in state.get("subscribers", [])]
    changed = False
    report = []

    for key, series in series_map.items():
        kind = series.get("kind", "rss")
        checker = CHECKERS.get(kind, check_rss)

        try:
            result = checker(series)
        except Exception as e:
            report.append(f"ERROR | {series.get('title', key)} | {e}")
            result = None

        if result is None:
            series["fail_count"] = series.get("fail_count", 0) + 1
            report.append(
                f"FAILED | {series.get('title', key)} | count {series['fail_count']}"
            )
            changed = True
            continue

        series["fail_count"] = 0

        if result["chapter"] != series.get("last_chapter"):
            text = (
                "New chapter\n\n"
                f"{series.get('title', key)}\n"
                f"{result['chapter']}\n"
                f"{result['url']}"
            )

            dead = broadcast(subscribers, text)

            if dead:
                subscribers = [c for c in subscribers if str(c) not in dead]
                state["subscribers"] = subscribers

            series["last_chapter"] = result["chapter"]
            report.append(
                f"NEW | {series.get('title', key)} | {result['chapter']}"
            )
            changed = True

        else:
            report.append(
                f"NO CHANGE | {series.get('title', key)}"
            )

    if report:
        send_message(
            ADMIN_CHAT_ID,
            "Check report\n\n" + "\n".join(report)
        )

    return changed


def run():
    state = load_state()

    commands_changed = process_telegram_commands(state)
    manga_changed = check_manga(state)

    if commands_changed or manga_changed:
        save_state(state)


if __name__ == "__main__":
    run()
