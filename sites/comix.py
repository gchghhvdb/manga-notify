"""Site adapter for Comix (comix.li / comix.ws / comix.st / comix.to).

Implements Mihon Comix.kt / SiteKey.kt / SiteKeys.kt API flow:
  1. Extracts `main-*.js` -> `secure-*.js` from the site homepage and evaluates it via
     Node.js (available on GitHub Actions) to obtain `(kid, 1088-byte material)`.
  2. Signs `/api/v1/manga/<hash_id>/chapters?page=1&limit=100&order[number]=desc&v=0&w=0`
     using the exact custom SHA-256 HMAC-like compression from `SiteKey.kt`.
  3. Decrypts `x-enc: 3` responses (2-byte big-endian offset + 1024-byte rotating XOR mask
     + raw deflate) and selects the best upload for the highest chapter number.
  4. Falls back cleanly to the existing DOM / embedded JSON / Camoufox browser parser
     if Node.js is unavailable, key extraction fails, or `/@waf/challenge` is triggered.
"""
import base64
import html as html_lib
import json
import re
import shutil
import struct
import subprocess
import time
import zlib
from urllib.parse import parse_qsl, quote, unquote, urljoin, urlparse

from bs4 import BeautifulSoup

from .common import (
    JSON_FREE_FALSE_RE,
    JSON_LOCK_BOOL_RE,
    JSON_LOCK_PRICE_RE,
    JSON_OBJ_RE,
    JSON_UNLOCK_TS_RE,
    SHORTCUT_LINK_TEXT_RE,
    _parse_timestamp,
    climb_chapter_row,
    deep_unescape,
    extract_embedded_page_urls,
    extract_json_chapter_locks,
    extract_selector_images,
    extract_ts_reader_images,
    has_hard_paid_marker,
    is_dead_href,
    is_ignored_chapter_href,
    is_in_excluded_section,
    looks_paid,
    match_chapter_num,
    norm,
    to_ascii_digits,
)

NAME = "comix"
DOMAINS = ("comix.li", "comix.ws", "comix.st", "comix.to")
READER_SELECTORS = (
    ".chapter-images",
    ".read-images",
    ".reader-images",
    ".images-container",
    "[class*='reader'] [class*='image']",
    "[class*='chapter-content']",
    "#readerarea",
    ".reading-content",
    "main",
)
# Slightly longer passive wait for JS SPA hydration / WAF check, scoped strictly to Comix.
BROWSER_WAITS_MS = (6000, 6000, 7000, 8000, 8000, 10000)
BROWSER_CHALLENGE_RELOAD_STEP = 4
BROWSER_EMPTY_RELOAD_STEP = 3

_OFFICIAL_GROUP_ID = 10702
_ENCRYPTED_BODY_VERSION = "3"
_MASK_SIZE = 1024
_SIGNED_PREFIX = b"z|"
_WAF_CHALLENGE_PATH = "/@waf/challenge"

_MAIN_SCRIPT_RE = re.compile(r"""<script[^>]+src=["']([^"']*/dist/main-[^"']+)["']""", re.I)
_SECURE_IMPORT_RE = re.compile(r"""\./(secure-[\w-]+\.js)""")

_TITLE_SEGMENT_RE = re.compile(r"/title/(([a-z0-9]{3,12})(?:-[^/?#]*)?)", re.I)
_CHAPTER_PATH_RE = re.compile(
    r"/title/([^/?#]+)/(\d+)(?:-(?:chapter|chap|ch)[-_]?(\d{1,5}(?:[.-]\d{1,3})?))?(?=/|[?#]|$)",
    re.I,
)
_REL_AGE_RE = re.compile(
    r"\b(just\s+now|yesterday|today)\b"
    r"|\b(an?|\d+)\s*(mo(?:nths?|s)?|years?|yrs?|y|weeks?|wks?|w|days?|d|hours?|hrs?|h|min(?:ute)?s?|m|sec(?:ond)?s?|s)\s+ago\b",
    re.I,
)
_UNIT_SECONDS = {
    "s": 1,
    "m": 60,
    "h": 3600,
    "d": 86400,
    "w": 604800,
    "mo": 2592000,
    "y": 31536000,
}
_DISABLED_CLASS_RE = re.compile(r"(?:^|\s)(?:pointer-events-none|disabled|is-disabled|chapter-locked)(?:\s|$)", re.I)
_COMIX_JSON_OBJ_HINT_RE = re.compile(r'"chapter_id"\s*:', re.I)
_COMIX_JSON_ID_RE = re.compile(r'"chapter_id"\s*:\s*"?(\d+)"?', re.I)
_COMIX_JSON_NUM_RE = re.compile(r'"number"\s*:\s*"?(\d{1,5}(?:\.\d{1,3})?)"?(?=[,\s}])', re.I)
_COMIX_JSON_TS_RE = re.compile(r'"(?:updated_at|created_at|published_at)"\s*:\s*(?:"([^"\\]{8,40})"|(\d{10,13}))', re.I)

