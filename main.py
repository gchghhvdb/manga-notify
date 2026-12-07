import os
import json
import time
import requests
import feedparser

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


def check_rss(series):
    feed = feedparser.parse(series["url"])
    if not feed.entries:
        return None
    latest = feed.entries[0]
    return {"chapter": latest.title, "url": latest.link}


def run():
    state = load_state()
    series_map = state.get("series", {})
    subscribers = state.get("subscribers", [])
    changed = False

    for key, series in series_map.items():
        try:
            result = check_rss(series)
        except Exception as e:
            send_message(ADMIN_CHAT_ID, f"خطا در {series['title']}: {e}")
            continue

        if result is None:
            series["fail_count"] = series.get("fail_count", 0) + 1
            if series["fail_count"] == 3:
                send_message(ADMIN_CHAT_ID, f"سه بار ناموفق: {series['title']}")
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
            changed = True

    if changed:
        state["series"] = series_map
        save_state(state)
        send_message(ADMIN_CHAT_ID, "بررسی انجام شد و وضعیت ذخیره شد")
    else:
        send_message(ADMIN_CHAT_ID, "بررسی انجام شد، چیز جدیدی نبود")


if __name__ == "__main__":
    run()
