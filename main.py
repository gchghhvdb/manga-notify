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
    "User-Agent": "manga-notify-bot",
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


HARD_PAID_ATTR_RE = re.compile(
    r'data-locked\s*=\s*["\']true["\']|data-paid\s*=\s*["\']true["\']|data-price\s*=\s*["\'][1-9]',
    re.I,
)


def is_http_url(url):
    return isinstance(url, str) and bool(re.match(r"^https?://", url.strip(), re.I))


def _strip_series_title(text, series_title=""):
    title = norm(series_title).strip()
    if len(title) >= 3:
        text = re.sub(re.escape(title), " ", text, flags=re.I)
    return text


def looks_paid(text, series_title=""):
    cleaned = HREF_RE.sub("", str(text))
    cleaned = _strip_series_title(cleaned, series_title)
    return bool(PAID_RE.search(OPEN_RE.sub(" ", cleaned)))


def has_hard_paid_marker(href, row_html):
    low = (href or "").strip().lower()
    if not low or low == "#" or low.startswith("javascript:"):
        return True
    cleaned = HREF_RE.sub("", str(row_html))
    return bool(HARD_PAID_ATTR_RE.search(cleaned))


def extract_chapter_number(label):
    m = CHAPTER_RE.search(norm(label))
    if not m:
        return None
    try:
        return float(m.group(1))
    except Exception:
        return None


def build_chapter_url(base_url, ch_num):
    base_str = str(base_url or "")
    clean_num = str(ch_num).strip()
    if not base_str or not clean_num:
        return None
    low = base_str.lower()
    if "rawkuma" in low:
        return None
    if "naver.com" in low and re.search(r"([?&]no=)(\d+)", base_str, re.I):
        return re.sub(
            r"([?&]no=)(\d+)",
            lambda m: f"{m.group(1)}{clean_num}",
            base_str,
            count=1,
            flags=re.I,
        )
    matches = list(re.finditer(r"(?<![a-z0-9])(chapter|ch|ep)([-_/])(\d+(?:[.-]\d+)?)", base_str, re.I))
    if matches:
        last = matches[-1]
        return f"{base_str[:last.start()]}{last.group(1)}{last.group(2)}{clean_num}{base_str[last.end():]}"
    if re.search(r"/(\d+(?:[.-]\d+)?)(/?)(?=$|[?#])", base_str):
        return re.sub(
            r"/(\d+(?:[.-]\d+)?)(/?)(?=$|[?#])",
            lambda m: f"/{clean_num}{m.group(2)}",
            base_str,
            count=1,
        )
    return None


def load_state():
    r = requests.get(GIST_API, headers=GIST_HEADERS, timeout=30)
    r.raise_for_status()
    payload = r.json()
    files = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(files, dict):
        raise ValueError("Gist response missing files object")

    file_obj = files.get(STATE_FILE)
    if not isinstance(file_obj, dict):
        return {"series": {}, "subscribers": []}

    if file_obj.get("truncated") and file_obj.get("raw_url"):
        raw_r = requests.get(file_obj["raw_url"], headers=GIST_HEADERS, timeout=30)
        raw_r.raise_for_status()
        raw_text = raw_r.text
    else:
        raw_text = file_obj.get("content") or ""

    if not raw_text.strip():
        return {"series": {}, "subscribers": []}

    state = json.loads(raw_text)
    if not isinstance(state, dict):
        raise ValueError("Invalid state.json payload")
    if not isinstance(state.get("series"), dict):
        state["series"] = {}
    if not isinstance(state.get("subscribers"), list):
        state["subscribers"] = []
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


def tg_post(method, payload):
    body = dict(payload)
    if method == "sendMessage" and isinstance(body.get("text"), str) and len(body["text"]) > 4096:
        body["text"] = body["text"][:4093] + "..."
    for attempt in range(2):
        try:
            r = requests.post(f"{TG_BASE}/{method}", json=body, timeout=30)
            data = r.json()
        except Exception as e:
            print(f"[tg] {method} request error: {e}")
            return "error"
        if not isinstance(data, dict):
            return "error"
        if data.get("ok"):
            return "ok"
        code = data.get("error_code")
        if code == 429 and attempt == 0:
            retry_after = (data.get("parameters") or {}).get("retry_after", 2)
            try:
                wait_s = min(max(float(retry_after), 1.0), 30.0)
            except Exception:
                wait_s = 2.0
            time.sleep(wait_s)
            continue
        desc = str(data.get("description", "")).lower()
        if (
            code == 403
            or "chat not found" in desc
            or "bot was blocked" in desc
            or "user is deactivated" in desc
        ):
            return "remove"
        print(f"[tg] {method} failed ({code}): {data.get('description', '')}")
        return "error"
    return "error"


def send_message(chat_id, text):
    return tg_post(
        "sendMessage",
        {"chat_id": str(chat_id), "text": text, "disable_web_page_preview": True},
    )


def send_long(chat_id, text):
    limit = 3500
    while text:
        part = text[:limit]
        text = text[limit:]
        send_message(chat_id, part)
        time.sleep(0.2)


def chapter_buttons(url):
    if not is_http_url(url):
        return None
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

        if poster_file_id and len(text) <= 1024:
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


