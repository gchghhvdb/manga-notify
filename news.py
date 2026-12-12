import os
import re
import json
import time
import hashlib
import calendar
import unicodedata
from urllib.parse import urlparse, quote_plus

import requests
import feedparser

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
ADMIN_CHAT_ID = str(os.environ["ADMIN_CHAT_ID"])
GIST_ID = os.environ["GIST_ID"]
GIST_TOKEN = os.environ["GIST_TOKEN"]
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

CHAT_ID = (os.environ.get("CHAT_ID") or ADMIN_CHAT_ID).strip()
MANUAL_TRIGGER = os.environ.get("MANUAL_TRIGGER", "").strip().lower() in ("1", "true", "yes")
CLEANUP_MSG_IDS = os.environ.get("CLEANUP_MSG_IDS", "").strip()

STATE_FILE = "state.json"
NEWS_FILE = "news.json"
GIST_API = f"https://api.github.com/gists/{GIST_ID}"
GIST_HEADERS = {
    "Authorization": f"token {GIST_TOKEN}",
    "Accept": "application/vnd.github+json",
    "User-Agent": "manga-news-bot",
}
TG_BASE = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

GEMINI_MODELS = ("gemini-2.5-flash", "gemini-2.0-flash")
MAX_NEWS_AGE_SEC = 7 * 86400
MAX_SEEN_HASHES = 1500
MAX_PENDING_AGE_SEC = 14 * 86400
MAX_CANDIDATES_PER_BATCH = 15

CATEGORY_META = {
    "delay": ("⏳", "تأخیر چپتر"),
    "hiatus": ("⏸", "توقف موقت (Hiatus)"),
    "season_end": ("🏁", "پایان فصل"),
    "return": ("▶️", "بازگشت / شروع فصل جدید"),
    "cancel": ("🛑", "توقف / کنسل شدن"),
}

STATUS_SIGNAL_RE = re.compile(
    r"\b(?:hiatus|break|delay(?:ed)?|pause[d]?|season|complete[d]?|"
    r"cancel(?:led|ed)?|axed|discontinued|return(?:s|ing)?|resum(?:e|es|ing)|ongoing)\b",
    re.I,
)

GENERIC_SLUGS = {
    "series", "manga", "manhwa", "comics", "comic", "webtoon",
    "title", "detail", "list", "rss", "feed", "home", "index",
}


def norm(s):
    return unicodedata.normalize("NFKC", str(s or "")).strip()