_SHA256_K = (
    0x428A2F98, 0x71374491, 0xB5C0FBCF, 0xE9B5DBA5, 0x3956C25B, 0x59F111F1, 0x923F82A4, 0xAB1C5ED5,
    0xD807AA98, 0x12835B01, 0x243185BE, 0x550C7DC3, 0x72BE5D74, 0x80DEB1FE, 0x9BDC06A7, 0xC19BF174,
    0xE49B69C1, 0xEFBE4786, 0x0FC19DC6, 0x240CA1CC, 0x2DE92C6F, 0x4A7484AA, 0x5CB0A9DC, 0x76F988DA,
    0x983E5152, 0xA831C66D, 0xB00327C8, 0xBF597FC7, 0xC6E00BF3, 0xD5A79147, 0x06CA6351, 0x14292967,
    0x27B70A85, 0x2E1B2138, 0x4D2C6DFC, 0x53380D13, 0x650A7354, 0x766A0ABB, 0x81C2C92E, 0x92722C85,
    0xA2BFE8A1, 0xA81A664B, 0xC24B8B70, 0xC76C51A3, 0xD192E819, 0xD6990624, 0xF40E3585, 0x106AA070,
    0x19A4C116, 0x1E376C08, 0x2748774C, 0x34B0BCB5, 0x391C0CB3, 0x4ED8AA4A, 0x5B9CCA4F, 0x682E6FF3,
    0x748F82EE, 0x78A5636F, 0x84C87814, 0x8CC70208, 0x90BEFFFA, 0xA4506CEB, 0xBEF9A3F7, 0xC67178F2,
)

# Per-host cache: {host: (_SiteKey, fetched_mono)}
_SITE_KEY_CACHE = {}
_KEY_CACHE_TTL_SEC = 1800.0
_API_MIN_INTERVAL_SEC = 0.6
_LAST_API_CALL_MONO = 0.0

_NODE_KEY_RUNNER = (
    "import fs from 'node:fs';\n"
    "import vm from 'node:vm';\n"
    "const origin = process.argv[1] || 'https://comix.li';\n"
    "const u = new URL(origin);\n"
    "const modCode = fs.readFileSync(0, 'utf8');\n"
    "const noop = () => {};\n"
    "const mkStorage = () => { const m = new Map(); return { getItem: k => m.get(k) ?? null, setItem: (k,v) => m.set(k, String(v)), removeItem: k => m.delete(k), clear: () => m.clear() }; };\n"
    "function makeSandbox() {\n"
    "  const sb = {\n"
    "    location: { href: u.href, origin: u.origin, protocol: u.protocol, host: u.host, hostname: u.hostname, pathname: '/', search: '', hash: '' },\n"
    "    document: { createElement: () => ({ style: {}, setAttribute: noop, appendChild: noop }), querySelector: () => null, querySelectorAll: () => [], getElementsByTagName: () => [], head: { appendChild: noop }, body: { appendChild: noop }, cookie: '', domain: u.hostname, referrer: u.href, currentScript: null, addEventListener: noop, removeEventListener: noop },\n"
    "    navigator: { userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36', language: 'en-US', languages: ['en-US', 'en'], platform: 'Win32' },\n"
    "    localStorage: mkStorage(),\n"
    "    sessionStorage: mkStorage(),\n"
    "    screen: { width: 1920, height: 1080, availWidth: 1920, availHeight: 1040, colorDepth: 24 },\n"
    "    history: { pushState: noop, replaceState: noop },\n"
    "    addEventListener: noop,\n"
    "    removeEventListener: noop,\n"
    "    matchMedia: () => ({ matches: false, addListener: noop, removeListener: noop }),\n"
    "    requestAnimationFrame: fn => setTimeout(fn, 16),\n"
    "    setTimeout, clearTimeout, setInterval, clearInterval,\n"
    "    atob: globalThis.atob, btoa: globalThis.btoa,\n"
    "    TextEncoder: globalThis.TextEncoder, TextDecoder: globalThis.TextDecoder,\n"
    "    crypto: globalThis.crypto, URL: globalThis.URL, URLSearchParams: globalThis.URLSearchParams,\n"
    "    console: { log: noop, warn: noop, error: noop, debug: noop },\n"
    "  };\n"
    "  sb.window = sb; sb.self = sb; sb.top = sb; sb.parent = sb; sb.globalThis = sb;\n"
    "  return sb;\n"
    "}\n"
    "function findKeyIn(root) {\n"
    "  for (const name of Object.getOwnPropertyNames(root)) {\n"
    "    let holder;\n"
    "    try { holder = root[name]; } catch (e) { continue; }\n"
    "    if (!holder || typeof holder !== 'object') continue;\n"
    "    const proto = Object.getPrototypeOf(holder);\n"
    "    if (proto !== null && proto !== Object.prototype) continue;\n"
    "    for (const key of Object.getOwnPropertyNames(holder)) {\n"
    "      let value;\n"
    "      try { value = holder[key]; } catch (e) { continue; }\n"
    "      if (!value || typeof value !== 'object' || typeof value.kid !== 'string' || typeof value.material !== 'function') continue;\n"
    "      const material = value.material();\n"
    "      if (material && material.length === 1088) return value.kid + ',' + Array.from(material).join(',');\n"
    "    }\n"
    "  }\n"
    "  return null;\n"
    "}\n"
    "try {\n"
    "  const sb = makeSandbox();\n"
    "  const ctx = vm.createContext(sb);\n"
    "  const cleanCode = modCode.replace(/^\\s*export\\s+(?:default\\s+|\\{[^}]*\\}\\s*;?)/gm, '');\n"
    "  vm.runInContext(cleanCode, ctx, { filename: 'secure.js', timeout: 5000 });\n"
    "  const start = Date.now();\n"
    "  const tick = () => {\n"
    "    const res = findKeyIn(ctx);\n"
    "    if (res) { process.stdout.write(res); process.exit(0); }\n"
    "    if (Date.now() - start > 3000) { console.error('vm_key_not_found'); process.exit(2); }\n"
    "    setTimeout(tick, 100);\n"
    "  };\n"
    "  tick();\n"
    "} catch (err) {\n"
    "  console.error('vm_err: ' + String(err && err.stack || err));\n"
    "  process.exit(3);\n"
    "}\n"
)

