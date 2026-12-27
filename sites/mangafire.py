"""Site adapter for MangaFire (mangafire.to) — Mihon API v2 implementation.

Implements the exact MangaFire v2 protocol:
  - Daily VRF key extraction (`prefix`, `HMAC`, `AES-GCM`) via `SubtleCrypto.prototype.importKey`
    init-script hook + direct in-page `import(polyfill-*.js)` inside Camoufox (no fragile fake routes).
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

# Init script injected BEFORE page navigation so MangaFire's own JS populates VRF keys automatically
_INIT_HOOK_JS = r"""
(() => {
  if (window.__mfHookInstalled) return;
  window.__mfHookInstalled = true;
  window.__mfKeys = { prefix: "", sign: "", data: "" };

  function recordKey(key, algorithm) {
    try {
      const algName = (typeof algorithm === "string") ? algorithm : (algorithm && algorithm.name);
      if (!key || !algName) return;
      let bytes = null;
      if (key instanceof ArrayBuffer) bytes = new Uint8Array(key);
      else if (ArrayBuffer.isView(key)) bytes = new Uint8Array(key.buffer, key.byteOffset, key.byteLength);
      if (!bytes || bytes.length < 8) return;
      const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
      const up = String(algName).toUpperCase();
      if (up === "HMAC") window.__mfKeys.sign = hex;
      else if (up === "AES-GCM") window.__mfKeys.data = hex;
    } catch (_) {}
  }

  function recordVrf(rawUrl) {
    try {
      if (!rawUrl || String(rawUrl).indexOf("vrf=") === -1) return;
      const u = new URL(String(rawUrl), location.origin);
      const vrf = u.searchParams.get("vrf") || "";
      const pfx = vrf.split(".")[0] || "";
      if (pfx) window.__mfKeys.prefix = pfx;
    } catch (_) {}
  }

  try {
    if (typeof SubtleCrypto !== "undefined" && SubtleCrypto.prototype && SubtleCrypto.prototype.importKey) {
      const origImportKey = SubtleCrypto.prototype.importKey;
      const wrapped = function (format, key, algorithm) {
        recordKey(key, algorithm);
        return origImportKey.apply(this, arguments);
      };
      try {
        SubtleCrypto.prototype.importKey = wrapped;
      } catch (_) {
        Object.defineProperty(SubtleCrypto.prototype, "importKey", {
          value: wrapped,
          configurable: true,
          writable: true,
        });
      }
    }
  } catch (_) {}

  try {
    if (typeof window.fetch === "function") {
      const origFetch = window.fetch;
      window.fetch = function (input, init) {
        recordVrf((typeof input === "string") ? input : (input && input.url));
        return origFetch.apply(this, arguments);
      };
    }
  } catch (_) {}

  try {
    if (typeof XMLHttpRequest !== "undefined" && XMLHttpRequest.prototype && XMLHttpRequest.prototype.open) {
      const origOpen = XMLHttpRequest.prototype.open;
      XMLHttpRequest.prototype.open = function (method, url) {
        recordVrf(url);
        return origOpen.apply(this, arguments);
      };
    }
  } catch (_) {}
})();
"""

# Mihon OpenCV shape-captcha solver HTML (zlib + base64)
_SOLVER_HTML_ZLIB_B64 = (
    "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"
    "e65R"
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


def _ensure_init_hook(page):
    if getattr(page, "_mf_init_hooked", False):
        return
    try:
        page.add_init_script(_INIT_HOOK_JS)
        setattr(page, "_mf_init_hooked", True)
    except Exception:
        pass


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


def _read_page_keys(page, captured_prefix=""):
    data = {"prefix": captured_prefix or "", "sign": "", "data": ""}
    try:
        win_keys = page.evaluate("() => window.__mfKeys || null")
        if isinstance(win_keys, dict):
            if win_keys.get("prefix"):
                data["prefix"] = str(win_keys["prefix"]).strip()
            if win_keys.get("sign"):
                data["sign"] = str(win_keys["sign"]).strip()
            if win_keys.get("data"):
                data["data"] = str(win_keys["data"]).strip()
    except Exception:
        pass
    return data


def _keys_complete(k):
    return isinstance(k, dict) and bool(k.get("prefix")) and bool(k.get("sign")) and bool(k.get("data"))


def _import_keys_in_live_page(page, script_url):
    """Runs Mihon's polyfill dynamic import directly on the live mangafire.to page (no fake route)."""
    try:
        res = page.evaluate(
            """async (scriptUrl) => {
                const out = {
                    prefix: (window.__mfKeys && window.__mfKeys.prefix) || "",
                    sign: (window.__mfKeys && window.__mfKeys.sign) || "",
                    data: (window.__mfKeys && window.__mfKeys.data) || "",
                    error: "",
                };

                function installFallbackHook() {
                    if (window.__mfHookInstalled) return;
                    window.__mfHookInstalled = true;
                    window.__mfKeys = window.__mfKeys || { prefix: "", sign: "", data: "" };
                    if (typeof SubtleCrypto !== "undefined" && SubtleCrypto.prototype && SubtleCrypto.prototype.importKey) {
                        const orig = SubtleCrypto.prototype.importKey;
                        SubtleCrypto.prototype.importKey = function (format, key, algorithm) {
                            try {
                                const algName = (typeof algorithm === "string") ? algorithm : (algorithm && algorithm.name);
                                let bytes = null;
                                if (key instanceof ArrayBuffer) bytes = new Uint8Array(key);
                                else if (ArrayBuffer.isView(key)) bytes = new Uint8Array(key.buffer, key.byteOffset, key.byteLength);
                                if (bytes && algName) {
                                    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
                                    const up = String(algName).toUpperCase();
                                    if (up === "HMAC") window.__mfKeys.sign = hex;
                                    else if (up === "AES-GCM") window.__mfKeys.data = hex;
                                }
                            } catch (_) {}
                            return orig.apply(this, arguments);
                        };
                    }
                }

                async function runImport(u) {
                    const site = await import(u);
                    const vals = Object.values(site || {});
                    const sign = vals.find((v) => typeof v === "function" && v.length === 2);
                    if (!sign) {
                        out.error = "sign_fn_not_found(keys=" + Object.keys(site || {}).slice(0, 8).join(",") + ")";
                        return;
                    }
                    const r = await sign({ url: location.origin + "/api/v2/me" }, (cfg) => cfg.url);
                    const signedUrl = (typeof r === "string") ? r : (r && r.url);
                    if (signedUrl) {
                        const vrf = new URL(signedUrl, location.origin).searchParams.get("vrf") || "";
                        const pfx = vrf.split(".")[0] || "";
                        if (pfx) out.prefix = pfx;
                    }
                    if (window.__mfKeys) {
                        if (window.__mfKeys.prefix && !out.prefix) out.prefix = window.__mfKeys.prefix;
                        if (window.__mfKeys.sign) out.sign = window.__mfKeys.sign;
                        if (window.__mfKeys.data) out.data = window.__mfKeys.data;
                    }
                }

                installFallbackHook();
                try {
                    const task = (async () => {
                        await runImport(scriptUrl);
                        if (!out.sign || !out.data || !out.prefix) {
                            const sep = scriptUrl.includes("?") ? "&" : "?";
                            await runImport(scriptUrl + sep + "_mfk=" + Date.now());
                        }
                        return out;
                    })();
                    const timeoutP = new Promise((resolve) => setTimeout(() => {
                        out.error = out.error || "import_timeout_15s";
                        resolve(out);
                    }, 15000));
                    return await Promise.race([task, timeoutP]);
                } catch (e) {
                    out.error = String(e);
                    return out;
                }
            }""",
            script_url,
        )
        return res if isinstance(res, dict) else {"error": "eval_none"}
    except Exception as e:
        return {"error": str(e)[:120]}


