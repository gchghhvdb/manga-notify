import os
import re
import html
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

PREFERRED_GEMINI_MODELS = (
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-flash-latest",
    "gemini-flash-lite-latest",
    "gemini-3-flash-preview",
)
MU_CACHE_VERSION = 2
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
    "episode", "chapter", "viewer", "read",
}


def norm(s):
    s = unicodedata.normalize("NFKC", str(s or ""))
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u00b4", "'").replace("`", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"')
    return s.strip()


def normalize_for_match(s, strip_apostrophe=False):
    s = html.unescape(norm(s)).lower()
    s = re.sub(r"<[^>]+>", " ", s)
    if strip_apostrophe:
        s = s.replace("'", "")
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
        s = str(raw).strip()
        # Strip trailing hex hashes (6+ hex chars with at least one letter or 8+ hex) and numeric IDs (e.g. -2729, -829743)
        s = re.sub(r"-(?:(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{6,}|\d{3,})$", "", s, flags=re.I)
        s = re.sub(r"^\d+[-_]+", "", s)
        s = re.sub(r"[-_]+", " ", s).strip()
        if not s or s.lower() in GENERIC_SLUGS or s.isdigit():
            continue
        if len(s) >= 4:
            return s.title()
    return ""


def get_search_names(key, item):
    """Returns (primary_search_name, alt_names_list) for a series entry."""
    raw_title = clean_user_title(item.get("title") or "")
    slug_name = slug_to_title(item.get("url") or "", key)

    primary = raw_title or slug_name
    if slug_name and raw_title:
        t_words = normalize_for_match(raw_title, strip_apostrophe=True).split()
        s_words = normalize_for_match(slug_name, strip_apostrophe=True).split()
        trailing_tag = bool(
            re.search(r"(?:[a-z]|\s)\d+$", raw_title, re.I)
            and not re.search(r"\d+$", slug_name)
        )
        # Prefer slug title when user gave a short nickname/tag (e.g. "ode", "the hero 2", "demon baby2")
        if (
            trailing_tag
            or (len(t_words) <= 2 and len(s_words) > len(t_words) and len(slug_name) >= len(raw_title) + 4)
            or (len(s_words) >= len(t_words) + 2 and len(slug_name) >= len(raw_title) + 6)
        ):
            primary = slug_name

    alts = []
    seen_norm = {normalize_for_match(primary, strip_apostrophe=True)}

    def add_alt(name):
        n = clean_user_title(name)
        if not n:
            return
        k = normalize_for_match(n, strip_apostrophe=True)
        if k and len(k) >= 4 and k not in seen_norm:
            seen_norm.add(k)
            alts.append(n)

    if raw_title:
        add_alt(raw_title)
    if slug_name:
        add_alt(slug_name)

    # Short main title before colon/dash for very long titles (e.g. "Reincarnation Coliseum: The Weakest...")
    for cand in (primary, raw_title):
        if ":" in cand:
            head = cand.split(":", 1)[0].strip()
            if len(normalize_for_match(head)) >= 8:
                add_alt(head)
        words = cand.split()
        if len(words) >= 8:
            # First 2-4 words often match the short base title on MU/News
            add_alt(" ".join(words[:3]))
            add_alt(" ".join(words[:2]))

    return primary, alts


def is_http_url(url):
    return isinstance(url, str) and bool(re.match(r"^https?://", url.strip(), re.I))


def _read_gist_file_text(file_obj):
    if not isinstance(file_obj, dict):
        return None
    if file_obj.get("truncated") and file_obj.get("raw_url"):
        raw_r = requests.get(file_obj["raw_url"], headers=GIST_HEADERS, timeout=30)
        raw_r.raise_for_status()
        return raw_r.text
    content = file_obj.get("content")
    return content if isinstance(content, str) else None


def load_gist_files():
    r = requests.get(GIST_API, headers=GIST_HEADERS, timeout=30)
    r.raise_for_status()
    payload = r.json()
    files = payload.get("files") if isinstance(payload, dict) else None
    if not isinstance(files, dict):
        raise ValueError("Gist response missing files object")
    return files