def _rotr32(x, n):
    x &= 0xFFFFFFFF
    return ((x >> n) | ((x << (32 - n)) & 0xFFFFFFFF)) & 0xFFFFFFFF


class _SiteKey:
    """Exact Python port of Mihon Comix SiteKey.kt (custom SHA-256 signing + XOR/inflate decryption)."""

    def __init__(self, kid, material):
        if len(material) < 64 + _MASK_SIZE:
            raise ValueError("Comix key material too short")
        self.kid = str(kid)
        self.inner = list(struct.unpack(">8I", material[0:32]))
        self.outer = list(struct.unpack(">8I", material[32:64]))
        self.mask = bytes(material[64:64 + _MASK_SIZE])

    @staticmethod
    def _compress(iv, message):
        msg_len = len(message)
        blocks = (msg_len + 8) // 64 + 1
        padded = bytearray(blocks * 64)
        padded[:msg_len] = message
        padded[msg_len] = 0x80
        bit_len = (msg_len + 64) * 8
        padded[-8:] = struct.pack(">Q", bit_len)

        h = list(iv)
        k = _SHA256_K
        for blk in range(blocks):
            offset = blk * 64
            w = list(struct.unpack(">16I", padded[offset:offset + 64])) + [0] * 48
            for i in range(16, 64):
                s0 = _rotr32(w[i - 15], 7) ^ _rotr32(w[i - 15], 18) ^ (w[i - 15] >> 3)
                s1 = _rotr32(w[i - 2], 17) ^ _rotr32(w[i - 2], 19) ^ (w[i - 2] >> 10)
                w[i] = (w[i - 16] + s0 + w[i - 7] + s1) & 0xFFFFFFFF

            a, b, c, d, e, f, g, hh = h
            for i in range(64):
                s1 = _rotr32(e, 6) ^ _rotr32(e, 11) ^ _rotr32(e, 25)
                ch = (e & f) ^ ((~e & 0xFFFFFFFF) & g)
                t1 = (hh + s1 + ch + k[i] + w[i]) & 0xFFFFFFFF
                s0 = _rotr32(a, 2) ^ _rotr32(a, 13) ^ _rotr32(a, 22)
                maj = (a & b) ^ (a & c) ^ (b & c)
                t2 = (s0 + maj) & 0xFFFFFFFF
                hh, g, f = g, f, e
                e = (d + t1) & 0xFFFFFFFF
                d, c, b = c, b, a
                a = (t1 + t2) & 0xFFFFFFFF

            h[0] = (h[0] + a) & 0xFFFFFFFF
            h[1] = (h[1] + b) & 0xFFFFFFFF
            h[2] = (h[2] + c) & 0xFFFFFFFF
            h[3] = (h[3] + d) & 0xFFFFFFFF
            h[4] = (h[4] + e) & 0xFFFFFFFF
            h[5] = (h[5] + f) & 0xFFFFFFFF
            h[6] = (h[6] + g) & 0xFFFFFFFF
            h[7] = (h[7] + hh) & 0xFFFFFFFF

        return struct.pack(">8I", *h)

    @staticmethod
    def canonical(url):
        parsed = urlparse(url)
        path = parsed.path or ""
        if path.startswith("/api/v1"):
            path = path[len("/api/v1"):]
        indexes = {}
        params = []
        for name, value in parse_qsl(parsed.query, keep_blank_values=True):
            if name == "_":
                continue
            base = name.split("[", 1)[0]
            if name.endswith("[]"):
                idx = indexes.get(base, 0)
                indexes[base] = idx + 1
                params.append((base, "", idx, f"{base}[{idx}]={value}"))
            else:
                nested = name[len(base):]
                params.append((base, nested, 0, f"{name}={value}"))
        params.sort(key=lambda p: (p[0], p[1], p[2]))
        if not params:
            return path
        return path + "?" + "&".join(p[3] for p in params)

    def sign(self, url):
        inner_digest = self._compress(self.inner, _SIGNED_PREFIX + self.canonical(url).encode("utf-8"))
        digest = self._compress(self.outer, inner_digest)
        sig = base64.urlsafe_b64encode(digest[:12]).decode("ascii").rstrip("=")
        return f"{self.kid}~{sig}"

    def decrypt(self, data):
        if not data or len(data) < 2:
            raise ValueError("Encrypted response is too short")
        start = (data[0] << 8) | data[1]
        rotation = start % _MASK_SIZE
        mask = self.mask
        deflated = bytes(data[i + 2] ^ mask[(rotation + i) % _MASK_SIZE] for i in range(len(data) - 2))
        return zlib.decompress(deflated, -zlib.MAX_WBITS).decode("utf-8")


def _throttle_api():
    global _LAST_API_CALL_MONO
    if _API_MIN_INTERVAL_SEC <= 0:
        return
    now = time.monotonic()
    elapsed = now - _LAST_API_CALL_MONO
    if _LAST_API_CALL_MONO > 0 and elapsed < _API_MIN_INTERVAL_SEC:
        time.sleep(_API_MIN_INTERVAL_SEC - elapsed)
    _LAST_API_CALL_MONO = time.monotonic()


