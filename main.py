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

DOWNLOAD_SITES = (
    "asura",
    "omega",
    "vortex",
    "templetoons",
    "templecomic",
    "naver.com",
    "thunderscans",
    "rawkuma",
    "asterscans",
    "kingofshojo",
    "gomuraw",
)


def norm(s):
    return unicodedata.normalize("NFKC", str(s or ""))


def looks_paid(text):
    cleaned = HREF_RE.sub("", str(text))
    return bool(PAID_RE.search(OPEN_RE.sub(" ", cleaned)))


def extract_chapter_number(label):
    m = CHAPTER_RE.search(norm(label))
    if not m:
        return None
    try:
        return float(m.group(1))
    except Exception:
        return None


def build_chapter_url(base_url, ch_num):
    clean_num = str(ch_num).strip()
    low = str(base_url or "").lower()
    if "rawkuma" in low:
        return None
    if "naver.com" in low and re.search(r"([?&]no=)(\d+)", base_url, re.I):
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


def load_state():
    r = requests.get(GIST_API, headers=GIST_HEADERS, timeout=30)
    r.raise_for_status()
    files = r.json()["files"]

    if STATE_FILE not in files:
        return {"series": {}, "subscribers": []}

    state = json.loads(files[STATE_FILE]["content"])
    state.setdefault("series", {})
    state.setdefault("subscribers", [])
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


def merge_and_save_state(series_updates, dead_subscribers):
    """
    Reloads the latest state.json from Gist right before saving and merges ONLY
    chapter-check updates + dead subscriber removals so concurrent edits from
    worker.js (folders, edits, member approvals, notify prefs) are never lost.
    """
    if not series_updates and not dead_subscribers:
        return

    fresh = load_state()
    fresh_series = fresh.get("series")
    if not isinstance(fresh_series, dict):
        fresh_series = {}
        fresh["series"] = fresh_series

    changed = False

    for key, upd in (series_updates or {}).items():
        if key not in fresh_series or not isinstance(fresh_series[key], dict):
            continue
        cur = fresh_series[key]
        if cur.get("url") != upd.get("expected_url"):
            # Admin changed this series URL while check_manga was running; keep admin's edit intact.
            continue
        for field, val in (upd.get("fields") or {}).items():
            if cur.get(field) != val:
                cur[field] = val
                changed = True

    if dead_subscribers:
        dead_set = {str(x) for x in dead_subscribers}
        old_subs = [str(x) for x in fresh.get("subscribers", [])]
        new_subs = [c for c in old_subs if c not in dead_set]
        if len(new_subs) != len(old_subs):
            fresh["subscribers"] = new_subs
            changed = True

    if changed:
        save_state(fresh)


