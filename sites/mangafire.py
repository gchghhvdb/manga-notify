"""Site adapter for MangaFire (mangafire.to) — Mihon API v2 implementation.

Implements the exact MangaFire v2 protocol:
  - Daily VRF key extraction (`prefix`, `HMAC`, `AES-GCM`) from `polyfill-*.js`
    via `SubtleCrypto.prototype.importKey` hook inside Camoufox.
  - Time-synced HMAC-SHA256 `?vrf=` signing (10-minute base36 server periods).
  - Transparent AES-GCM (12-byte IV) + raw deflate response decryption (`x-enc: 1`).
  - Automatic `key_retired` re-keying and OpenCV shape-captcha WAF solver (`/@waf/solver`).
  - Chapter monitoring (`/api/v2/titles/{hid}/chapters`, free-only) and
    direct page list fetching (`/api/v2/chapters/{id}` / `/api/v2/volumes/{id}`).
"""
import base64
from email.utils import parsedate_to_datetime
import hashlib
import hmac
import json
import re
import time
import zlib
from urllib.parse import parse_qs, urljoin, urlparse

NAME = "mangafire"
DOMAINS = ("mangafire.",)
READER_SELECTORS = (".pages", ".reader", "#reader", ".reading-content", "main")
REQUIRES_BROWSER_API = True

_POLYFILL_RE = re.compile(r'https?:[^"\'\s<>]+/polyfill-[^"\'\s<>]+\.js', re.I)
_POLYFILL_REL_RE = re.compile(r'["\'](/[^"\'\s<>]*polyfill-[^"\'\s<>]+\.js)["\']', re.I)
_TITLE_SEG_RE = re.compile(
    r"^/title/([^/?#]+)(?:/(chapter|volume)/([^/?#]+))?",
    re.I,
)
_LEGACY_SEG_RE = re.compile(
    r"^/(?:manga|read)/([^/?#]+)(?:/([a-z]{2}(?:-[a-z]{2,3})?))?(?:/chapter-(\d+(?:\.\d+)?))?",
    re.I,
)
_LANG_MAP = {
    "es-419": "es-la",
    "pt-br": "pt-br",
    "pt-BR": "pt-br",
}
_VALID_LANGS = {"en", "es", "es-la", "fr", "ja", "pt", "pt-br"}
_BASE36_ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyz"

# In-process cache per origin: {"keys": dict, "time_offset": float}
_VRF_CACHE = {}

# Mihon OpenCV shape-captcha solver HTML (zlib + base64)
_SOLVER_HTML_ZLIB_B64 = (
    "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"
)


def _get_solver_html():
    return zlib.decompress(base64.b64decode(_SOLVER_HTML_ZLIB_B64)).decode("utf-8")


def _normalize_url(url):
    raw = str(url or "").strip()
    if not raw:
        return ""
    p = urlparse(raw)
    scheme = (p.scheme or "https").lower()
    if scheme not in ("http", "https"):
        scheme = "https"
    netloc = (p.netloc or "").lower()
    if not netloc:
        return ""
    path = p.path or ""
    query = f"?{p.query}" if p.query else ""
    return f"{scheme}://{netloc}{path}{query}"


def _site_origin(url):
    p = urlparse(_normalize_url(url))
    if not p.netloc:
        return "https://mangafire.to"
    return f"{p.scheme}://{p.netloc}"


def _hid_from_segment(seg):
    part = str(seg or "").strip().strip("/")
    if not part:
        return ""
    if "." in part:
        return part.rsplit(".", 1)[-1]
    if "-" in part:
        return part.split("-", 1)[0]
    return part