def _http_get(url, headers, requests_mod=None, timeout=25):
    try:
        from curl_cffi import requests as creq
    except Exception:
        creq = None

    if creq is not None:
        for fp in ("chrome131", "chrome124", "safari17_0"):
            _throttle_api()
            try:
                r = creq.get(url, headers=headers, impersonate=fp, timeout=timeout)
            except Exception:
                continue
            status = getattr(r, "status_code", 0)
            if status in (403, 503):
                continue
            return r
        return None

    if requests_mod is None:
        return None
    _throttle_api()
    try:
        return requests_mod.get(url, headers=headers, timeout=timeout)
    except Exception:
        return None


def _eval_secure_js_with_node(js_source, origin="https://comix.li"):
    """Evaluate Comix secure-*.js ES module using Node.js to extract (kid, 1088-byte material)."""
    node_bin = shutil.which("node")
    if not node_bin or not js_source:
        print(f"[comix-api] node_bin={node_bin}")
        return None

    try:
        proc = subprocess.run(
            [node_bin, "--input-type=module", "-e", _NODE_KEY_RUNNER, origin],
            input=js_source.encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=15,
            check=False,
        )
    except Exception as e:
        print(f"[comix-api] node run error: {e}")
        return None
    if proc.returncode != 0:
        err_msg = proc.stderr.decode("utf-8", errors="ignore").strip().replace("\n", " | ")
        print(f"[comix-api] node rc={proc.returncode} err={err_msg[:260]}")
        return None
    out = proc.stdout.decode("utf-8", errors="ignore").strip()
    if not out or "," not in out:
        return None
    parts = out.split(",")
    if len(parts) != 1 + 1088:
        return None
    try:
        kid = parts[0]
        material = bytes(int(x) & 0xFF for x in parts[1:])
        return _SiteKey(kid, material)
    except Exception:
        return None


def _get_site_key(origin, requests_mod=None, timeout=25, force_refresh=False):
    parsed = urlparse(origin)
    host = (parsed.netloc or "").lower()
    if not host:
        return None
    if not force_refresh and host in _SITE_KEY_CACHE:
        cached_key, ts = _SITE_KEY_CACHE[host]
        if (time.monotonic() - ts) < _KEY_CACHE_TTL_SEC:
            return cached_key

    doc_headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    home_resp = _http_get(f"{origin}/", doc_headers, requests_mod=requests_mod, timeout=timeout)
    if home_resp is None or getattr(home_resp, "status_code", 0) != 200:
        print(f"[comix-api] home failed: status={getattr(home_resp, 'status_code', None)}")
        return None
    if _WAF_CHALLENGE_PATH in str(getattr(home_resp, "url", "") or ""):
        print("[comix-api] home hit /@waf/challenge")
        return None

    m_main = _MAIN_SCRIPT_RE.search(getattr(home_resp, "text", "") or "")
    if not m_main:
        print("[comix-api] main-*.js not found in home HTML")
        return None
    main_url = urljoin(f"{origin}/", m_main.group(1))

    js_headers = {
        "Accept": "*/*",
        "Referer": f"{origin}/",
    }
    main_resp = _http_get(main_url, js_headers, requests_mod=requests_mod, timeout=timeout)
    if main_resp is None or getattr(main_resp, "status_code", 0) != 200:
        return None

    m_sec = _SECURE_IMPORT_RE.search(getattr(main_resp, "text", "") or "")
    if not m_sec:
        return None
    sec_url = urljoin(main_url, m_sec.group(1))

    sec_resp = _http_get(sec_url, js_headers, requests_mod=requests_mod, timeout=timeout)
    if sec_resp is None or getattr(sec_resp, "status_code", 0) != 200:
        return None

    key = _eval_secure_js_with_node(getattr(sec_resp, "text", "") or "", origin=origin)
    if key is not None:
        _SITE_KEY_CACHE[host] = (key, time.monotonic())
        print(f"[comix-api] extracted site key kid={key.kid} for {host}")
    else:
        print("[comix-api] failed to evaluate secure-*.js with Node.js")
    return key