def load_state_and_news():
    files = load_gist_files()
    state = {"series": {}, "subscribers": []}
    if STATE_FILE in files:
        raw_state = _read_gist_file_text(files[STATE_FILE])
        if raw_state and raw_state.strip():
            loaded_state = json.loads(raw_state)
            if not isinstance(loaded_state, dict):
                raise ValueError("Invalid state.json payload")
            state = loaded_state

    news_data = {"pending": {}, "seen_hashes": [], "mu_cache": {}, "last_run": 0}
    if NEWS_FILE in files:
        raw_news = _read_gist_file_text(files[NEWS_FILE])
        if raw_news and raw_news.strip():
            loaded = json.loads(raw_news)
            if not isinstance(loaded, dict):
                raise ValueError("Invalid news.json payload")
            news_data.update(loaded)

    if not isinstance(news_data.get("pending"), dict):
        news_data["pending"] = {}
    if not isinstance(news_data.get("seen_hashes"), list):
        news_data["seen_hashes"] = []
    if not isinstance(news_data.get("mu_cache"), dict):
        news_data["mu_cache"] = {}
    return state, news_data


def merge_and_save_news_data(new_pending=None, remove_pending_ids=None, new_seen=None, mu_updates=None):
    """Reloads latest news.json before saving so concurrent admin approvals/rejections are preserved."""
    _, fresh = load_state_and_news()
    pending = fresh.get("pending") or {}
    for nid, record in (new_pending or {}).items():
        pending[nid] = record
    for nid in (remove_pending_ids or ()):
        pending.pop(nid, None)
    fresh["pending"] = pending

    seen = list(fresh.get("seen_hashes") or [])
    seen_set = set(seen)
    for fp in (new_seen or ()):
        if fp not in seen_set:
            seen_set.add(fp)
            seen.append(fp)
    fresh["seen_hashes"] = seen

    mu_cache = fresh.get("mu_cache") or {}
    for k, val in (mu_updates or {}).items():
        mu_cache[k] = val
    fresh["mu_cache"] = mu_cache

    save_news_data(fresh)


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
    safe_text = str(text or "")
    mode = parse_mode
    if len(safe_text) > 4096:
        if mode == "HTML":
            safe_text = html.unescape(re.sub(r"<[^>]+>", "", safe_text))
            mode = None
        safe_text = safe_text[:4093] + "..."
    payload = {
        "chat_id": str(chat_id),
        "text": safe_text,
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    if mode:
        payload["parse_mode"] = mode
    try:
        r = requests.post(f"{TG_BASE}/sendMessage", json=payload, timeout=30)
        data = r.json()
        if not isinstance(data, dict) or not data.get("ok"):
            desc = data.get("description") if isinstance(data, dict) else r.text[:160]
            print(f"[tg] send failed (HTTP {r.status_code}): {desc}")
            return False
        return True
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


def pick_gnews_query_name(primary, alts):
    # Very long titles (> 8 words) rarely appear verbatim in news headlines; use colon-head if available
    if ":" in primary:
        head = primary.split(":", 1)[0].strip()
        if len(normalize_for_match(head)) >= 8:
            return head
    if len(primary.split()) >= 9 and alts:
        for a in alts:
            w = a.split()
            if 2 <= len(w) <= 6 and len(normalize_for_match(a)) >= 10:
                return a
    return primary


def fetch_google_news_candidates(series_key, display_title, search_name, seen_set, series_keys=None):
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

        fp = hash_text(f"gnews|{normalize_for_match(search_name)}|{normalize_for_match(title)}")
        if fp in seen_set:
            continue

        summary_raw = html.unescape(re.sub(r"<[^>]+>", " ", norm(entry.get("summary") or "")))
        summary_raw = re.sub(r"\s+", " ", summary_raw).strip()[:320]
        published_str = norm(entry.get("published") or "")

        out.append({
            "fingerprint": fp,
            "series_key": series_key,
            "series_keys": list(series_keys) if series_keys else [series_key],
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
    best = 0.0
    for strip_ap in (False, True):
        na = normalize_for_match(a, strip_apostrophe=strip_ap)
        nb = normalize_for_match(b, strip_apostrophe=strip_ap)
        if not na or not nb:
            continue
        if na == nb:
            return 1.0

        wa = na.split()
        wb = nb.split()
        sa = set(wa)
        sb = set(wb)
        inter = len(sa & sb)
        score = inter / max(len(sa), len(sb))

        # Handle subtitle/prefix match (e.g. "Grand Blue" vs "Grand Blue Dreaming", or long subtitle vs base title)
        short_s, long_s = (na, nb) if len(na) <= len(nb) else (nb, na)
        short_w, long_w = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
        if long_s.startswith(short_s + " "):
            if len(short_w) >= 2 and len(short_s) >= 10:
                score = max(score, 0.86)
            elif len(short_w) >= 2 and len(short_w) / max(len(long_w), 1) >= 0.6:
                score = max(score, 0.84)
        elif set(short_w).issubset(set(long_w)):
            if len(short_w) >= 2 and len(short_w) / max(len(long_w), 1) >= 0.65:
                score = max(score, 0.80)

        if score > best:
            best = score
    return best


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


def search_mangaupdates_once(query_name, match_targets):
    try:
        r = requests.post(
            "https://api.mangaupdates.com/v1/series/search",
            json={"search": query_name, "perpage": 6},
            headers={"User-Agent": "manga-news-bot"},
            timeout=20,
        )
        if r.status_code != 200:
            return None, None
        results = r.json().get("results") or []
    except Exception as e:
        print(f"[mu-search] error for {query_name}: {e}")
        return None, None

    best_id = None
    best_score = 0.0
    top_candidate_id = None

    for idx, row in enumerate(results):
        rec = row.get("record") or {}
        sid = rec.get("series_id")
        if not sid:
            continue
        if idx == 0:
            top_candidate_id = sid

        names = []
        if row.get("hit_title"):
            names.append(row["hit_title"])
        if rec.get("title"):
            names.append(rec["title"])
        for assoc in (rec.get("associated") or []):
            if isinstance(assoc, dict) and assoc.get("title"):
                names.append(assoc["title"])

        score = 0.0
        for target in match_targets:
            for n in names:
                s = title_similarity(target, n)
                if s > score:
                    score = s

        if score > best_score:
            best_score = score
            best_id = sid

    if best_id and best_score >= 0.72:
        return best_id, None

    # Fallback: check full associated titles of top search hit (MU search omits 'associated' in summary)
    check_id = best_id if best_score >= 0.35 else top_candidate_id
    if check_id:
        details = fetch_mangaupdates_details(check_id)
        if details:
            names = [details.get("title") or ""]
            for assoc in (details.get("associated") or []):
                if isinstance(assoc, dict) and assoc.get("title"):
                    names.append(assoc["title"])
            score = 0.0
            for target in match_targets:
                for n in names:
                    s = title_similarity(target, n)
                    if s > score:
                        score = s
            if score >= 0.72:
                return check_id, details

    return None, None


def lookup_mangaupdates(primary_name, alt_names):
    queries = [primary_name]
    for a in alt_names:
        if a not in queries:
            queries.append(a)
    # Match against full names (avoid matching super-short 2-word fallback blindly against unrelated titles unless query itself is short)
    match_targets = [primary_name] + [a for a in alt_names if len(normalize_for_match(a)) >= 8]

    for q in queries[:3]:
        if len(normalize_for_match(q)) < 3:
            continue
        sid, prefetched_details = search_mangaupdates_once(q, match_targets)
        if sid:
            return sid, prefetched_details
        time.sleep(0.2)
    return None, None


def check_mangaupdates_group(group, mu_cache, seen_set):
    primary_key = group["primary_key"]
    all_keys = group["keys"]
    display_title = group["display_title"]
    search_name = group["search_name"]
    alt_names = group["alt_names"]

    if not search_name or len(normalize_for_match(search_name)) < 3:
        return None, False

    now = int(time.time())

    # Reuse existing valid cache entry from any key in this group
    cached = None
    for k in all_keys:
        entry = mu_cache.get(k)
        if isinstance(entry, dict) and entry.get("search_name") == search_name and entry.get("mu_id"):
            cached = dict(entry)
            break
    if cached is None:
        entry = mu_cache.get(primary_key)
        if isinstance(entry, dict) and entry.get("search_name") == search_name:
            cached = dict(entry)
        else:
            cached = {"search_name": search_name}

    series_id = cached.get("mu_id")
    details = None

    if series_id is None:
        last_miss = int(cached.get("miss_at") or 0)
        cached_ver = int(cached.get("v") or 1)
        # Retry immediately if cache version upgraded; otherwise wait 7 days
        if last_miss and cached_ver >= MU_CACHE_VERSION and (now - last_miss) < 7 * 86400:
            for k in all_keys:
                mu_cache[k] = dict(cached)
            return None, False

        series_id, details = lookup_mangaupdates(search_name, alt_names)
        if not series_id:
            cached["miss_at"] = now
            cached["v"] = MU_CACHE_VERSION
            for k in all_keys:
                mu_cache[k] = dict(cached)
            return None, False

        cached["mu_id"] = series_id
        cached["v"] = MU_CACHE_VERSION
        cached.pop("miss_at", None)

    if details is None:
        details = fetch_mangaupdates_details(series_id)
    if not details:
        for k in all_keys:
            mu_cache[k] = dict(cached)
        return None, True

    status_raw = norm(details.get("status") or "")
    mu_url = norm(details.get("url") or f"https://www.mangaupdates.com/series/{series_id}")
    prev_status = norm(cached.get("last_status") or "")

    cached["last_status"] = status_raw
    cached["checked_at"] = now
    cached["v"] = MU_CACHE_VERSION
    for k in all_keys:
        mu_cache[k] = dict(cached)

    # Seed on first check without emitting historical status
    if not prev_status or not status_raw or status_raw == prev_status:
        return None, True

    if not STATUS_SIGNAL_RE.search(status_raw) and not STATUS_SIGNAL_RE.search(prev_status):
        return None, True

    fp = hash_text(f"mu|{series_id}|{prev_status}->{status_raw}")
    if fp in seen_set:
        return None, True

    cand = {
        "fingerprint": fp,
        "series_key": primary_key,
        "series_keys": list(all_keys),
        "prev_status": prev_status,
        "series_title": display_title,
        "search_name": search_name,
        "source_type": "mangaupdates",
        "source_title": f"MangaUpdates status change for {search_name}",
        "source_snippet": f"Previous status: {prev_status} | New status: {status_raw}",
        "source_url": mu_url,
        "published": time.strftime("%Y-%m-%d", time.gmtime(now)),
    }
    return cand, True


def strip_json_fences(raw_text):
    s = str(raw_text or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
        s = re.sub(r"\s*```$", "", s)
    return s.strip()


_DISCOVERED_MODELS_CACHE = None


def parse_gemini_error(resp):
    try:
        err = resp.json().get("error") or {}
        msg = norm(err.get("message") or "")
        if msg:
            return f"HTTP {resp.status_code} ({msg[:75]})"
    except Exception:
        pass
    return f"HTTP {resp.status_code}"


def discover_gemini_models():
    """Queries Gemini API for active text Flash models so retired model names never cause 404."""
    global _DISCOVERED_MODELS_CACHE
    if _DISCOVERED_MODELS_CACHE is not None:
        return _DISCOVERED_MODELS_CACHE

    discovered = []
    api_err = ""
    auth_failed = False
    try:
        r = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            headers={"x-goog-api-key": GEMINI_API_KEY},
            params={"pageSize": 100},
            timeout=25,
        )
        if r.status_code == 200:
            models = r.json().get("models") or []
            skip_tokens = ("embedding", "imagen", "veo", "tts", "audio", "image", "robotics", "computer-use", "live", "gemma")
            available = []
            for m in models:
                if not isinstance(m, dict):
                    continue
                methods = m.get("supportedGenerationMethods") or []
                if "generateContent" not in methods:
                    continue
                name = str(m.get("name") or "").replace("models/", "").strip()
                low = name.lower()
                if not name or not low.startswith("gemini"):
                    continue
                if any(tok in low for tok in skip_tokens):
                    continue
                available.append(name)

            # 1. Preferred models that actually exist on this key
            for pref in PREFERRED_GEMINI_MODELS:
                if pref in available and pref not in discovered:
                    discovered.append(pref)

            # 2. Other active flash models (newest version first, stable before preview/exp)
            def model_sort_key(name):
                low = name.lower()
                m_ver = re.search(r"gemini-(\d+(?:\.\d+)?)", low)
                ver = float(m_ver.group(1)) if m_ver else 0.0
                is_flash = 1 if "flash" in low else 0
                is_stable = 0 if any(x in low for x in ("exp", "preview", "thinking")) else 1
                is_lite = 0 if "lite" in low else 1
                return (is_flash, ver, is_stable, is_lite, name)

            extras = [n for n in available if n not in discovered and "flash" in n.lower()]
            extras.sort(key=model_sort_key, reverse=True)
            discovered.extend(extras[:4])

            if not discovered and available:
                available.sort(key=model_sort_key, reverse=True)
                discovered.extend(available[:3])
        else:
            api_err = parse_gemini_error(r)
            if r.status_code in (401, 403) or (r.status_code == 400 and "api key" in r.text.lower()):
                auth_failed = True
            print(f"[gemini] list models failed: {api_err}")
    except Exception as e:
        api_err = str(e)[:80]
        print(f"[gemini] list models error: {e}")

    if not discovered and not auth_failed:
        fallback = list(PREFERRED_GEMINI_MODELS)
        if not api_err:
            _DISCOVERED_MODELS_CACHE = (fallback, "")
        return fallback, api_err

    _DISCOVERED_MODELS_CACHE = (discovered, api_err)
    return _DISCOVERED_MODELS_CACHE


def extract_gemini_text(data):
    candidates = data.get("candidates") or []
    if not candidates:
        return ""
    parts = (candidates[0].get("content") or {}).get("parts") or []
    texts = [
        p.get("text", "")
        for p in parts
        if isinstance(p, dict) and p.get("text") and not p.get("thought")
    ]
    if texts:
        return "".join(texts).strip()
    fallback = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
    return "".join(fallback).strip()


def filter_candidates_with_gemini(candidates):
    """Returns (verified_list, ok_bool, status_info_str)."""
    if not candidates:
        return [], True, "بدون خبر خام"
    if not GEMINI_API_KEY:
        return [], False, "کلید GEMINI_API_KEY تنظیم نشده"

    model_list, list_err = discover_gemini_models()
    if not model_list:
        return [], False, f"لیست مدل‌ها: {list_err}" if list_err else "مدل فعالی پیدا نشد"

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
    used_model = ""
    errors = []
    for model in model_list[:4]:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            r = requests.post(
                url,
                headers={"x-goog-api-key": GEMINI_API_KEY},
                json=body,
                timeout=45,
            )
            if r.status_code == 200:
                text = extract_gemini_text(r.json())
                if text:
                    response_text = text
                    used_model = model
                    break
                errors.append(f"{model}: empty")
            else:
                err_str = parse_gemini_error(r)
                errors.append(f"{model} {err_str}")
                print(f"[gemini] {model} {err_str}: {r.text[:220]}")
                # Stop early on invalid key / permission errors
                if r.status_code in (400, 401, 403) and "api key" in r.text.lower():
                    break
        except Exception as e:
            errors.append(f"{model}: {str(e)[:50]}")
            print(f"[gemini] {model} error: {e}")

    if not response_text:
        return [], False, " | ".join(errors[:2]) or "پاسخی از Gemini دریافت نشد"

    try:
        parsed = json.loads(strip_json_fences(response_text))
    except Exception as e:
        print(f"[gemini] JSON parse error: {e}")
        return [], False, f"خطای JSON ({used_model})"

    if not isinstance(parsed, list):
        return [], False, f"خروجی نامعتبر ({used_model})"

    verified = []
    seen_cids = set()
    for item in parsed:
        if not isinstance(item, dict) or not item.get("relevant"):
            continue
        cid = item.get("cid")
        if not isinstance(cid, int) or isinstance(cid, bool) or cid < 0 or cid >= len(candidates) or cid in seen_cids:
            continue
        seen_cids.add(cid)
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

    return verified, True, used_model


def build_work_groups(series_map):
    """Deduplicates entries pointing to the same work across multiple sites."""
    groups_by_norm = {}
    ordered = []

    for key, item in series_map.items():
        if not isinstance(item, dict):
            continue
        display_title = norm(item.get("title") or key)
        primary_name, alts = get_search_names(key, item)
        if not primary_name:
            continue

        group_id = normalize_for_match(primary_name, strip_apostrophe=True)
        if not group_id:
            continue

        grp = groups_by_norm.get(group_id)
        if not grp:
            grp = {
                "primary_key": key,
                "keys": [key],
                "display_title": display_title,
                "search_name": primary_name,
                "alt_names": list(alts),
            }
            groups_by_norm[group_id] = grp
            ordered.append(grp)
        else:
            grp["keys"].append(key)
            existing_norms = {normalize_for_match(grp["search_name"], True)} | {
                normalize_for_match(a, True) for a in grp["alt_names"]
            }
            for a in alts:
                na = normalize_for_match(a, True)
                if na and na not in existing_norms:
                    existing_norms.add(na)
                    grp["alt_names"].append(a)

    return ordered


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
    if is_http_url(news_item.get("source_url", "")):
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
    mu_cache = dict(news_data.get("mu_cache") or {})
    mu_updated_keys = set()
    work_groups = build_work_groups(series_map)

    raw_candidates = []
    gnews_raw_count = 0
    mu_raw_count = 0
    mu_matched_count = 0
    mu_missed_names = []

    for grp in work_groups:
        gnews_name = pick_gnews_query_name(grp["search_name"], grp["alt_names"])
        g_cands = fetch_google_news_candidates(
            grp["primary_key"], grp["display_title"], gnews_name, seen_set, series_keys=grp["keys"]
        )
        gnews_raw_count += len(g_cands)
        raw_candidates.extend(g_cands)
        time.sleep(0.3)

        mu_before = {k: dict(mu_cache[k]) if isinstance(mu_cache.get(k), dict) else mu_cache.get(k) for k in grp["keys"]}
        mu_cand, mu_ok = check_mangaupdates_group(grp, mu_cache, seen_set)
        for k in grp["keys"]:
            if mu_cache.get(k) != mu_before.get(k):
                mu_updated_keys.add(k)
        if mu_ok:
            mu_matched_count += 1
        else:
            mu_missed_names.append(grp["search_name"])
        if mu_cand:
            mu_raw_count += 1
            raw_candidates.append(mu_cand)
        time.sleep(0.2)

    print(
        f"[news] checked {len(work_groups)} unique works ({len(series_map)} entries) | "
        f"MU matched={mu_matched_count}/{len(work_groups)} | "
        f"raw candidates={len(raw_candidates)} (gnews={gnews_raw_count}, mu={mu_raw_count})"
    )

    verified_all = []
    processed_candidates = []
    gemini_ok_all = True
    gemini_status_str = "بدون خبر خام (نیازی به بررسی نبود)"

    if raw_candidates:
        gemini_models_used = []
        gemini_errors = []
        for i in range(0, len(raw_candidates), MAX_CANDIDATES_PER_BATCH):
            batch = raw_candidates[i : i + MAX_CANDIDATES_PER_BATCH]
            v_batch, ok, info = filter_candidates_with_gemini(batch)
            if ok:
                verified_all.extend(v_batch)
                processed_candidates.extend(batch)
                if info and info not in gemini_models_used:
                    gemini_models_used.append(info)
            else:
                gemini_ok_all = False
                gemini_errors.append(info)
            if i + MAX_CANDIDATES_PER_BATCH < len(raw_candidates):
                time.sleep(1.5)

        if gemini_ok_all:
            gemini_status_str = f"متصل ✅ ({', '.join(gemini_models_used)})"
        else:
            gemini_status_str = f"خطا ⚠️ ({' / '.join(gemini_errors[:2])})"

    # Only mark successfully processed candidates as seen (never drop candidates on transient Gemini error)
    processed_fps = set()
    new_seen = []
    for cand in processed_candidates:
        fp = cand["fingerprint"]
        processed_fps.add(fp)
        if fp not in seen_set:
            seen_set.add(fp)
            seen_list.append(fp)
            new_seen.append(fp)

    # Revert MangaUpdates last_status for candidates whose Gemini batch failed so changes are retried next run
    for cand in raw_candidates:
        if cand.get("source_type") == "mangaupdates" and cand["fingerprint"] not in processed_fps:
            prev_status = cand.get("prev_status", "")
            for k in cand.get("series_keys") or [cand["series_key"]]:
                entry = mu_cache.get(k)
                if isinstance(entry, dict):
                    entry["last_status"] = prev_status
                    mu_updated_keys.add(k)

    now = int(time.time())
    new_pending = {}
    records_to_send = []

    for item in verified_all:
        nid = make_news_id()
        s_keys = list(dict.fromkeys(item.get("series_keys") or [item["series_key"]]))
        record = {
            "id": nid,
            "series_key": item["series_key"],
            "series_keys": s_keys,
            "series_title": item["series_title"],
            "category": item["category"],
            "headline_fa": item["headline_fa"],
            "summary_fa": item["summary_fa"],
            "source_title": item["source_title"],
            "source_url": item["source_url"],
            "source_type": item["source_type"],
            "created_at": now,
        }
        new_pending[nid] = record
        records_to_send.append(record)

    mu_updates = {k: mu_cache[k] for k in mu_updated_keys if k in mu_cache}
    # Persist pending items BEFORE sending Telegram approval cards so immediate taps resolve cleanly
    merge_and_save_news_data(new_pending=new_pending, new_seen=new_seen, mu_updates=mu_updates)

    sent_count = 0
    failed_nids = []
    for record in records_to_send:
        if send_admin_approval_card(record):
            sent_count += 1
        else:
            failed_nids.append(record["id"])
        time.sleep(0.2)

    if failed_nids:
        merge_and_save_news_data(remove_pending_ids=failed_nids)

    delete_messages(CHAT_ID, CLEANUP_MSG_IDS)
    if MANUAL_TRIGGER:
        lines = [
            f"✅ <b>بررسی اخبار انجام شد</b> ({len(work_groups)} کار یکتا از {len(series_map)} لینک)",
            "",
            f"📚 شناسایی‌شده در MangaUpdates: <b>{mu_matched_count} از {len(work_groups)}</b>",
            f"🔎 خبرهای خام بررسی‌شده: <b>{len(raw_candidates)}</b> (Google News: {gnews_raw_count} | MU: {mu_raw_count})",
            f"🤖 وضعیت هوش مصنوعی: {escape_html(gemini_status_str)}",
            "",
        ]
        if sent_count > 0:
            lines.append(f"📰 <b>{sent_count} خبر جدید</b> برای تایید شما ارسال شد.")
        else:
            lines.append("خبر جدیدی درباره تأخیر، استراحت یا بازگشت کارها پیدا نشد.")

        if mu_missed_names:
            shown_miss = mu_missed_names[:10]
            miss_list = "\n".join(f"• {escape_html(n)}" for n in shown_miss)
            extra = f"\n… و {len(mu_missed_names) - len(shown_miss)} مورد دیگر" if len(mu_missed_names) > len(shown_miss) else ""
            lines.append(f"\n⚠️ <b>پیدانشده در MangaUpdates ({len(mu_missed_names)} مورد):</b>\n{miss_list}{extra}")

        send_telegram_message(CHAT_ID, "\n".join(lines), parse_mode="HTML")

    print(f"[news] done. verified={len(verified_all)}, sent_to_admin={sent_count}, gemini={gemini_status_str}")


if __name__ == "__main__":
    main()
