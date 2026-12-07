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
ADMIN_CHAT_ID = os.environ["ADMIN_CHAT_ID"]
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
        return {"series": {}, "subscribers": []}
    return json.loads(files[STATE_FILE]["content"])


def save_state(state):
    body = {"files": {STATE_FILE: {"content": json.dumps(state, ensure_ascii=False, indent=2)}}}
    r = requests.patch(GIST_API, headers=GIST_HEADERS, json=body, timeout=30)
    r.raise_for_status()


def send_message(chat_id, text):
    r = requests.post(
        f"{TG_BASE}/sendMessage",
        json={"chat_id": chat_id, "text": text},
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
        if send_message(chat_id, text) == "remove":
            dead.append(chat_id)
        time.sleep(0.05)
    return dead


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
        cands.append((float(num), num, urljoin(base_url, href), looks_paid(row_html)))

    if not cands:
        return None

    if free_only and any(not c[3] for c in cands):
        cands = [c for c in cands if not c[3]]

    best = max(cands, key=lambda x: x[0])
    return {"chapter": f"Chapter {best[1]}", "url": best[2]}


def check_rss(series):
    feed = feedparser.parse(series["url"])
    if not feed.entries:
        return None
    latest = feed.entries[0]
    return {"chapter": latest.title, "url": latest.link}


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
    return parse_chapters(r.text, series["url"], series.get("free_only", True))


CHECKERS = {"rss": check_rss, "html": check_html}


def run():
    state = load_state()
    series_map = state.get("series", {})
    subscribers = state.get("subscribers", [])
    changed = False
    report = []

    for key, series in series_map.items():
        kind = series.get("kind", "rss")
        checker = CHECKERS.get(kind, check_rss)
        try:
            result = checker(series)
        except Exception as e:
            report.append(f"خطا: {series['title']} -> {e}")
            result = None

        if result is None:
            series["fail_count"] = series.get("fail_count", 0) + 1
            report.append(f"ناموفق: {series['title']} ({series['fail_count']})")
            changed = True
            continue

        series["fail_count"] = 0

        if result["chapter"] != series.get("last_chapter"):
            text = f"چپتر جدید\n\n{series['title']}\n{result['chapter']}\n{result['url']}"
            dead = broadcast(subscribers, text)
            if dead:
                subscribers = [c for c in subscribers if c not in dead]
                state["subscribers"] = subscribers
            series["last_chapter"] = result["chapter"]
            report.append(f"جدید: {series['title']} {result['chapter']}")
            changed = True
        else:
            report.append(f"بدون تغییر: {series['title']}")

    if changed:
        state["series"] = series_map
        save_state(state)

    send_message(ADMIN_CHAT_ID, "گزارش بررسی\n\n" + "\n".join(report))


if __name__ == "__main__":
    run()