def fetch_latest(series, requests_mod=None, timeout=30):
    """Fetch latest chapter via signed & decrypted Comix /api/v1 (Mihon Comix.kt flow)."""
    series_url = str((series or {}).get("url") or "").strip()
    full_slug, title_id = extract_title_parts(series_url)
    parsed = urlparse(series_url)
    if not title_id or not parsed.scheme or not parsed.netloc:
        return None

    origin = f"{parsed.scheme}://{parsed.netloc}"
    api_url = (
        f"{origin}/api/v1/manga/{quote(title_id, safe='')}/chapters"
        f"?page=1&limit=100&order[number]=desc&v=0&w=0"
    )
    api_headers = {
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
        "X-Requested-With": "XMLHttpRequest",
        "X-Rt": "0",
        "Referer": series_url,
    }

    payload = None
    for attempt in range(2):
        key = _get_site_key(origin, requests_mod=requests_mod, timeout=timeout, force_refresh=(attempt > 0))
        if key is None:
            return None
        signed_url = f"{api_url}&_={quote(key.sign(api_url), safe='~-_')}"
        resp = _http_get(signed_url, api_headers, requests_mod=requests_mod, timeout=timeout)
        if resp is None:
            return None
        status = getattr(resp, "status_code", 0)
        if status == 200:
            try:
                enc_hdr = ""
                hdrs = getattr(resp, "headers", None) or {}
                for k, v in hdrs.items():
                    if str(k).lower() == "x-enc":
                        enc_hdr = str(v).strip()
                        break
                if enc_hdr == _ENCRYPTED_BODY_VERSION:
                    raw_bytes = getattr(resp, "content", b"")
                    payload = json.loads(key.decrypt(raw_bytes))
                else:
                    payload = resp.json()
                break
            except Exception:
                return None

        # Retry once if server reports retired/invalid key.
        try:
            err_body = resp.json()
            code_val = str((err_body or {}).get("code") or "")
            if code_val in ("key_retired", "invalid_token") and attempt == 0:
                _SITE_KEY_CACHE.pop(parsed.netloc.lower(), None)
                continue
        except Exception:
            pass
        return None

    if not isinstance(payload, dict):
        return None
    result = payload.get("result")
    items = result.get("items") if isinstance(result, dict) else None
    if not isinstance(items, list) or not items:
        return None

    best = None
    for ch in items:
        if not isinstance(ch, dict):
            continue
        raw_num = ch.get("number")
        if raw_num is None:
            continue
        num_str = normalize_chapter_num(str(raw_num))
        if not num_str:
            continue
        try:
            num_val = float(num_str)
        except (TypeError, ValueError):
            continue

        ch_id = int(ch.get("id") or 0)
        votes = int(ch.get("votes") or 0)
        is_official = bool(ch.get("isOfficial") or ch.get("is_official"))
        grp = ch.get("group") if isinstance(ch.get("group"), dict) else {}
        is_official_group = (grp.get("id") == _OFFICIAL_GROUP_ID)

        raw_ch_url = str(ch.get("url") or "").strip()
        if raw_ch_url:
            ch_url = urljoin(f"{origin}/", raw_ch_url.lstrip("/"))
        elif full_slug and ch_id:
            ch_url = f"{origin}/title/{full_slug}/{ch_id}-chapter-{num_str}"
        else:
            ch_url = series_url

        # Mirrors Mihon Comix.kt deduplicateChapters tie-breaking:
        # highest chapter number -> official -> official group -> highest votes -> highest chapter id.
        rank = (num_val, 1 if is_official else 0, 1 if is_official_group else 0, votes, ch_id)
        if best is None or rank > best[0]:
            best = (rank, {"chapter": f"Chapter {num_str}", "url": ch_url, "_api_verified": True})

    return best[1] if best is not None else None


def extract_title_parts(url):
    path = unquote(html_lib.unescape(urlparse(str(url or "")).path or ""))
    m = _TITLE_SEGMENT_RE.search(path)
    if not m:
        return "", ""
    return m.group(1), m.group(2).lower()


def normalize_chapter_num(raw_num):
    s = to_ascii_digits(raw_num).strip().replace("-", ".")
    if not s:
        return None
    if re.fullmatch(r"\d{1,5}(?:\.\d{1,3})?", s):
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return s
    return None


def parse_relative_age_seconds(text):
    s = to_ascii_digits(text).lower()
    best = None
    for m in _REL_AGE_RE.finditer(s):
        word = m.group(1)
        if word:
            val = 0 if "now" in word else (43200 if word == "today" else 86400)
        else:
            qty_raw = m.group(2)
            qty = 1 if qty_raw in ("a", "an") else int(qty_raw)
            unit = m.group(3).lower()
            if unit.startswith("mo"):
                mult = _UNIT_SECONDS["mo"]
            else:
                mult = _UNIT_SECONDS.get(unit[0], 0)
            if not mult:
                continue
            val = qty * mult
        if best is None or val < best:
            best = val
    return best


def _extract_dom_candidates(soup, base_url, title_id, series_title, json_locked):
    cands = []
    pos = 0
    for a in soup.find_all("a"):
        if is_in_excluded_section(a, soup):
            continue
        href = (a.get("href") or "").strip()
        if is_ignored_chapter_href(href, base_url, DOMAINS):
            continue
        dead = is_dead_href(href)
        decoded_href = unquote(html_lib.unescape(href))
        row_el = climb_chapter_row(a, soup)
        a_text = norm(a.get_text(" ", strip=True))
        row_text = norm(row_el.get_text(" ", strip=True))

        if SHORTCUT_LINK_TEXT_RE.match(a_text) or SHORTCUT_LINK_TEXT_RE.match(row_text):
            continue

        upload_id = 0
        num = None
        if not dead:
            pm = _CHAPTER_PATH_RE.search(urlparse(urljoin(base_url, decoded_href)).path)
            if not pm:
                continue
            seg_slug = pm.group(1).lower()
            if title_id and not (seg_slug == title_id or seg_slug.startswith(title_id + "-")):
                continue
            upload_id = int(pm.group(2))
            if pm.group(3):
                num = normalize_chapter_num(pm.group(3))
        if not num:
            matched = match_chapter_num(a_text) or match_chapter_num(row_text)
            num = normalize_chapter_num(matched) if matched else None
        if not num:
            continue
        if dead and not (a_text or row_text):
            continue

        num_val = float(num)
        row_html = str(row_el)
        a_cls = " ".join(str(c) for c in (a.get("class") or []))
        row_cls = " ".join(str(c) for c in (row_el.get("class") or []))
        is_disabled = bool(
            a.has_attr("disabled")
            or row_el.has_attr("disabled")
            or _DISABLED_CLASS_RE.search(a_cls)
            or _DISABLED_CLASS_RE.search(row_cls)
        )
        hard_paid = has_hard_paid_marker(href, row_html) or is_disabled or (num_val in json_locked)
        is_paid = hard_paid or looks_paid(
            row_html, series_title=series_title, series_url=base_url
        )
        age = parse_relative_age_seconds(row_text)
        sort_age = -age if age is not None else float("-inf")
        full_url = urljoin(base_url, href) if not dead else base_url
        cands.append((num_val, sort_age, upload_id, -pos, num, full_url, is_paid, hard_paid))
        pos += 1
    return cands


