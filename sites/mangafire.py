"""Site adapter for MangaFire (mangafire.to) -- Mihon API v2 implementation.

Implements the exact MangaFire v2 protocol with 100% Camoufox/Firefox Xray safety:
  - Runs all JS (`SubtleCrypto.prototype.importKey`, `import(polyfill-*.js)`, `fetch()` +
    `arrayBuffer()` base64 encoding, and OpenCV WAF solver) strictly in the Page Main World
    on clean zero-CSP same-origin routed documents (`/__mf_bridge__` and `/@waf/solver`).
  - Communicates between Playwright's isolated sandbox and Main World ONLY via DOM attributes
    and element `textContent` (`MutationObserver` bridge), completely avoiding Firefox Xray
    TypedArray errors and hidden `window` expandos.
  - Time-synced HMAC-SHA256 `?vrf=` signing + AES-GCM (12-byte IV) + raw deflate decryption.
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
_REQ_SEQ = 0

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


def _bridge_page_html(script_url=""):
    """Zero-CSP same-origin page running 100% in Main World with DOM-only IPC (Xray-safe)."""
    safe_script = json.dumps(str(script_url or ""))
    return (
        '<!DOCTYPE html>\n'
        '<html><head><meta charset="utf-8"><title>MF Bridge</title></head><body>\n'
        '<div id="mf-req"></div>\n'
        '<pre id="mf-keys-out"></pre>\n'
        '<pre id="mf-resp-out"></pre>\n'
        '<script type="module">\n'
        'const reqEl = document.getElementById("mf-req");\n'
        'const keysOut = document.getElementById("mf-keys-out");\n'
        'const respOut = document.getElementById("mf-resp-out");\n'
        '\n'
        '// 1. Main-World fetch bridge driven by DOM attribute mutations (0 Xray crossings)\n'
        'let lastReqId = "";\n'
        'async function handleFetchRequest() {\n'
        '  const reqId = reqEl.getAttribute("data-req-id") || "";\n'
        '  const url = reqEl.getAttribute("data-url") || "";\n'
        '  if (!reqId || reqId === lastReqId || !url) return;\n'
        '  lastReqId = reqId;\n'
        '  let payload;\n'
        '  try {\n'
        '    const r = await fetch(url, {\n'
        '      method: "GET",\n'
        '      credentials: "include",\n'
        '      headers: { "Accept": "application/json" },\n'
        '    });\n'
        '    const xEnc = r.headers.get("x-enc") || "";\n'
        '    const dateHdr = r.headers.get("date") || "";\n'
        '    const buf = await r.arrayBuffer();\n'
        '    const bytes = new Uint8Array(buf);\n'
        '    let bin = "";\n'
        '    const chunk = 0x4000;\n'
        '    for (let i = 0; i < bytes.length; i += chunk) {\n'
        '      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));\n'
        '    }\n'
        '    payload = { ok: true, status: r.status, xEnc, dateHdr, b64: btoa(bin) };\n'
        '  } catch (e) {\n'
        '    payload = { ok: false, status: 0, error: String(e) };\n'
        '  }\n'
        '  respOut.textContent = JSON.stringify(payload);\n'
        '  respOut.setAttribute("data-resp-id", reqId);\n'
        '}\n'
        'new MutationObserver(() => { handleFetchRequest(); }).observe(reqEl, {\n'
        '  attributes: true,\n'
        '  attributeFilter: ["data-req-id"],\n'
        '});\n'
        'document.documentElement.setAttribute("data-mf-bridge-ready", "1");\n'
        '\n'
        '// 2. Extract daily VRF keys if polyfill script URL was provided\n'
        f'const scriptUrl = {safe_script};\n'
        'if (scriptUrl) {\n'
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
        '    const site = await import(scriptUrl);\n'
        '    const sign = Object.values(site).find((v) => typeof v === "function" && v.length === 2);\n'
        '    if (!sign) {\n'
        '      keysOut.textContent = JSON.stringify({ error: "sign_fn_not_found" });\n'
        '    } else {\n'
        '      const res = await sign({ url: location.origin + "/api/v2/me" }, (config) => config.url);\n'
        '      const signedUrl = (typeof res === "string") ? res : (res && res.url);\n'
        '      if (!signedUrl) {\n'
        '        keysOut.textContent = JSON.stringify({ error: "no_signed_url" });\n'
        '      } else {\n'
        '        const vrf = new URL(signedUrl, location.origin).searchParams.get("vrf") || "";\n'
        '        const prefix = vrf.split(".")[0] || "";\n'
        '        keysOut.textContent = JSON.stringify({\n'
        '          prefix,\n'
        '          sign: keys["HMAC"] || "",\n'
        '          data: keys["AES-GCM"] || "",\n'
        '        });\n'
        '      }\n'
        '    }\n'
        '  } catch (e) {\n'
        '    keysOut.textContent = JSON.stringify({ error: String(e) });\n'
        '  } finally {\n'
        '    SubtleCrypto.prototype.importKey = origImportKey;\n'
        '    document.documentElement.setAttribute("data-mf-keys-done", "1");\n'
        '  }\n'
        '} else {\n'
        '  document.documentElement.setAttribute("data-mf-keys-done", "1");\n'
        '}\n'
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


def _unregister_service_workers(page):
    try:
        page.evaluate(
            """async () => {
                if (!navigator.serviceWorker || !navigator.serviceWorker.getRegistrations) return;
                const regs = await navigator.serviceWorker.getRegistrations();
                for (const r of regs) {
                    try { await r.unregister(); } catch (_) {}
                }
            }"""
        )
    except Exception:
        pass


def _open_bridge_page(page, origin, script_url=""):
    """Loads our zero-CSP Main-World bridge page at {origin}/__mf_bridge__."""
    bridge_url = f"{origin}/__mf_bridge__"
    route_pattern = "**/__mf_bridge__*"
    html_body = _bridge_page_html(script_url)

    def _fulfill(route):
        route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html_body)

    page.route(route_pattern, _fulfill)
    try:
        page.goto(bridge_url, wait_until="domcontentloaded", timeout=45000)
        for _ in range(30):
            ready = page.evaluate("() => document.documentElement.getAttribute('data-mf-bridge-ready') === '1'")
            if ready:
                break
            page.wait_for_timeout(150)
    finally:
        try:
            page.unroute(route_pattern)
        except Exception:
            pass


def _fetch_polyfill_via_http(origin):
    """Fast HTTP attempt (matching Mihon VrfSigner.readKeys) before relying solely on browser HTML."""
    try:
        from curl_cffi import requests as creq
    except Exception:
        return "", ""
    headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    for path in ("/", "/home"):
        target = f"{origin}{path}"
        for fp in ("chrome124", "chrome131"):
            try:
                r = creq.get(target, headers=headers, impersonate=fp, timeout=20, allow_redirects=True)
                if r.status_code == 200 and r.text:
                    found = _find_polyfill_url(r.text, origin)
                    if found:
                        date_hdr = r.headers.get("date") or r.headers.get("Date") or ""
                        print(f"[mangafire-v2] found polyfill via HTTP ({fp} {path})")
                        return found, date_hdr
            except Exception:
                continue
    return "", ""


def _extract_vrf_keys_in_browser(page, origin, clear_cf_fn=None, force_refresh=False):
    cached = _VRF_CACHE.get(origin)
    if cached and not force_refresh:
        return cached["keys"], cached["time_offset"]

    script_url, date_hdr = _fetch_polyfill_via_http(origin)
    last_status = 0
    last_title = ""
    last_url = f"{origin}/"
    seen_scripts = []

    if not script_url:
        observed = {"polyfill": ""}

        def _on_request(req):
            try:
                u = getattr(req, "url", "") or ""
                if not observed["polyfill"] and "polyfill-" in u and ".js" in u:
                    observed["polyfill"] = u
            except Exception:
                pass

        page.on("request", _on_request)
        try:
            for path in ("/", "/home"):
                home_url = f"{origin}{path}"
                try:
                    resp = page.goto(home_url, wait_until="domcontentloaded", timeout=60000)
                    if resp is not None:
                        last_status = int(getattr(resp, "status", 0) or 0)
                        hdrs = getattr(resp, "headers", None) or {}
                        if not date_hdr:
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
                _unregister_service_workers(page)

                last_url = str(getattr(page, "url", "") or home_url)
                try:
                    last_title = (page.title() or "").strip()
                except Exception:
                    last_title = ""

                script_url = observed["polyfill"] or _find_polyfill_url(page.content() or "", origin)
                if not script_url:
                    try:
                        dom_info = page.evaluate(
                            """() => {
                                const urls = [];
                                for (const el of document.querySelectorAll('script[src], link[href]')) {
                                    const u = el.src || el.href || '';
                                    if (u.includes('.js')) urls.push(u);
                                }
                                return urls.slice(0, 12);
                            }"""
                        ) or []
                        for u in dom_info:
                            if u not in seen_scripts:
                                seen_scripts.append(u)
                            if "polyfill-" in u and ".js" in u:
                                script_url = u
                                break
                    except Exception:
                        pass

                if script_url:
                    break

                title_low = last_title.lower()
                if last_status in (403, 503) or any(
                    tok in title_low for tok in ("attention required", "just a moment", "cloudflare", "access denied")
                ):
                    break
        finally:
            try:
                page.remove_listener("request", _on_request)
            except Exception:
                pass

    if not script_url:
        print(
            f"[mangafire-v2] polyfill not found: status={last_status} "
            f"title={last_title[:60]!r} url={last_url[:80]} scripts={seen_scripts[:6]}"
        )
        title_low = last_title.lower()
        if last_status in (403, 503) or any(
            tok in title_low for tok in ("attention required", "just a moment", "cloudflare", "access denied")
        ):
            raise RuntimeError(f"blocked HTTP {last_status}, title: {last_title[:40]}")
        raise RuntimeError(
            f"polyfill not found (HTTP {last_status}, title: {last_title[:35]})"
        )

    time_offset = _parse_server_time_offset(date_hdr)
    _open_bridge_page(page, origin, script_url=script_url)

    keys_raw = ""
    for _ in range(60):
        done = page.evaluate("() => document.documentElement.getAttribute('data-mf-keys-done') === '1'")
        if done:
            keys_raw = page.evaluate("() => (document.getElementById('mf-keys-out') || {}).textContent || ''")
            break
        page.wait_for_timeout(300)

    keys_data = None
    if keys_raw:
        try:
            keys_data = json.loads(keys_raw)
        except Exception as je:
            raise RuntimeError(f"MangaFire VRF keys JSON error: {je}")

    if not isinstance(keys_data, dict) or not keys_data.get("prefix") or not keys_data.get("sign") or not keys_data.get("data"):
        err = keys_data.get("error") if isinstance(keys_data, dict) else "timeout"
        print(f"[mangafire-v2] VRF key extraction failed: {err} (script={script_url})")
        raise RuntimeError(f"MangaFire VRF key extraction failed: {err}")

    _VRF_CACHE[origin] = {"keys": keys_data, "time_offset": time_offset}
    print(f"[mangafire-v2] extracted VRF keys (prefix={keys_data['prefix']}).")
    return keys_data, time_offset


def _solve_waf_captcha_in_browser(page, origin):
    """Runs Mihon's OpenCV shape-selecting solver on https://mangafire.to/@waf/solver to obtain waf_pass."""
    _unregister_service_workers(page)
    solver_url = f"{origin}/@waf/solver"
    solver_html = _get_solver_html()
    print("[mangafire-v2] 403 captcha_required detected; running OpenCV WAF solver...")

    def _fulfill_solver(route):
        route.fulfill(status=200, content_type="text/html; charset=utf-8", body=solver_html)

    route_pattern = "**/@waf/solver*"
    page.route(route_pattern, _fulfill_solver)
    solved = False
    try:
        page.goto(solver_url, wait_until="domcontentloaded", timeout=60000)
        for _ in range(120):
            try:
                done = page.evaluate("() => document.documentElement.getAttribute('data-mf-solver-done') === '1'")
            except Exception:
                done = False
            if done:
                try:
                    solved = bool(page.evaluate("() => document.documentElement.getAttribute('data-mf-solver-result') === '1'"))
                except Exception:
                    solved = False
                break
            page.wait_for_timeout(500)
    finally:
        try:
            page.unroute(route_pattern)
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
    """Fetches a signed /api/v2/ endpoint via our Main-World DOM bridge (Xray-safe) with context fallback."""
    global _REQ_SEQ

    try:
        has_bridge = bool(page.evaluate("() => document.documentElement.getAttribute('data-mf-bridge-ready') === '1'"))
    except Exception:
        has_bridge = False

    if not has_bridge:
        _open_bridge_page(page, origin, script_url="")
        try:
            has_bridge = bool(page.evaluate("() => document.documentElement.getAttribute('data-mf-bridge-ready') === '1'"))
        except Exception:
            has_bridge = False

    if has_bridge:
        _REQ_SEQ += 1
        req_id = f"r{_REQ_SEQ}_{int(time.time() * 1000)}"
        page.evaluate(
            """([rid, u]) => {
                const el = document.getElementById('mf-req');
                if (!el) return;
                el.setAttribute('data-url', u);
                el.setAttribute('data-req-id', rid);
            }""",
            [req_id, signed_url],
        )
        raw_json = ""
        for _ in range(120):
            got_id = page.evaluate("() => (document.getElementById('mf-resp-out') || {}).getAttribute ? document.getElementById('mf-resp-out').getAttribute('data-resp-id') : ''")
            if got_id == req_id:
                raw_json = page.evaluate("() => (document.getElementById('mf-resp-out') || {}).textContent || ''")
                break
            page.wait_for_timeout(250)

        if raw_json:
            try:
                res = json.loads(raw_json)
                if isinstance(res, dict) and res.get("ok"):
                    raw_bytes = base64.b64decode(res.get("b64") or "")
                    return int(res.get("status") or 0), raw_bytes, res.get("xEnc") or "", res.get("dateHdr") or ""
            except Exception:
                pass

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

        print(f"[mangafire-v2] API HTTP {status}: {body_preview[:180]}")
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