def _extract_url_info(url):
    """Parses any MangaFire URL into origin, hid, manga_path, lang, chapter_id, is_volume, legacy_ch_num."""
    clean = _normalize_url(url)
    p = urlparse(clean)
    origin = _site_origin(clean)
    path = p.path or ""
    qs = parse_qs(p.query or "")

    hid = ""
    manga_path = ""
    chapter_id = ""
    is_volume = False
    legacy_ch_num = ""
    lang = "en"

    q_lang = (qs.get("lang") or qs.get("language") or [""])[0].strip()
    if q_lang:
        mapped = _LANG_MAP.get(q_lang, q_lang.lower())
        if mapped in _VALID_LANGS:
            lang = mapped

    m_title = _TITLE_SEG_RE.match(path)
    if m_title:
        seg = m_title.group(1)
        hid = _hid_from_segment(seg)
        manga_path = f"/title/{seg}"
        kind = (m_title.group(2) or "").lower()
        cid = (m_title.group(3) or "").strip()
        if kind and cid:
            chapter_id = cid
            is_volume = (kind == "volume")
    else:
        m_leg = _LEGACY_SEG_RE.match(path)
        if m_leg:
            seg = m_leg.group(1)
            hid = _hid_from_segment(seg)
            if m_leg.group(2):
                mapped = _LANG_MAP.get(m_leg.group(2), m_leg.group(2).lower())
                if mapped in _VALID_LANGS:
                    lang = mapped
            if m_leg.group(3):
                legacy_ch_num = m_leg.group(3)

    return {
        "origin": origin,
        "hid": hid,
        "manga_path": manga_path,
        "lang": lang,
        "chapter_id": chapter_id,
        "is_volume": is_volume,
        "legacy_ch_num": legacy_ch_num,
    }


def _to_base36(n):
    val = int(n)
    if val == 0:
        return "0"
    neg = val < 0
    val = abs(val)
    chars = []
    while val:
        val, rem = divmod(val, 36)
        chars.append(_BASE36_ALPHABET[rem])
    return ("-" if neg else "") + "".join(reversed(chars))