def _extract_vrf_keys_in_browser(page, origin, target_url=None, clear_cf_fn=None, force_refresh=False):
    cached = _VRF_CACHE.get(origin)
    if cached and not force_refresh:
        return cached["keys"], cached["time_offset"]

    _ensure_init_hook(page)

    observed = {"polyfill": "", "prefix": ""}

    def _on_request(req):
        try:
            u = getattr(req, "url", "") or ""
            if not observed["polyfill"] and "polyfill-" in u and ".js" in u:
                observed["polyfill"] = u
            if not observed["prefix"] and "vrf=" in u:
                vrf = (parse_qs(urlparse(u).query or "").get("vrf") or [""])[0]
                if "." in vrf:
                    observed["prefix"] = vrf.split(".", 1)[0]
        except Exception:
            pass

    page.on("request", _on_request)
    date_hdr = ""
    nav_url = _normalize_url(target_url) if target_url else f"{origin}/"
    if not nav_url.startswith(origin):
        nav_url = f"{origin}/"

    try:
        try:
            resp = page.goto(nav_url, wait_until="domcontentloaded", timeout=60000)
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

        time_offset = _parse_server_time_offset(date_hdr)

        # Layer 1: Check if MangaFire's own page load already triggered SubtleCrypto + vrf
        keys_data = {"prefix": "", "sign": "", "data": ""}
        for _ in range(10):
            keys_data = _read_page_keys(page, observed["prefix"])
            if _keys_complete(keys_data):
                _VRF_CACHE[origin] = {"keys": keys_data, "time_offset": time_offset}
                print(f"[mangafire-v2] captured VRF keys passively (prefix={keys_data['prefix']}).")
                return keys_data, time_offset
            page.wait_for_timeout(400)

        # Layer 2: Locate polyfill-*.js and invoke Mihon's sign() directly on the live page
        script_url = observed["polyfill"]
        if not script_url:
            script_url = _find_polyfill_url(page.content() or "", origin)
        if not script_url:
            try:
                script_url = page.evaluate(
                    """() => {
                        for (const el of document.querySelectorAll('script[src], link[href]')) {
                            const u = el.src || el.href || '';
                            if (u.includes('polyfill-') && u.includes('.js')) return u;
                        }
                        try {
                            for (const ent of performance.getEntriesByType('resource')) {
                                const u = ent.name || '';
                                if (u.includes('polyfill-') && u.includes('.js')) return u;
                            }
                        } catch (_) {}
                        return '';
                    }"""
                ) or ""
            except Exception:
                script_url = ""

        if not script_url:
            # Retry once on origin homepage if target_url was a subpage without the tag
            if nav_url != f"{origin}/":
                try:
                    page.goto(f"{origin}/", wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_timeout(1500)
                    script_url = observed["polyfill"] or _find_polyfill_url(page.content() or "", origin)
                except Exception:
                    pass

        if not script_url:
            raise RuntimeError("MangaFire polyfill script URL not found")

        eval_res = _import_keys_in_live_page(page, script_url)
        for k in ("prefix", "sign", "data"):
            if eval_res.get(k):
                keys_data[k] = str(eval_res[k]).strip()
        if observed["prefix"] and not keys_data.get("prefix"):
            keys_data["prefix"] = observed["prefix"]

        if _keys_complete(keys_data):
            _VRF_CACHE[origin] = {"keys": keys_data, "time_offset": time_offset}
            print(f"[mangafire-v2] extracted VRF keys in-page (prefix={keys_data['prefix']}).")
            return keys_data, time_offset

        have_parts = [k for k in ("prefix", "sign", "data") if keys_data.get(k)]
        err_msg = eval_res.get("error") or f"missing_keys(have={','.join(have_parts) or 'none'})"
        raise RuntimeError(f"MangaFire VRF key extraction failed: {err_msg}")
    finally:
        try:
            page.remove_listener("request", _on_request)
        except Exception:
            pass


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


def _api_get_json(page, origin, api_path_with_query, target_url=None, clear_cf_fn=None):
    """Performs a signed MangaFire API v2 GET with auto key-refresh, WAF solving, and AES-GCM decryption."""
    keys, time_offset = _extract_vrf_keys_in_browser(
        page, origin, target_url=target_url, clear_cf_fn=clear_cf_fn, force_refresh=False
    )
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
            keys, time_offset = _extract_vrf_keys_in_browser(
                page, origin, target_url=target_url, clear_cf_fn=clear_cf_fn, force_refresh=True
            )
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
            details = _api_get_json(
                page, origin, f"/api/v2/titles/{hid}", target_url=url, clear_cf_fn=clear_cf_fn
            )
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
        target_url=url,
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
                    target_url=url,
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
    resp = _api_get_json(page, origin, endpoint, target_url=url, clear_cf_fn=clear_cf_fn)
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