def normalize_for_match(s):
    s = norm(s).lower()
    s = re.sub(r"[^a-z0-9\s]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def hash_text(s):
    return hashlib.sha256(str(s or "").encode("utf-8")).hexdigest()[:16]


def make_news_id():
    raw = f"{time.time_ns()}-{os.urandom(4).hex()}"
    return "n" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


def clean_user_title(title):
    t = norm(title)
    t = re.sub(r"\s*\((?:jp|kr|cn|en|raw|manhwa|manga|webtoon)\)\s*", " ", t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def slug_to_title(url, key):
    candidates = []
    try:
        path = urlparse(str(url or "")).path.rstrip("/")
        parts = [p for p in path.split("/") if p]
        for idx, part in enumerate(parts):
            low = part.lower()
            if low in ("series", "comics", "comic", "manga", "manhwa", "title") and idx + 1 < len(parts):
                candidates.append(parts[idx + 1])
        if parts:
            candidates.append(parts[-1])
    except Exception:
        pass

    if key:
        candidates.append(str(key))

    for raw in candidates:
        s = re.sub(r"-[0-9a-f]{6,}$", "", str(raw), flags=re.I)
        s = re.sub(r"^\d+[-_]+", "", s)
        s = re.sub(r"[-_]+", " ", s).strip()
        if not s or s.lower() in GENERIC_SLUGS or s.isdigit():
            continue
        if len(s) >= 4:
            return s.title()
    return ""


def get_search_name(key, item):
    raw_title = clean_user_title(item.get("title") or "")
    slug_name = slug_to_title(item.get("url") or "", key)

    if slug_name:
        t_words = normalize_for_match(raw_title).split()
        s_words = normalize_for_match(slug_name).split()
        trailing_tag = re.search(r"(?:[a-z]|\s)\d+$", raw_title, re.I) and not re.search(r"\d+$", slug_name)
        if (
            len(t_words) <= 2
            or trailing_tag
            or (len(s_words) > len(t_words) and len(slug_name) >= len(raw_title) + 4)
        ):
            return slug_name

    return raw_title or slug_name


def load_gist_files():
    r = requests.get(GIST_API, headers=GIST_HEADERS, timeout=30)
    r.raise_for_status()
    return r.json().get("files", {})


def load_state_and_news():
    files = load_gist_files()
    state = {"series": {}, "subscribers": []}
    if STATE_FILE in files:
        try:
            state = json.loads(files[STATE_FILE]["content"])
        except Exception:
            pass

    news_data = {"pending": {}, "seen_hashes": [], "mu_cache": {}, "last_run": 0}
    if NEWS_FILE in files:
        try:
            loaded = json.loads(files[NEWS_FILE]["content"])
            if isinstance(loaded, dict):
                news_data.update(loaded)
        except Exception:
            pass

    if not isinstance(news_data.get("pending"), dict):
        news_data["pending"] = {}
    if not isinstance(news_data.get("seen_hashes"), list):
        news_data["seen_hashes"] = []
    if not isinstance(news_data.get("mu_cache"), dict):
        news_data["mu_cache"] = {}
    return state, news_data


def save_news_data(news_data):
    now = int(time.time())
    pending = news_data.get("pending") or {}
    news_data["pending"] = {
        nid: item
        for nid, item in pending.items()
        if isinstance(item, dict) and (now - int(item.get("created_at") or 0)) < MAX_PENDING_AGE_SEC
    }

    seen = news_data.get("seen_hashes") or []
    if len(seen) > MAX_SEEN_HASHES:
        news_data["seen_hashes"] = seen[-MAX_SEEN_HASHES:]

    news_data["last_run"] = now
    body = {
        "files": {
            NEWS_FILE: {
                "content": json.dumps(news_data, ensure_ascii=False, indent=2)
            }
        }
    }
    r = requests.patch(GIST_API, headers=GIST_HEADERS, json=body, timeout=30)
    r.raise_for_status()


def send_telegram_message(chat_id, text, reply_markup=None, parse_mode=None):
    payload = {
        "chat_id": str(chat_id),
        "text": text,
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    if parse_mode:
        payload["parse_mode"] = parse_mode
    try:
        r = requests.post(f"{TG_BASE}/sendMessage", json=payload, timeout=30)
        return r.json().get("ok", False)
    except Exception as e:
        print(f"[tg] send error: {e}")
        return False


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


def escape_html(s):
    return (
        str(s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def fetch_google_news_candidates(series_key, display_title, search_name, seen_set):
    if not search_name or len(normalize_for_match(search_name)) < 3:
        return []

    q = (
        f'"{search_name}" '
        f'(hiatus OR delay OR delayed OR break OR "season end" OR "season finale" '
        f'OR returns OR returning OR cancelled OR axed) '
        f'(manga OR manhwa OR webtoon OR chapter) when:7d'
    )
    rss_url = f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=en-US&gl=US&ceid=US:en"

    try:
        r = requests.get(
            rss_url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; MangaNewsBot/1.0)"},
            timeout=20,
        )
        if r.status_code != 200 or not r.text:
            return []
        feed = feedparser.parse(r.text)
    except Exception as e:
        print(f"[gnews] error for {search_name}: {e}")
        return []

    now = time.time()
    out = []
    for entry in (feed.entries or [])[:4]:
        title = norm(entry.get("title") or "")
        link = norm(entry.get("link") or "")
        if not title or not link:
            continue

        pub_ts = None
        if entry.get("published_parsed"):
            try:
                pub_ts = calendar.timegm(entry.published_parsed)
            except Exception:
                pub_ts = None
        if pub_ts and (now - pub_ts) > MAX_NEWS_AGE_SEC:
            continue

        fp = hash_text(f"gnews|{series_key}|{normalize_for_match(title)}")
        if fp in seen_set:
            continue

        summary_raw = re.sub(r"<[^>]+>", " ", norm(entry.get("summary") or ""))
        summary_raw = re.sub(r"\s+", " ", summary_raw).strip()[:320]
        published_str = norm(entry.get("published") or "")

        out.append({
            "fingerprint": fp,
            "series_key": series_key,
            "series_title": display_title,
            "search_name": search_name,
            "source_type": "google_news",
            "source_title": title,
            "source_snippet": summary_raw,
            "source_url": link,
            "published": published_str,
        })
    return out


def title_similarity(a, b):
    wa = set(normalize_for_match(a).split())
    wb = set(normalize_for_match(b).split())
    if not wa or not wb:
        return 0.0
    inter = len(wa & wb)
    return inter / max(len(wa), len(wb))


def lookup_mangaupdates_id(search_name):
    try:
        r = requests.post(
            "https://api.mangaupdates.com/v1/series/search",
            json={"search": search_name, "perpage": 5},
            headers={"User-Agent": "manga-news-bot"},
            timeout=20,
        )
        if r.status_code != 200:
            return None
        results = r.json().get("results") or []
    except Exception as e:
        print(f"[mu-search] error for {search_name}: {e}")
        return None

    best_id = None
    best_score = 0.0
    for row in results:
        rec = row.get("record") or {}
        sid = rec.get("series_id")
        if not sid:
            continue
        names = [rec.get("title") or ""]
        for assoc in (rec.get("associated") or []):
            if isinstance(assoc, dict) and assoc.get("title"):
                names.append(assoc["title"])
        score = max((title_similarity(search_name, n) for n in names if n), default=0.0)
        if score > best_score:
            best_score = score
            best_id = sid

    return best_id if best_score >= 0.72 else None


def fetch_mangaupdates_details(series_id):
    try:
        r = requests.get(
            f"https://api.mangaupdates.com/v1/series/{series_id}",
            headers={"User-Agent": "manga-news-bot"},
            timeout=20,
        )
        if r.status_code != 200:
            return None
        return r.json()
    except Exception as e:
        print(f"[mu-get] error for {series_id}: {e}")
        return None


def check_mangaupdates_status(series_key, display_title, search_name, mu_cache, seen_set):
    if not search_name or len(normalize_for_match(search_name)) < 3:
        return None

    now = int(time.time())
    cached = mu_cache.get(series_key)
    if not isinstance(cached, dict):
        cached = {}

    if cached.get("search_name") != search_name:
        cached = {"search_name": search_name}

    series_id = cached.get("mu_id")
    if series_id is None:
        # Retry failed lookups at most once every 7 days
        last_miss = int(cached.get("miss_at") or 0)
        if last_miss and (now - last_miss) < 7 * 86400:
            mu_cache[series_key] = cached
            return None
        series_id = lookup_mangaupdates_id(search_name)
        if not series_id:
            cached["miss_at"] = now
            mu_cache[series_key] = cached
            return None
        cached["mu_id"] = series_id
        cached.pop("miss_at", None)

    details = fetch_mangaupdates_details(series_id)
    if not details:
        mu_cache[series_key] = cached
        return None

    status_raw = norm(details.get("status") or "")
    mu_url = norm(details.get("url") or f"https://www.mangaupdates.com/series/{series_id}")
    prev_status = norm(cached.get("last_status") or "")

    cached["last_status"] = status_raw
    cached["checked_at"] = now
    mu_cache[series_key] = cached

    # Seed on first check without emitting historical status
    if not prev_status or not status_raw or status_raw == prev_status:
        return None

    if not STATUS_SIGNAL_RE.search(status_raw) and not STATUS_SIGNAL_RE.search(prev_status):
        return None

    fp = hash_text(f"mu|{series_key}|{prev_status}->{status_raw}")
    if fp in seen_set:
        return None

    return {
        "fingerprint": fp,
        "series_key": series_key,
        "series_title": display_title,
        "search_name": search_name,
        "source_type": "mangaupdates",
        "source_title": f"MangaUpdates status change for {search_name}",
        "source_snippet": f"Previous status: {prev_status} | New status: {status_raw}",
        "source_url": mu_url,
        "published": time.strftime("%Y-%m-%d", time.gmtime(now)),
    }


def strip_json_fences(raw_text):
    s = str(raw_text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


def filter_candidates_with_gemini(candidates):
    if not candidates or not GEMINI_API_KEY:
        return []

    payload_items = []
    for idx, c in enumerate(candidates):
        payload_items.append({
            "cid": idx,
            "tracked_series": c["search_name"],
            "display_name": c["series_title"],
            "source_type": c["source_type"],
            "headline": c["source_title"],
            "snippet": c["source_snippet"],
            "published": c["published"],
        })

    prompt = (
        "You are a strict news verifier for a Persian manga/manhwa tracking Telegram bot.\n"
        "Review each candidate item and decide if it is a REAL, CONFIRMED update about:\n"
        "- delay (chapter delayed / weekly break)\n"
        "- hiatus (temporary hiatus / author health break)\n"
        "- season_end (season finale / end of season)\n"
        "- return (official return date / resuming from hiatus / new season start)\n"
        "- cancel (cancelled / axed / abruptly ended)\n\n"
        "STRICT RULES:\n"
        "1. Mark relevant=false if the item is about a DIFFERENT work with a similar name, "
        "or about an anime/game/movie instead of the manga/manhwa itself.\n"
        "2. Mark relevant=false for routine chapter release articles, spoilers, countdowns, "
        "clickbait, rumors, or normal chapter count increments on MangaUpdates.\n"
        "3. Never invent dates or facts not present in the headline/snippet.\n"
        "4. For relevant=true items, write natural, concise Persian in headline_fa (max 90 chars) "
        "and summary_fa (1-2 clear sentences).\n\n"
        "Return ONLY a JSON array of objects with keys:\n"
        '[{"cid": 0, "relevant": true, "category": "hiatus", "headline_fa": "...", "summary_fa": "..."}]\n'
        "Allowed categories: delay, hiatus, season_end, return, cancel.\n\n"
        "Candidates:\n"
        + json.dumps(payload_items, ensure_ascii=False)
    )

    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    response_text = None
    for model in GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            r = requests.post(
                url,
                params={"key": GEMINI_API_KEY},
                json=body,
                timeout=45,
            )
            if r.status_code == 200:
                data = r.json()
                parts = (
                    data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [])
                )
                if parts and parts[0].get("text"):
                    response_text = parts[0]["text"]
                    break
            else:
                print(f"[gemini] {model} HTTP {r.status_code}: {r.text[:160]}")
        except Exception as e:
            print(f"[gemini] {model} error: {e}")

    if not response_text:
        return []

    try:
        parsed = json.loads(strip_json_fences(response_text))
    except Exception as e:
        print(f"[gemini] JSON parse error: {e}")
        return []

    if not isinstance(parsed, list):
        return []

    verified = []
    for item in parsed:
        if not isinstance(item, dict) or not item.get("relevant"):
            continue
        cid = item.get("cid")
        if not isinstance(cid, int) or cid < 0 or cid >= len(candidates):
            continue
        cat = str(item.get("category") or "delay").strip().lower()
        if cat not in CATEGORY_META:
            cat = "delay"
        headline_fa = norm(item.get("headline_fa") or "")
        summary_fa = norm(item.get("summary_fa") or "")
        if not headline_fa or not summary_fa:
            continue

        base = candidates[cid]
        verified.append({
            **base,
            "category": cat,
            "headline_fa": headline_fa,
            "summary_fa": summary_fa,
        })

    return verified


def send_admin_approval_card(news_item):
    icon, cat_label = CATEGORY_META.get(news_item["category"], ("📰", "خبر جدید"))
    src_label = "MangaUpdates" if news_item["source_type"] == "mangaupdates" else "Google News"

    text = (
        f"📰 <b>خبر جدید در انتظار تایید</b>\n\n"
        f"📚 <b>کار:</b> {escape_html(news_item['series_title'])}\n"
        f"{icon} <b>نوع:</b> {cat_label}\n"
        f"📝 <b>تیتر:</b> {escape_html(news_item['headline_fa'])}\n\n"
        f"{escape_html(news_item['summary_fa'])}\n\n"
        f"🔎 منبع: {src_label}"
    )

    rows = []
    if news_item.get("source_url", "").startswith("http"):
        rows.append([{"text": "🔗 مشاهده منبع خبر", "url": news_item["source_url"]}])
    rows.append([
        {"text": "✅ انتشار برای اعضا", "callback_data": f"news:pub:{news_item['id']}"},
        {"text": "❌ رد کردن", "callback_data": f"news:rej:{news_item['id']}"},
    ])

    return send_telegram_message(
        ADMIN_CHAT_ID,
        text,
        reply_markup={"inline_keyboard": rows},
        parse_mode="HTML",
    )


def main():
    if not GEMINI_API_KEY:
        msg = "❌ کلید GEMINI_API_KEY در Secrets گیت‌هاب تنظیم نشده است."
        print(msg)
        if MANUAL_TRIGGER:
            delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
            send_telegram_message(CHAT_ID, msg)
        return

    state, news_data = load_state_and_news()
    series_map = state.get("series") or {}
    if not series_map:
        if MANUAL_TRIGGER:
            delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
            send_telegram_message(CHAT_ID, "هنوز کاری در لیست ربات ثبت نشده است.")
        return

    seen_list = list(news_data.get("seen_hashes") or [])
    seen_set = set(seen_list)
    mu_cache = news_data.get("mu_cache") or {}

    raw_candidates = []
    for key, item in series_map.items():
        if not isinstance(item, dict):
            continue
        display_title = norm(item.get("title") or key)
        search_name = get_search_name(key, item)
        if not search_name:
            continue

        g_cands = fetch_google_news_candidates(key, display_title, search_name, seen_set)
        raw_candidates.extend(g_cands)
        time.sleep(0.35)

        mu_cand = check_mangaupdates_status(key, display_title, search_name, mu_cache, seen_set)
        if mu_cand:
            raw_candidates.append(mu_cand)
        time.sleep(0.25)

    print(f"[news] checked {len(series_map)} series, found {len(raw_candidates)} raw candidates.")

    verified_all = []
    for i in range(0, len(raw_candidates), MAX_CANDIDATES_PER_BATCH):
        batch = raw_candidates[i : i + MAX_CANDIDATES_PER_BATCH]
        verified_all.extend(filter_candidates_with_gemini(batch))
        if i + MAX_CANDIDATES_PER_BATCH < len(raw_candidates):
            time.sleep(1.5)

    # Mark all processed candidates as seen so rejected clickbait is not re-checked tomorrow
    for cand in raw_candidates:
        fp = cand["fingerprint"]
        if fp not in seen_set:
            seen_set.add(fp)
            seen_list.append(fp)

    pending = news_data.get("pending") or {}
    now = int(time.time())
    sent_count = 0

    for item in verified_all:
        nid = make_news_id()
        record = {
            "id": nid,
            "series_key": item["series_key"],
            "series_title": item["series_title"],
            "category": item["category"],
            "headline_fa": item["headline_fa"],
            "summary_fa": item["summary_fa"],
            "source_title": item["source_title"],
            "source_url": item["source_url"],
            "source_type": item["source_type"],
            "created_at": now,
        }
        pending[nid] = record
        if send_admin_approval_card(record):
            sent_count += 1
        time.sleep(0.2)

    news_data["pending"] = pending
    news_data["seen_hashes"] = seen_list
    news_data["mu_cache"] = mu_cache
    save_news_data(news_data)

    delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
    if MANUAL_TRIGGER:
        if sent_count > 0:
            send_telegram_message(
                CHAT_ID,
                f"✅ بررسی اخبار {len(series_map)} کار انجام شد.\n"
                f"📰 {sent_count} خبر جدید برای تایید شما ارسال شد.",
            )
        else:
            send_telegram_message(
                CHAT_ID,
                f"✅ بررسی اخبار {len(series_map)} کار انجام شد.\n"
                "خبر جدیدی درباره تأخیر، استراحت یا بازگشت کارها پیدا نشد.",
            )

    print(f"[news] done. verified={len(verified_all)}, sent_to_admin={sent_count}")


if __name__ == "__main__":
    main()