def _sign_api_url(api_url, keys, time_offset_s):
    """Exact port of Mihon VrfSigner.sign()."""
    now_ms = int((time.monotonic() + float(time_offset_s)) * 1000)
    period = _to_base36(now_ms // 600_000)
    parsed = urlparse(api_url)
    target = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    mac = hmac.new(
        bytes.fromhex(keys["sign"]),
        f"{period}\n{target}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    sig = base64.urlsafe_b64encode(mac).decode("ascii")[:16]
    vrf = f"{keys['prefix']}.{period}.{sig}"
    sep = "&" if parsed.query else "?"
    return f"{api_url}{sep}vrf={vrf}"


def _decrypt_api_body(raw_bytes, x_enc, keys):
    """Exact port of Mihon VrfSigner x-enc=1 decryption (12-byte IV + AES-GCM + raw deflate)."""
    if str(x_enc or "").strip() == "1":
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        if len(raw_bytes) <= 12:
            raise ValueError("Encrypted MangaFire payload too short")
        iv = raw_bytes[:12]
        ciphertext = raw_bytes[12:]
        plain = AESGCM(bytes.fromhex(keys["data"])).decrypt(iv, ciphertext, None)
        inflated = zlib.decompress(plain, -zlib.MAX_WBITS)
        return json.loads(inflated.decode("utf-8"))
    return json.loads(raw_bytes.decode("utf-8"))


def _keys_page_html(script_url):
    safe_script = json.dumps(str(script_url))
    return (
        '<!DOCTYPE html>\n'
        '<html><head><meta charset="utf-8"><title>MF Keys</title></head><body>\n'
        '<script type="module">\n'
        'window.__mfKeysDone = false;\n'
        'window.__mfKeysData = null;\n'
        '(async () => {\n'
        '  const keys = {};\n'
        '  const origImportKey = SubtleCrypto.prototype.importKey;\n'
        '  SubtleCrypto.prototype.importKey = function (format, key, algorithm) {\n'
        '    try {\n'
        '      const algName = (typeof algorithm === "string") ? algorithm : (algorithm && algorithm.name);\n'
        '      if (key && algName) {\n'
        '        let bytes = null;\n'
        '        if (key instanceof ArrayBuffer) bytes = new Uint8Array(key);\n'
        '        else if (ArrayBuffer.isView(key)) bytes = new Uint8Array(key.buffer, key.byteOffset, key.byteLength);\n'
        '        if (bytes) {\n'
        '          keys[algName] = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");\n'
        '        }\n'
        '      }\n'
        '    } catch (_) {}\n'
        '    return origImportKey.apply(this, arguments);\n'
        '  };\n'
        '  try {\n'
        f'    const site = await import({safe_script});\n'
        '    const sign = Object.values(site).find((v) => typeof v === "function" && v.length === 2);\n'
        '    if (!sign) {\n'
        '      window.__mfKeysData = { error: "sign_fn_not_found" };\n'
        '      return;\n'
        '    }\n'
        '    const res = await sign({ url: location.origin + "/api/v2/me" }, (config) => config.url);\n'
        '    const signedUrl = (typeof res === "string") ? res : (res && res.url);\n'
        '    if (!signedUrl) {\n'
        '      window.__mfKeysData = { error: "no_signed_url" };\n'
        '      return;\n'
        '    }\n'
        '    const vrf = new URL(signedUrl, location.origin).searchParams.get("vrf") || "";\n'
        '    const prefix = vrf.split(".")[0] || "";\n'
        '    window.__mfKeysData = {\n'
        '      prefix,\n'
        '      sign: keys["HMAC"] || "",\n'
        '      data: keys["AES-GCM"] || "",\n'
        '    };\n'
        '  } catch (e) {\n'
        '    window.__mfKeysData = { error: String(e) };\n'
        '  } finally {\n'
        '    SubtleCrypto.prototype.importKey = origImportKey;\n'
        '    window.__mfKeysDone = true;\n'
        '  }\n'
        '})();\n'
        '</script>\n'
        '</body></html>'
    )


def _find_polyfill_url(html_text, origin):
    if not html_text:
        return ""
    m = _POLYFILL_RE.search(html_text)
    if m:
        return m.group(0)
    m2 = _POLYFILL_REL_RE.search(html_text)
    if m2:
        return urljoin(f"{origin}/", m2.group(1))
    return ""


def _parse_server_time_offset(date_header):
    if date_header:
        try:
            dt = parsedate_to_datetime(date_header)
            return dt.timestamp() - time.monotonic()
        except Exception:
            pass
    return time.time() - time.monotonic()


def _wait_cf_basic(page, max_steps=6):
    for _ in range(max_steps):
        try:
            title = (page.title() or "").lower()
            if not any(tok in title for tok in ("just a moment", "attention required", "checking your browser", "security check")):
                return
        except Exception:
            return
        page.wait_for_timeout(3000)


def _extract_vrf_keys_in_browser(page, origin, clear_cf_fn=None, force_refresh=False):
    cached = _VRF_CACHE.get(origin)
    if cached and not force_refresh:
        return cached["keys"], cached["time_offset"]

    date_hdr = ""
    home_url = f"{origin}/"
    try:
        resp = page.goto(home_url, wait_until="domcontentloaded", timeout=60000)
        if resp is not None:
            hdrs = getattr(resp, "headers", None) or {}
            date_hdr = hdrs.get("date") or hdrs.get("Date") or ""
    except Exception as e:
        if "NS_BINDING_ABORTED" not in str(e):
            raise
        page.wait_for_timeout(3000)

    if callable(clear_cf_fn):
        try:
            clear_cf_fn(page, label="mangafire-home", max_attempts=7)
        except Exception:
            _wait_cf_basic(page)
    else:
        _wait_cf_basic(page)

    page.wait_for_timeout(1200)
    html_text = page.content() or ""
    script_url = _find_polyfill_url(html_text, origin)

    if not script_url:
        try:
            script_url = page.evaluate(
                """() => {
                    for (const el of document.querySelectorAll('script[src], link[href]')) {
                        const u = el.src || el.href || '';
                        if (u.includes('polyfill-') && u.includes('.js')) return u;
                    }
                    return '';
                }"""
            ) or ""
        except Exception:
            script_url = ""

    if not script_url:
        raise RuntimeError("MangaFire polyfill script URL not found on homepage")

    time_offset = _parse_server_time_offset(date_hdr)
    keys_route_url = f"{origin}/__mf_vrf_keys__"
    keys_html = _keys_page_html(script_url)

    def _fulfill_keys(route):
        route.fulfill(status=200, content_type="text/html; charset=utf-8", body=keys_html)

    page.route(keys_route_url, _fulfill_keys)
    try:
        page.goto(keys_route_url, wait_until="domcontentloaded", timeout=45000)
        keys_data = None
        for _ in range(40):
            done = page.evaluate("() => Boolean(window.__mfKeysDone)")
            if done:
                keys_data = page.evaluate("() => window.__mfKeysData")
                break
            page.wait_for_timeout(350)
    finally:
        try:
            page.unroute(keys_route_url)
        except Exception:
            pass

    if not isinstance(keys_data, dict) or not keys_data.get("prefix") or not keys_data.get("sign") or not keys_data.get("data"):
        err = keys_data.get("error") if isinstance(keys_data, dict) else "timeout"
        raise RuntimeError(f"MangaFire VRF key extraction failed: {err}")

    _VRF_CACHE[origin] = {"keys": keys_data, "time_offset": time_offset}
    print(f"[mangafire-v2] extracted VRF keys (prefix={keys_data['prefix']}).")
    return keys_data, time_offset


def _solve_waf_captcha_in_browser(page, origin):
    """Runs Mihon's OpenCV shape-selecting solver on https://mangafire.to/@waf/solver to obtain waf_pass."""
    solver_url = f"{origin}/@waf/solver"
    solver_html = _get_solver_html()
    print("[mangafire-v2] 403 captcha_required detected; running OpenCV WAF solver...")

    def _fulfill_solver(route):
        route.fulfill(status=200, content_type="text/html; charset=utf-8", body=solver_html)

    page.route(solver_url, _fulfill_solver)
    solved = False
    try:
        page.goto(solver_url, wait_until="domcontentloaded", timeout=60000)
        for _ in range(120):
            try:
                done = page.evaluate("() => Boolean(window.__mfSolverDone)")
            except Exception:
                done = False
            if done:
                try:
                    solved = bool(page.evaluate("() => Boolean(window.__mfSolverResult)"))
                except Exception:
                    solved = False
                break
            page.wait_for_timeout(500)
    finally:
        try:
            page.unroute(solver_url)
        except Exception:
            pass

    if not solved:
        try:
            for c in page.context.cookies([origin]):
                if c.get("name") == "waf_pass" and c.get("value"):
                    solved = True
                    break
        except Exception:
            pass

    print(f"[mangafire-v2] WAF solver finished (solved={solved}).")
    return solved


def _browser_fetch_raw(page, signed_url, origin):
    """Fetches a signed /api/v2/ endpoint using the browser page's native fetch (exact headers & cookies)."""
    cur = getattr(page, "url", "") or ""
    if not cur.startswith(origin):
        try:
            page.goto(f"{origin}/", wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(800)
        except Exception:
            pass

    res = page.evaluate(
        """async (u) => {
            try {
                const r = await fetch(u, {
                    method: 'GET',
                    credentials: 'include',
                    headers: { 'Accept': 'application/json' },
                });
                const xEnc = r.headers.get('x-enc') || '';
                const dateHdr = r.headers.get('date') || '';
                const buf = await r.arrayBuffer();
                const bytes = new Uint8Array(buf);
                let bin = '';
                const chunk = 0x4000;
                for (let i = 0; i < bytes.length; i += chunk) {
                    bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
                }
                return { ok: true, status: r.status, xEnc, dateHdr, b64: btoa(bin) };
            } catch (e) {
                return { ok: false, status: 0, error: String(e) };
            }
        }""",
        signed_url,
    )

    if isinstance(res, dict) and res.get("ok"):
        raw_bytes = base64.b64decode(res.get("b64") or "")
        return int(res.get("status") or 0), raw_bytes, res.get("xEnc") or "", res.get("dateHdr") or ""

    # Fallback to Playwright context request
    resp = page.context.request.get(
        signed_url,
        headers={"Accept": "application/json", "Referer": f"{origin}/"},
        timeout=30000,
    )
    hdrs = resp.headers or {}
    return (
        resp.status,
        resp.body(),
        hdrs.get("x-enc") or hdrs.get("X-Enc") or "",
        hdrs.get("date") or hdrs.get("Date") or "",
    )


def _api_get_json(page, origin, api_path_with_query, clear_cf_fn=None):
    """Performs a signed MangaFire API v2 GET with auto key-refresh, WAF solving, and AES-GCM decryption."""
    keys, time_offset = _extract_vrf_keys_in_browser(page, origin, clear_cf_fn=clear_cf_fn, force_refresh=False)
    base_api_url = f"{origin}{api_path_with_query}"

    retried_key = False
    retried_waf = False

    for _ in range(4):
        signed_url = _sign_api_url(base_api_url, keys, time_offset)
        status, raw_bytes, x_enc, date_hdr = _browser_fetch_raw(page, signed_url, origin)

        if date_hdr:
            time_offset = _parse_server_time_offset(date_hdr)
            if origin in _VRF_CACHE:
                _VRF_CACHE[origin]["time_offset"] = time_offset

        if status == 200:
            return _decrypt_api_body(raw_bytes, x_enc, keys)

        body_preview = raw_bytes[:1024].decode("utf-8", errors="ignore")
        if status == 403 and '"key_retired"' in body_preview and not retried_key:
            retried_key = True
            print("[mangafire-v2] key_retired received; refreshing VRF keys...")
            keys, time_offset = _extract_vrf_keys_in_browser(page, origin, clear_cf_fn=clear_cf_fn, force_refresh=True)
            continue

        if status == 403 and '"captcha_required"' in body_preview and not retried_waf:
            retried_waf = True
            if _solve_waf_captcha_in_browser(page, origin):
                continue
            raise RuntimeError("MangaFire WAF shape-captcha could not be solved")

        raise RuntimeError(f"MangaFire API HTTP {status}: {body_preview[:140]}")

    raise RuntimeError("MangaFire API retries exhausted")


def _format_chapter_num(num):
    try:
        fval = float(num)
        return fval, (str(int(fval)) if fval.is_integer() else f"{fval:g}")
    except (TypeError, ValueError):
        return None, None


def _is_chapter_locked(ch_obj):
    if not isinstance(ch_obj, dict):
        return True
    for k in ("is_locked", "locked", "is_paid", "paid", "is_premium", "premium", "vip_only"):
        if ch_obj.get(k) is True:
            return True
    for k in ("price", "coin_price", "coins", "cost"):
        v = ch_obj.get(k)
        if isinstance(v, (int, float)) and v > 0:
            return True
    return False


def fetch_latest_with_browser(series, page, clear_cf_fn=None):
    """Fetches the latest free chapter for a MangaFire title using Mihon's v2 API inside Camoufox."""
    url = (series or {}).get("url") or ""
    free_only = bool((series or {}).get("free_only", True))
    info = _extract_url_info(url)
    hid = info["hid"]
    origin = info["origin"]
    lang = info["lang"]
    manga_path = info["manga_path"]
    if not hid:
        return None

    # Resolve canonical /title/{hid}-{slug} path if a legacy /manga/... URL was saved
    if not manga_path:
        try:
            details = _api_get_json(page, origin, f"/api/v2/titles/{hid}", clear_cf_fn=clear_cf_fn)
            d_url = ((details or {}).get("data") or {}).get("url") or ""
            if isinstance(d_url, str) and d_url.startswith("/"):
                manga_path = d_url.rstrip("/")
        except Exception:
            pass
    if not manga_path:
        manga_path = f"/title/{hid}"

    resp = _api_get_json(
        page,
        origin,
        f"/api/v2/titles/{hid}/chapters?language={lang}&order=desc&page=1&limit=200&with_total=1",
        clear_cf_fn=clear_cf_fn,
    )
    items = (resp or {}).get("data")
    if not isinstance(items, list) or not items:
        return None

    cands = []
    any_locked = False
    for ch in items:
        if not isinstance(ch, dict):
            continue
        ch_id = str(ch.get("id") or "").strip()
        if not ch_id:
            continue
        if _is_chapter_locked(ch):
            any_locked = True
            if free_only:
                continue
        fval, clean_num = _format_chapter_num(ch.get("number"))
        if fval is None:
            continue
        created_at = ch.get("created_at") or 0
        try:
            created_ts = int(created_at)
        except (TypeError, ValueError):
            created_ts = 0
        cands.append((fval, created_ts, clean_num, ch_id))

    if not cands:
        return {"_all_paid": True} if (free_only and any_locked) else None

    best = max(cands, key=lambda x: (x[0], x[1]))
    ch_url = f"{origin}{manga_path}/chapter/{best[3]}"
    return {
        "chapter": f"Chapter {best[2]}",
        "url": ch_url,
        "_chapter_id": best[3],
        "_api_verified": True,
    }


def fetch_images_with_browser(url, page, clear_cf_fn=None, timeout=30):
    """Fetches exact ordered page URLs for a MangaFire chapter via Mihon's API v2 inside Camoufox."""
    info = _extract_url_info(url)
    origin = info["origin"]
    hid = info["hid"]
    chapter_id = info["chapter_id"]
    is_volume = info["is_volume"]
    lang = info["lang"]
    legacy_ch_num = info["legacy_ch_num"]

    # Support legacy /read/{slug}.{hid}/{lang}/chapter-{num} URLs by looking up chapter ID via API
    if not chapter_id and hid and legacy_ch_num:
        target_f, _ = _format_chapter_num(legacy_ch_num)
        if target_f is not None:
            page_no = 1
            while page_no <= 5:
                resp = _api_get_json(
                    page,
                    origin,
                    f"/api/v2/titles/{hid}/chapters?language={lang}&order=desc&page={page_no}&limit=200&with_total=1",
                    clear_cf_fn=clear_cf_fn,
                )
                items = (resp or {}).get("data") or []
                for ch in items:
                    fval, _ = _format_chapter_num(ch.get("number"))
                    if fval is not None and abs(fval - target_f) < 1e-6:
                        chapter_id = str(ch.get("id") or "").strip()
                        break
                if chapter_id:
                    break
                meta = (resp or {}).get("meta") or {}
                if not meta.get("has_more") or page_no >= int(meta.get("last_page") or 1):
                    break
                page_no += 1

    if not chapter_id:
        return [], {}

    endpoint = f"/api/v2/volumes/{chapter_id}" if is_volume else f"/api/v2/chapters/{chapter_id}"
    resp = _api_get_json(page, origin, endpoint, clear_cf_fn=clear_cf_fn)
    pages_items = ((((resp or {}).get("data") or {}).get("pages") or {}).get("items")) or []
    img_urls = []
    for p_obj in pages_items:
        if isinstance(p_obj, dict):
            u = str(p_obj.get("url") or "").strip()
            if u.startswith("http"):
                img_urls.append(u)

    cookies = {}
    try:
        cookies = {c["name"]: c["value"] for c in page.context.cookies()}
    except Exception:
        pass
    print(f"[mangafire-v2] API returned {len(img_urls)} page URLs for chapter {chapter_id}.")
    return img_urls, cookies


def fetch_latest(series, requests_mod=None, timeout=30):
    """Cheap-phase hook: defers to Camoufox browser API v2 (required for VRF keys & WAF)."""
    return None


def parse_chapters(html, base_url, free_only=True, series_title="", allow_status=False):
    """MangaFire v2 loads chapters exclusively via signed /api/v2/ endpoints."""
    return None


def extract_images(html, base_url):
    return []


def build_chapter_url(base_url, ch_num):
    # MangaFire v2 chapter URLs use opaque chapter IDs (/chapter/{id}), not sequential numbers.
    return None