def _extract_embedded_candidates(raw_html, base_url, full_slug, title_id, json_locked):
    if not raw_html:
        return []
    parsed = urlparse(str(base_url or ""))
    origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else "https://comix.li"
    blob = deep_unescape(raw_html)
    cands = []
    pos = 0

    if title_id:
        for m in re.finditer(
            r"(/title/" + re.escape(title_id) + r"(?:-[^\"'\s<>\\/]*)?/(\d+)-(?:chapter|chap|ch)[-_]?(\d{1,5}(?:[.-]\d{1,3})?))",
            blob,
            re.I,
        ):
            rel_path, cid_str, raw_num = m.group(1), m.group(2), m.group(3)
            num = normalize_chapter_num(raw_num)
            if not num:
                continue
            num_val = float(num)
            is_locked = num_val in json_locked
            cands.append((num_val, float("-inf"), int(cid_str), -pos, num, urljoin(origin, rel_path), is_locked, is_locked))
            pos += 1
    if cands:
        return cands

    if full_slug and "chapter_id" in blob:
        now = time.time()
        for m in JSON_OBJ_RE.finditer(blob):
            obj = m.group(0)
            if not _COMIX_JSON_OBJ_HINT_RE.search(obj):
                continue
            id_m = _COMIX_JSON_ID_RE.search(obj)
            num_m = _COMIX_JSON_NUM_RE.search(obj)
            if not id_m or not num_m:
                continue
            num = normalize_chapter_num(num_m.group(1))
            if not num:
                continue
            num_val = float(num)
            cid = int(id_m.group(1))
            is_locked = bool(
                num_val in json_locked
                or JSON_LOCK_BOOL_RE.search(obj)
                or JSON_FREE_FALSE_RE.search(obj)
                or JSON_LOCK_PRICE_RE.search(obj)
            )
            if not is_locked:
                for um in JSON_UNLOCK_TS_RE.finditer(obj):
                    uts = _parse_timestamp(um.group(1), um.group(2))
                    if uts is not None and uts > now + 60:
                        is_locked = True
                        break
            ts_val = float("-inf")
            ts_m = _COMIX_JSON_TS_RE.search(obj)
            if ts_m:
                parsed_ts = _parse_timestamp(ts_m.group(1), ts_m.group(2))
                if parsed_ts is not None:
                    ts_val = parsed_ts
            ch_url = f"{origin}/title/{full_slug}/{cid}-chapter-{num}"
            cands.append((num_val, ts_val, cid, -pos, num, ch_url, is_locked, is_locked))
            pos += 1
    return cands


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    if _WAF_CHALLENGE_PATH in (urlparse(str(base_url or "")).path or "").lower():
        return None
    full_slug, title_id = extract_title_parts(base_url)
    soup = BeautifulSoup(norm(html), "html.parser")
    json_locked = extract_json_chapter_locks(html)

    cands = _extract_dom_candidates(soup, base_url, title_id, series_title, json_locked)
    if not cands:
        cands = _extract_embedded_candidates(html, base_url, full_slug, title_id, json_locked)
    if not cands:
        return None

    if free_only:
        free_cands = [c for c in cands if not c[6]]
        if free_cands:
            cands = free_cands
        elif all(c[7] for c in cands) or len(cands) <= 8:
            return {"_all_paid": True} if allow_status else None

    # Sort by highest chapter number, then newest upload time, then highest upload_id, then DOM order.
    best = max(cands, key=lambda c: (c[0], c[1], c[2], c[3]))
    return {"chapter": f"Chapter {best[4]}", "url": best[5]}


def extract_images(html, base_url):
    ts_imgs = extract_ts_reader_images(html)
    if len(ts_imgs) >= 2:
        return ts_imgs
    json_imgs = extract_embedded_page_urls(html)
    dom_imgs = extract_selector_images(html, base_url, READER_SELECTORS)
    return dom_imgs if len(dom_imgs) >= len(json_imgs) + 2 else (json_imgs or dom_imgs)


def build_chapter_url(base_url, ch_num):
    # Each Comix chapter upload carries a unique numeric upload_id (e.g. 12007497-chapter-22).
    return None
def _extract_chapter_id(chapter_url):
    path = unquote(html_lib.unescape(urlparse(str(chapter_url or "")).path or ""))
    pm = _CHAPTER_PATH_RE.search(path)
    if pm:
        return pm.group(2)
    segs = [s for s in path.split("/") if s]
    if segs:
        last = segs[-1]
        if "-chapter-" in last.lower():
            cid = last.lower().split("-chapter-", 1)[0]
            if cid.isdigit():
                return cid
        if last.isdigit():
            return last
    return ""