def parse_thunderscans_chapters(html, base_url, free_only=True, series_title=""):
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

        li_html_no_href = _strip_series_title(THUNDER_HREF_RE.sub("", str(li)), series_title)
        hard_paid = has_hard_paid_marker(href, str(li))
        paid = hard_paid or bool(
            THUNDER_PAID_RE.search(THUNDER_OPEN_RE.sub(" ", li_html_no_href))
        )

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

        full_url = urljoin(base_url, href) if href and href != "#" and not href.lower().startswith("javascript:") else base_url
        cands.append((float(num), num, full_url, paid, hard_paid))

    if not cands:
        return None

    if free_only:
        if any(not c[3] for c in cands):
            cands = [c for c in cands if not c[3]]
        elif all(c[4] for c in cands):
            return None

    best = max(cands, key=lambda x: x[0])
    return {"chapter": f"Chapter {best[1]}", "url": best[2]}


def parse_chapters(html, base_url, free_only=True, series_title=""):
    if "thunderscans" in urlparse(base_url).netloc.lower():
        res = parse_thunderscans_chapters(html, base_url, free_only=free_only, series_title=series_title)
        if res:
            return res

    soup = BeautifulSoup(norm(html), "html.parser")
    slug = urlparse(base_url).path.rstrip("/").split("/")[-1].lower()
    has_slug = bool(slug and len(slug) >= 4)
    by_key = {}

    for a in soup.find_all("a"):
        href = (a.get("href") or "").strip()
        low = href.lower()
        slug_match = bool(has_slug and slug in low)
        if (
            has_slug
            and not slug_match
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
        row_html = str(row_el)
        hard_paid = has_hard_paid_marker(href, row_html)
        is_paid = hard_paid or looks_paid(row_html, series_title=series_title)
        full_url = urljoin(base_url, href) if href and href != "#" and not low.startswith("javascript:") else base_url

        cand_key = (slug_match, num_val)
        existing = by_key.get(cand_key)
        if existing:
            existing[3] = existing[3] or is_paid
            existing[4] = existing[4] and hard_paid
            if existing[2] == base_url and full_url != base_url:
                existing[2] = full_url
        else:
            by_key[cand_key] = [num_val, num, full_url, is_paid, hard_paid]

    has_slug_matches = any(k[0] for k in by_key)
    by_num = {
        num_val: vals
        for (is_match, num_val), vals in by_key.items()
        if not has_slug_matches or is_match
    }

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
            if num_val in by_num and looks_paid(str(el), series_title=series_title):
                by_num[num_val][3] = True

    cands = [tuple(v) for v in by_num.values()]
    if not cands:
        return None

    if free_only:
        if any(not c[3] for c in cands):
            cands = [c for c in cands if not c[3]]
        elif all(c[4] for c in cands):
            return None

    best = max(cands, key=lambda x: x[0])
    return {"chapter": f"Chapter {best[1]}", "url": best[2]}


def _fetch_rss_latest(url):
    r = requests.get(url, headers=SITE_HEADERS, timeout=25)
    if r.status_code != 200 or not r.content:
        return None
    feed = feedparser.parse(r.content)
    if not getattr(feed, "entries", None):
        return None
    latest = feed.entries[0]
    chapter = norm(latest.get("title") or "").strip()
    link = norm(latest.get("link") or "").strip()
    if not chapter or not link:
        return None
    return {"chapter": chapter, "url": link}


def m_rss(series):
    return _fetch_rss_latest(series["url"])


def m_rss_guess(series):
    base = series["url"].rstrip("/")
    for suffix in ("/feed", "/feed/"):
        res = _fetch_rss_latest(base + suffix)
        if res:
            return res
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
    return parse_chapters(r.text, series["url"], series.get("free_only", True), series_title=series.get("title", ""))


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
    try:
        payload = r.json()
    except ValueError:
        return None
    articles = payload.get("articleList", []) if isinstance(payload, dict) else []
    if not isinstance(articles, list):
        return None
    free_only = series.get("free_only", True)
    for article in articles:
        if not isinstance(article, dict):
            continue
        if not free_only or not article.get("charge", True):
            no = article.get("no")
            if no is None:
                continue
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
    return parse_chapters(r.text, series["url"], series.get("free_only", True), series_title=series.get("title", ""))


def m_browser(series, page):
    title = ""
    for attempt in range(3):
        page.goto(series["url"], wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(6000 + attempt * 7000)
        title = page.title()
        result = parse_chapters(
            page.content(), series["url"], series.get("free_only", True), series_title=series.get("title", "")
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
        if new_num == old_num and (
            result["url"] != series.get("url") or not series.get("last_url")
        ):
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
        if result["url"] != series.get("url") or not series.get("last_url"):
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
        if not isinstance(series, dict) or not isinstance(series.get("url"), str) or not series["url"].strip():
            continue
        result, method, errors = try_cheap(series)
        if result:
            apply_result(state, key, series, result, method, report, series_updates, dead_subscribers)
        else:
            pending.append((key, series, errors))

    if pending:
        handled_keys = set()
        try:
            from camoufox.sync_api import Camoufox
            with Camoufox(headless=True, geoip=True) as browser:
                page = browser.new_page()
                try:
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
                        handled_keys.add(key)
                finally:
                    try:
                        page.close()
                    except Exception:
                        pass
        except Exception as e:
            for key, series, errors in pending:
                if key in handled_keys:
                    continue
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