def send_message(chat_id, text):
    r = requests.post(
        f"{TG_BASE}/sendMessage",
        json={"chat_id": str(chat_id), "text": text, "disable_web_page_preview": True},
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
        if build_chapter_url(url, "1"):
            action_row.append({"text": "🔍 سرچ چپتر", "callback_data": "search:ch"})
        rows.append(action_row)
    else:
        rows.append([
            {"text": "📩 درخواست آپلود به ادمین", "callback_data": "req:start"},
        ])
    return {"inline_keyboard": rows}


def get_chapter_recipients(state, series_key):
    subscribers = [str(x) for x in state.get("subscribers", [])]
    user_prefs = state.get("user_prefs")
    if not isinstance(user_prefs, dict):
        user_prefs = {}
    approved_users = state.get("approved_users")
    enforce_approved = isinstance(approved_users, dict)

    target_key = str(series_key)
    recipients = []
    seen = set()

    for uid in subscribers:
        if not uid or uid in seen:
            continue
        seen.add(uid)

        if enforce_approved and uid != ADMIN_CHAT_ID and uid not in approved_users:
            continue

        pref = user_prefs.get(uid)
        if isinstance(pref, dict):
            mode = pref.get("mode", "all")
            if mode == "mute":
                continue
            if mode == "selected":
                raw_series = pref.get("series")
                wanted = [str(k) for k in raw_series] if isinstance(raw_series, list) else []
                if target_key not in wanted:
                    continue

        recipients.append(uid)

    return recipients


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
        if (
            slug
            and len(slug) >= 4
            and slug not in low
            and "chapter" not in low
            and not CHAPTER_RE.search(low)
        ):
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


def apply_result(state, key, series, result, method, report, series_updates, dead_subscribers):
    title = series.get("title", key)
    fields = {"fail_count": 0, "method": method}
    series["fail_count"] = 0
    series["method"] = method

    if series.get("last_chapter") is None:
        now = int(time.time())
        series["last_chapter"] = result["chapter"]
        series["last_url"] = result["url"]
        series["updated_at"] = now
        fields.update({
            "last_chapter": result["chapter"],
            "last_url": result["url"],
            "updated_at": now,
        })
        series_updates[key] = {"expected_url": series.get("url"), "fields": fields}
        report.append(f"SEEDED | {title} | {result['chapter']} | {method}")
        return

    old_num = extract_chapter_number(series["last_chapter"])
    new_num = extract_chapter_number(result["chapter"])
    if old_num is not None and new_num is not None and new_num <= old_num:
        if new_num == old_num:
            series["last_url"] = result["url"]
            fields["last_url"] = result["url"]
        series_updates[key] = {"expected_url": series.get("url"), "fields": fields}
        report.append(f"OK | {title} | {method}")
        return

    if result["chapter"] != series["last_chapter"]:
        text = f"New chapter\n\n{title}\n{result['chapter']}"
        recipients = get_chapter_recipients(state, key)

        dead = (
            broadcast_chapter(
                recipients,
                text,
                series.get("poster_file_id"),
                result["url"],
            )
            if recipients
            else []
        )

        if dead:
            dead_subscribers.update(str(c) for c in dead)
            state["subscribers"] = [
                c for c in state["subscribers"] if str(c) not in dead_subscribers
            ]

        now = int(time.time())
        series["last_chapter"] = result["chapter"]
        series["last_url"] = result["url"]
        series["updated_at"] = now
        fields.update({
            "last_chapter": result["chapter"],
            "last_url": result["url"],
            "updated_at": now,
        })
        series_updates[key] = {"expected_url": series.get("url"), "fields": fields}
        report.append(f"NEW | {title} | {result['chapter']} | {method}")
    else:
        series["last_url"] = result["url"]
        fields["last_url"] = result["url"]
        series_updates[key] = {"expected_url": series.get("url"), "fields": fields}
        report.append(f"OK | {title} | {method}")


def check_manga(state):
    series_map = state["series"]
    report = []
    pending = []
    series_updates = {}
    dead_subscribers = set()

    for key, series in series_map.items():
        result, method, errors = try_cheap(series)
        if result:
            apply_result(state, key, series, result, method, report, series_updates, dead_subscribers)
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
                        apply_result(state, key, series, result, "browser", report, series_updates, dead_subscribers)
                    else:
                        new_fail = series.get("fail_count", 0) + 1
                        series["fail_count"] = new_fail
                        series_updates[key] = {
                            "expected_url": series.get("url"),
                            "fields": {"fail_count": new_fail},
                        }
                        report.append(f"FAILED | {title} | {' / '.join(errors[-2:])}")
                page.close()
        except Exception as e:
            for key, series, errors in pending:
                new_fail = series.get("fail_count", 0) + 1
                series["fail_count"] = new_fail
                series_updates[key] = {
                    "expected_url": series.get("url"),
                    "fields": {"fail_count": new_fail},
                }
                report.append(f"FAILED | {series.get('title', key)} | no browser: {str(e)[:60]}")

    important = [line for line in report if not line.startswith("OK | ")]

    if important:
        send_long(ADMIN_CHAT_ID, "Check report\n\n" + "\n".join(important))

    return series_updates, dead_subscribers


def run():
    state = load_state()
    series_updates, dead_subscribers = check_manga(state)
    merge_and_save_state(series_updates, dead_subscribers)


if __name__ == "__main__":
    run()