def fetch_images(chapter_url, requests_mod=None, timeout=30):
    """Fetch chapter page URLs via signed & decrypted Comix /api/v1/chapters/<id> (Mihon Comix.kt getPageList)."""
    ch_url = str(chapter_url or "").strip()
    parsed = urlparse(ch_url)
    chapter_id = _extract_chapter_id(ch_url)
    if not chapter_id or not parsed.scheme or not parsed.netloc:
        return []

    origin = f"{parsed.scheme}://{parsed.netloc}"
    api_url = f"{origin}/api/v1/chapters/{quote(chapter_id, safe='')}?v=0&w=0"
    api_headers = {
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
        "X-Requested-With": "XMLHttpRequest",
        "X-Rt": "0",
        "Referer": ch_url,
    }

    payload = None
    for attempt in range(2):
        key = _get_site_key(origin, requests_mod=requests_mod, timeout=timeout, force_refresh=(attempt > 0))
        if key is None:
            return []
        signed_url = f"{api_url}&_={quote(key.sign(api_url), safe='~-_')}"
        resp = _http_get(signed_url, api_headers, requests_mod=requests_mod, timeout=timeout)
        if resp is None:
            return []
        status = getattr(resp, "status_code", 0)
        if status == 200:
            try:
                enc_hdr = ""
                hdrs = getattr(resp, "headers", None) or {}
                for k, v in hdrs.items():
                    if str(k).lower() == "x-enc":
                        enc_hdr = str(v).strip()
                        break
                if enc_hdr == _ENCRYPTED_BODY_VERSION:
                    raw_bytes = getattr(resp, "content", b"")
                    payload = json.loads(key.decrypt(raw_bytes))
                else:
                    payload = resp.json()
                break
            except Exception:
                return []

        try:
            err_body = resp.json()
            code_val = str((err_body or {}).get("code") or "")
            if code_val in ("key_retired", "invalid_token") and attempt == 0:
                _SITE_KEY_CACHE.pop(parsed.netloc.lower(), None)
                continue
        except Exception:
            pass
        return []

    if not isinstance(payload, dict):
        return []
    result = payload.get("result")
    pages = result.get("pages") if isinstance(result, dict) else None
    items = pages.get("items") if isinstance(pages, dict) else None
    if not isinstance(items, list) or not items:
        return []

    urls = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_u = str(item.get("url") or "").strip()
        if not raw_u:
            continue
        full_u = urljoin(f"{origin}/", raw_u)
        if full_u.startswith("http") and full_u not in seen:
            seen.add(full_u)
            urls.append(full_u)

    print(f"[comix-api] chapter {chapter_id}: fetched {len(urls)} page URLs")
    return urls
_ALT_HOSTS_FRAGMENT = "alt="

_FIND_KEY_JS = """() => {
    for (const name of Object.getOwnPropertyNames(globalThis)) {
        let holder;
        try { holder = globalThis[name]; } catch (e) { continue; }
        if (!holder || typeof holder !== 'object') continue;
        const proto = Object.getPrototypeOf(holder);
        if (proto !== null && proto !== Object.prototype) continue;
        for (const key of Object.getOwnPropertyNames(holder)) {
            let value;
            try { value = holder[key]; } catch (e) { continue; }
            if (!value || typeof value !== 'object' || typeof value.kid !== 'string' || typeof value.material !== 'function') continue;
            const material = value.material();
            if (material && material.length === 1088) return value.kid + ',' + Array.from(material).join(',');
        }
    }
    return null;
}"""


def _build_alt_hosts(pages_obj, host, index):
    """Exact Python port of Mihon Comix Dto.kt ChapterPages.altHosts()."""
    if not host or "." not in host or not isinstance(pages_obj, dict):
        return []
    label, domain = host.split(".", 1)
    alt = pages_obj.get("alt") if isinstance(pages_obj.get("alt"), list) else []
    alt2 = pages_obj.get("alt2")
    alt_node = pages_obj.get("alt_node")

    domains = []
    for d in (
        domain,
        (alt[index % len(alt)] if alt else None),
        (str(alt2).strip() if alt2 is not None and not isinstance(alt2, (dict, list, bool)) else None),
    ):
        if d and str(d).strip() and str(d).strip() not in domains:
            domains.append(str(d).strip())

    labels = []
    for l in (
        label,
        (str(alt_node).strip() if alt_node is not None and not isinstance(alt_node, (dict, list, bool)) else None),
    ):
        if l and str(l).strip() and str(l).strip() not in labels:
            labels.append(str(l).strip())

    out = []
    for l in labels:
        for d in domains:
            cand = f"{l}.{d}"
            if cand != host and cand not in out:
                out.append(cand)
    return out


def _extract_pages_with_alt_hosts(payload, origin):
    """Parses Comix /api/v1/chapters/<id> JSON into page URLs with Mihon #alt=host1,host2 fragments."""
    if not isinstance(payload, dict):
        return []
    result = payload.get("result")
    pages = result.get("pages") if isinstance(result, dict) else None
    items = pages.get("items") if isinstance(pages, dict) else None
    if not isinstance(items, list) or not items:
        return []

    urls = []
    seen = set()
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        raw_u = str(item.get("url") or "").strip()
        if not raw_u:
            continue
        full_u = urljoin(f"{origin}/", raw_u)
        if not full_u.startswith("http") or full_u in seen:
            continue
        seen.add(full_u)
        host = (urlparse(full_u).netloc or "").lower()
        alt_hosts = _build_alt_hosts(pages, host, idx)
        if alt_hosts:
            full_u = f"{full_u.split('#', 1)[0]}#{_ALT_HOSTS_FRAGMENT}{','.join(alt_hosts)}"
        urls.append(full_u)
    return urls


def _parse_site_key_csv(csv_str):
    if not csv_str or "," not in str(csv_str):
        return None
    parts = str(csv_str).strip().split(",")
    if len(parts) != 1 + 1088:
        return None
    try:
        kid = parts[0]
        material = bytes(int(x) & 0xFF for x in parts[1:])
        return _SiteKey(kid, material)
    except Exception:
        return None


def fetch_images_with_browser(chapter_url, page, clear_cf_fn=None, timeout=30):
    """Mihon-exact Comix flow inside Camoufox (SiteKeys.kt + SecureKey.kt + Comix.kt):
    1. Load Comix homepage in real browser (clears WAF/CF if present) and extract main-*.js -> secure-*.js.
    2. Execute secure-*.js directly as <script type="module"> on an origin-scoped page (exact SecureKey.kt loadData)
       and poll globalThis for the 1088-byte key material.
    3. Sign /api/v1/chapters/<id>?v=0&w=0, fetch via browser context, decrypt x-enc: 3, and return page URLs + #alt= hosts.
    """
    ch_url = str(chapter_url or "").strip()
    parsed = urlparse(ch_url)
    chapter_id = _extract_chapter_id(ch_url)
    if not chapter_id or not parsed.scheme or not parsed.netloc:
        return [], {}

    origin = f"{parsed.scheme}://{parsed.netloc}"
    try:
        page.goto(f"{origin}/", wait_until="domcontentloaded", timeout=45000)
    except Exception as e:
        print(f"[comix-mihon] home goto warn: {str(e)[:80]}")
    if callable(clear_cf_fn):
        try:
            clear_cf_fn(page, label="comix-key", max_attempts=6)
        except Exception:
            pass

    key = None
    try:
        key = _parse_site_key_csv(page.evaluate(_FIND_KEY_JS))
    except Exception:
        key = None

    if key is None:
        home_html = ""
        try:
            home_html = page.content() or ""
        except Exception:
            pass
        m_main = _MAIN_SCRIPT_RE.search(home_html)
        if not m_main:
            print("[comix-mihon] main-*.js not found in homepage HTML.")
            return [], {}
        main_url = urljoin(f"{origin}/", m_main.group(1))
        js_headers = {"Accept": "*/*", "Referer": f"{origin}/"}

        try:
            main_resp = page.context.request.get(main_url, headers=js_headers, timeout=25000)
            main_text = main_resp.text() if main_resp.status == 200 else ""
        except Exception as e:
            print(f"[comix-mihon] main-*.js fetch error: {e}")
            main_text = ""

        m_sec = _SECURE_IMPORT_RE.search(main_text)
        if not m_sec:
            print("[comix-mihon] secure-*.js import not found in main-*.js.")
            return [], {}
        sec_url = urljoin(main_url, m_sec.group(1))

        try:
            sec_resp = page.context.request.get(sec_url, headers=js_headers, timeout=25000)
            sec_source = sec_resp.text() if sec_resp.status == 200 else ""
        except Exception as e:
            print(f"[comix-mihon] secure-*.js fetch error: {e}")
            sec_source = ""

        if not sec_source:
            print("[comix-mihon] empty secure-*.js source.")
            return [], {}

        # Exact SecureKey.kt behavior: serve <script type="module">sec_source</script> at origin
        key_page_url = f"{origin}/__comix_secure_key__"
        html_doc = f"<!doctype html><html><head><meta charset='utf-8'></head><body><script type='module'>{sec_source}</script></body></html>"

        def _serve_key_page(route):
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html_doc)

        page.route(key_page_url, _serve_key_page)
        try:
            page.goto(key_page_url, wait_until="domcontentloaded", timeout=20000)
            for _ in range(30):
                try:
                    raw_csv = page.evaluate(_FIND_KEY_JS)
                except Exception:
                    raw_csv = None
                key = _parse_site_key_csv(raw_csv)
                if key is not None:
                    print(f"[comix-mihon] extracted site key in Camoufox: kid={key.kid}")
                    break
                page.wait_for_timeout(300)
        finally:
            try:
                page.unroute(key_page_url, _serve_key_page)
            except Exception:
                pass

    if key is None:
        print("[comix-mihon] key not found after executing secure-*.js in Camoufox.")
        return [], {}

    api_url = f"{origin}/api/v1/chapters/{quote(chapter_id, safe='')}?v=0&w=0"
    signed_url = f"{api_url}&_={quote(key.sign(api_url), safe='~-_')}"
    api_headers = {
        "Accept": "application/json",
        "Accept-Language": "en-US,en;q=0.9",
        "X-Requested-With": "XMLHttpRequest",
        "X-Rt": "0",
        "Referer": ch_url,
    }

    payload = None
    try:
        resp = page.context.request.get(signed_url, headers=api_headers, timeout=int(timeout * 1000))
        if resp.status == 200:
            enc_hdr = ""
            for k, v in (resp.headers or {}).items():
                if str(k).lower() == "x-enc":
                    enc_hdr = str(v).strip()
                    break
            raw_bytes = resp.body()
            if enc_hdr == _ENCRYPTED_BODY_VERSION:
                payload = json.loads(key.decrypt(raw_bytes))
            else:
                payload = json.loads(raw_bytes.decode("utf-8"))
        else:
            print(f"[comix-mihon] API status={resp.status}")
    except Exception as e:
        print(f"[comix-mihon] API fetch error: {e}")

    urls = _extract_pages_with_alt_hosts(payload, origin) if payload else []
    cookies = {c["name"]: c["value"] for c in page.context.cookies()}
    print(f"[comix-mihon] chapter {chapter_id}: fetched {len(urls)} exact page URLs from API.")
    return urls, cookies
