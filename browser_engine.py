"""Thread-safe Playwright Chromium Automation Engine v3 with SoM, multi-tab & strict SSRF guard."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import queue
import re
import socket
import struct
import threading
import time
import urllib.parse

import ide_engine

VIEWPORT = {"width": 1280, "height": 720}
IDLE_CLOSE_SEC = 20 * 60
DNS_CACHE_TTL_SEC = 30.0
MAX_LOG_ITEMS = 30
MAX_TELEMETRY_LOGS = 25
MAX_ELEMENTS = 80
MAX_WAIT_MS = 10_000
MAX_EVAL_JSON_CHARS = 8_000
MAX_EXTRACT_CHARS = 16_000
MAX_HTML_CHARS = 24_000
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
)
_PRIVATE_HOSTS = ("localhost", ".localhost", ".local", ".internal", ".arpa")
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")
_BENCH_NET = ipaddress.ip_network("198.18.0.0/15")
_BENCH6_NET = ipaddress.ip_network("2001:2::/48")

_STEALTH_INIT_JS = """
(() => {
  try {
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined, configurable: true });
  } catch (_) {}
  try {
    if (!window.chrome) {
      Object.defineProperty(window, 'chrome', { value: { runtime: {} }, configurable: true });
    }
  } catch (_) {}
  try {
    if (!navigator.languages || navigator.languages.length === 0) {
      Object.defineProperty(navigator, 'languages', { get: () => ['vi-VN', 'vi', 'en-US', 'en'], configurable: true });
    }
  } catch (_) {}
})();
"""

_JS_REMOVE_SOM = """() => {
  const ov = document.getElementById('__luuvan_som_overlay__');
  if (ov) ov.remove();
}"""

_JS_SCAN_AND_OVERLAY = """(opts) => {
  const maxEl = (opts && opts.maxElements) || 80;
  const drawOverlay = Boolean(opts && opts.drawOverlay);
  const oldOv = document.getElementById('__luuvan_som_overlay__');
  if (oldOv) oldOv.remove();
  document.querySelectorAll('[data-luuvan-idx]').forEach((el) => el.removeAttribute('data-luuvan-idx'));

  const selector = 'a,button,input,textarea,select,[role="button"],[role="link"],[contenteditable="true"],[tabindex]';
  const nodes = Array.from(document.querySelectorAll(selector));
  const out = [];
  const rects = [];
  const vw = window.innerWidth || 1280;
  const vh = window.innerHeight || 720;

  for (let i = 0; i < nodes.length && out.length < maxEl; i++) {
    const el = nodes[i];
    if (el.closest('#__luuvan_som_overlay__,[data-luuvan-som-ui]')) continue;
    const tag = (el.tagName || '').toLowerCase();
    const role = (el.getAttribute('role') || '').trim().toLowerCase();
    if (el.getAttribute('tabindex') === '-1' && !['a', 'button', 'input', 'textarea', 'select'].includes(tag) && role !== 'button' && role !== 'link') {
      continue;
    }
    const cs = window.getComputedStyle(el);
    if (!cs || cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity || '1') === 0) continue;
    if (el.getAttribute('aria-hidden') === 'true' && !(el.innerText || '').trim()) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) continue;
    if (r.bottom <= 0 || r.top >= vh * 2 || r.right <= 0 || r.left >= vw) continue;

    const rawTxt = (
      el.innerText ||
      el.value ||
      el.getAttribute('aria-label') ||
      el.getAttribute('title') ||
      el.getAttribute('alt') ||
      el.getAttribute('placeholder') ||
      ''
    ).replace(/\\s+/g, ' ').trim();
    const isEditable = tag === 'input' || tag === 'textarea' || tag === 'select' || el.getAttribute('contenteditable') === 'true';
    const hasIcon = (tag === 'button' || tag === 'a' || role === 'button' || role === 'link') && (r.width >= 10 && r.height >= 10);
    if (!rawTxt && !isEditable && !hasIcon) continue;

    const idx = out.length + 1;
    el.setAttribute('data-luuvan-idx', String(idx));
    out.push({
      index: idx,
      tag,
      role: el.getAttribute('role') || '',
      text: rawTxt.slice(0, 100),
      placeholder: el.getAttribute('placeholder') || '',
      type: el.getAttribute('type') || '',
      href: el.getAttribute('href') || '',
      x: Math.round(r.left + r.width / 2),
      y: Math.round(r.top + r.height / 2),
      w: Math.round(r.width),
      h: Math.round(r.height),
    });
    rects.push({ idx, r });
  }

  if (drawOverlay && rects.length > 0) {
    const root = document.createElement('div');
    root.id = '__luuvan_som_overlay__';
    root.setAttribute('data-luuvan-som-ui', '1');
    root.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647;overflow:hidden;';
    for (const item of rects) {
      const r = item.r;
      if (r.bottom <= 0 || r.top >= vh || r.right <= 0 || r.left >= vw) continue;
      const box = document.createElement('div');
      box.style.cssText = [
        'position:fixed',
        `left:${Math.max(0, Math.round(r.left))}px`,
        `top:${Math.max(0, Math.round(r.top))}px`,
        `width:${Math.max(4, Math.round(r.width))}px`,
        `height:${Math.max(4, Math.round(r.height))}px`,
        'border:1.5px solid rgba(234,88,12,0.85)',
        'border-radius:3px',
        'box-sizing:border-box',
        'pointer-events:none',
      ].join(';');
      const badge = document.createElement('span');
      badge.textContent = `[${item.idx}]`;
      const bx = Math.max(2, Math.min(Math.round(r.left), vw - 36));
      const by = Math.max(2, Math.min(Math.round(r.top) - 10, vh - 18));
      badge.style.cssText = [
        'position:fixed',
        `left:${bx}px`,
        `top:${by}px`,
        'background:#11131a',
        'color:#ffffff',
        'border:1.5px solid #f59e0b',
        'font:700 11px/1.15 ui-monospace,SFMono-Regular,Consolas,monospace',
        'padding:1px 4px',
        'border-radius:4px',
        'box-shadow:0 1px 4px rgba(0,0,0,0.55)',
        'pointer-events:none',
        'white-space:nowrap',
      ].join(';');
      root.appendChild(box);
      root.appendChild(badge);
    }
    (document.documentElement || document.body).appendChild(root);
  }

  return {
    url: location.href,
    title: document.title || '',
    text: document.body ? document.body.innerText.replace(/\\n{3,}/g, '\\n\\n').slice(0, 6000) : '',
    elements: out,
  };
}"""

_JS_EXTRACT = """(opts) => {
  const ov = document.getElementById('__luuvan_som_overlay__');
  if (ov) ov.remove();
  const mode = (opts && opts.mode) || 'markdown';
  const maxChars = (opts && opts.maxChars) || 16000;
  const maxHtml = (opts && opts.maxHtml) || 24000;

  if (mode === 'links') {
    const seen = new Set();
    const links = [];
    for (const a of document.querySelectorAll('a[href]')) {
      const href = a.href || '';
      if (!/^https?:/i.test(href) || seen.has(href)) continue;
      const cs = window.getComputedStyle(a);
      if (cs && (cs.display === 'none' || cs.visibility === 'hidden')) continue;
      seen.add(href);
      const text = (a.innerText || a.getAttribute('aria-label') || a.getAttribute('title') || '').replace(/\\s+/g, ' ').trim().slice(0, 140);
      links.push({ text, href: href.slice(0, 500) });
      if (links.length >= 150) break;
    }
    return links;
  }

  if (mode === 'tables') {
    const tables = [];
    for (const tbl of document.querySelectorAll('table')) {
      const cs = window.getComputedStyle(tbl);
      if (cs && (cs.display === 'none' || cs.visibility === 'hidden')) continue;
      const rows = [];
      for (const tr of tbl.querySelectorAll('tr')) {
        const cells = Array.from(tr.querySelectorAll('th,td')).map((c) =>
          (c.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 200)
        );
        if (cells.some(Boolean)) rows.push(cells);
        if (rows.length >= 100) break;
      }
      if (rows.length > 0) {
        const cap = tbl.querySelector('caption');
        tables.push({
          caption: cap ? (cap.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 120) : '',
          rows,
        });
      }
      if (tables.length >= 20) break;
    }
    return tables;
  }

  if (mode === 'html') {
    const src = (document.body || document.documentElement);
    if (!src) return '';
    const clone = src.cloneNode(true);
    clone.querySelectorAll('script,style,noscript,#__luuvan_som_overlay__,[data-luuvan-som-ui]').forEach((n) => n.remove());
    return (clone.outerHTML || '').slice(0, maxHtml);
  }

  // Default: markdown
  const skipTags = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'SVG']);
  const lines = [];
  function inlineText(el) {
    let out = '';
    for (const ch of el.childNodes) {
      if (ch.nodeType === 3) {
        out += ch.nodeValue || '';
      } else if (ch.nodeType === 1) {
        if (skipTags.has(ch.tagName) || ch.id === '__luuvan_som_overlay__') continue;
        const cs = window.getComputedStyle(ch);
        if (cs && (cs.display === 'none' || cs.visibility === 'hidden')) continue;
        if (ch.tagName === 'A' && ch.href && /^https?:/i.test(ch.href)) {
          const t = (ch.innerText || '').replace(/\\s+/g, ' ').trim();
          out += t ? `[${t}](${ch.href})` : ch.href;
        } else if (ch.tagName === 'CODE' && ch.parentElement && ch.parentElement.tagName !== 'PRE') {
          out += '`' + (ch.innerText || '').trim() + '`';
        } else if (ch.tagName === 'BR') {
          out += ' ';
        } else {
          out += inlineText(ch);
        }
      }
    }
    return out.replace(/\\s+/g, ' ').trim();
  }
  function walk(node) {
    if (!node || node.nodeType !== 1) return;
    if (skipTags.has(node.tagName) || node.id === '__luuvan_som_overlay__') return;
    const cs = window.getComputedStyle(node);
    if (cs && (cs.display === 'none' || cs.visibility === 'hidden')) return;
    const tag = node.tagName;
    if (/^H[1-6]$/.test(tag)) {
      const t = inlineText(node);
      if (t) lines.push('#'.repeat(Number(tag[1])) + ' ' + t);
      return;
    }
    if (tag === 'PRE') {
      const t = (node.innerText || '').trim();
      if (t) lines.push('```\\n' + t.slice(0, 4000) + '\\n```');
      return;
    }
    if (tag === 'BLOCKQUOTE') {
      const t = inlineText(node);
      if (t) lines.push('> ' + t);
      return;
    }
    if (tag === 'LI') {
      const t = inlineText(node);
      if (t) lines.push('- ' + t);
      return;
    }
    if (tag === 'HR') {
      lines.push('---');
      return;
    }
    if (tag === 'TR') {
      const cells = Array.from(node.querySelectorAll('th,td')).map((c) => (c.innerText || '').replace(/\\s+/g, ' ').trim().replace(/\\|/g, '\\\\|'));
      if (cells.some(Boolean)) lines.push('| ' + cells.join(' | ') + ' |');
      return;
    }
    if (tag === 'P') {
      const t = inlineText(node);
      if (t) lines.push(t);
      return;
    }
    const hasBlockChild = Array.from(node.children).some((c) =>
      ['H1','H2','H3','H4','H5','H6','P','DIV','SECTION','ARTICLE','MAIN','UL','OL','LI','TABLE','PRE','BLOCKQUOTE','HEADER','FOOTER','NAV','FORM'].includes(c.tagName)
    );
    if (!hasBlockChild) {
      const t = inlineText(node);
      if (t) lines.push(t);
      return;
    }
    for (const child of node.children) walk(child);
  }
  walk(document.body);
  return lines.join('\\n\\n').replace(/\\n{3,}/g, '\\n\\n').trim().slice(0, maxChars);
}"""


def _utc_hms() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S")


def _try_parse_ip(host: str):
    clean = host.strip("[]")
    try:
        return ipaddress.ip_address(clean)
    except ValueError:
        return None


def _is_public_ip(ip_str: str) -> bool:
    if "%" in ip_str:
        return False
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None and not _is_public_ip(str(mapped)):
        return False
    sixtofour = getattr(ip, "sixtofour", None)
    if sixtofour is not None and not _is_public_ip(str(sixtofour)):
        return False
    teredo = getattr(ip, "teredo", None)
    if teredo is not None and not (_is_public_ip(str(teredo[0])) and _is_public_ip(str(teredo[1]))):
        return False
    if ip.version == 4 and (ip in _CGNAT_NET or ip in _BENCH_NET):
        return False
    if ip.version == 6 and ip in _BENCH6_NET:
        return False
    return ip.is_global and not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _get_profiles_dir() -> Path:
    custom = (os.environ.get("LUUVAN_DATA_DIR") or "").strip()
    if custom:
        base = Path(custom)
    elif Path("/content").is_dir():
        base = Path("/content/luuvan_data")
    else:
        base = Path(__file__).resolve().parent / "_local_data"
    pdir = base / "browser_profiles"
    pdir.mkdir(parents=True, exist_ok=True)
    return pdir


def _sanitize_profile(name: str | None) -> str:
    clean = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(name or "default")).strip("_")[:48]
    return clean or "default"


def _sanitize_filename(name: str | None) -> str:
    base = Path(str(name or "download.bin").replace("\\", "/")).name
    clean = re.sub(r"[^a-zA-Z0-9._-]+", "_", base).lstrip("._")[:120]
    return clean or "download.bin"


def _json_safe(val: object, depth: int = 0):
    if depth > 6:
        return str(val)[:300]
    if val is None or isinstance(val, (bool, int, float)):
        return val
    if isinstance(val, str):
        return val if len(val) <= 4000 else val[:4000] + "...[truncated]"
    if isinstance(val, (list, tuple)):
        return [_json_safe(item, depth + 1) for item in list(val)[:100]]
    if isinstance(val, dict):
        out: dict = {}
        for k, v in list(val.items())[:100]:
            out[str(k)[:120]] = _json_safe(v, depth + 1)
        return out
    return str(val)[:500]


def _find_chromium_fallback() -> str | None:
    env_bin = (os.environ.get("LUUVAN_BROWSER_EXECUTABLE") or "").strip()
    if env_bin and Path(env_bin).is_file():
        return env_bin
    candidates: list[Path] = []
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA") or "")
        ms_pw = local_app / "ms-playwright"
        if ms_pw.is_dir():
            for d in sorted(ms_pw.glob("chromium-*"), reverse=True):
                candidates.extend([d / "chrome-win64" / "chrome.exe", d / "chrome-win" / "chrome.exe"])
        candidates.extend([
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
        ])
    else:
        for base in (Path("/root/.cache/ms-playwright"), Path.home() / ".cache" / "ms-playwright"):
            if base.is_dir():
                for d in sorted(base.glob("chromium-*"), reverse=True):
                    candidates.append(d / "chrome-linux" / "chrome")
        candidates.extend([
            Path("/usr/bin/google-chrome"),
            Path("/usr/bin/chromium"),
            Path("/usr/bin/chromium-browser"),
        ])
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def _jpeg_dimensions(jpeg_bytes: bytes) -> tuple[int, int]:
    idx = 2
    n = len(jpeg_bytes)
    while idx + 4 < n:
        if jpeg_bytes[idx] != 0xFF:
            idx += 1
            continue
        marker = jpeg_bytes[idx + 1]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if idx + 9 <= n:
                h, w = struct.unpack(">HH", jpeg_bytes[idx + 5:idx + 9])
                return max(1, w), max(1, h)
            break
        if marker in (0xD8, 0xD9, 0x00, 0x01) or (0xD0 <= marker <= 0xD7):
            idx += 2
            continue
        seg_len = struct.unpack(">H", jpeg_bytes[idx + 2:idx + 4])[0]
        if seg_len < 2:
            break
        idx += 2 + seg_len
    return VIEWPORT["width"], VIEWPORT["height"]


def _jpeg_to_pdf_bytes(jpeg_bytes: bytes) -> bytes:
    """Wrap a JPEG screenshot in a minimal valid PDF 1.4 page when page.pdf() is unavailable."""
    w, h = _jpeg_dimensions(jpeg_bytes)
    pt_w = 595.0
    pt_h = round(pt_w * (h / float(w)), 2)
    stream_cmd = f"q {pt_w:.2f} 0 0 {pt_h:.2f} 0 0 cm /Im0 Do Q".encode("ascii")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        f"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {pt_w:.2f} {pt_h:.2f}] /Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>\nendobj\n".encode("ascii"),
        f"4 0 obj\n<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpeg_bytes)} >>\nstream\n".encode("ascii") + jpeg_bytes + b"\nendstream\nendobj\n",
        f"5 0 obj\n<< /Length {len(stream_cmd)} >>\nstream\n".encode("ascii") + stream_cmd + b"\nendstream\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(out)


class BrowserController:
    """Dedicated single-thread Playwright sync runner safe for ThreadingHTTPServer."""

    def __init__(self) -> None:
        self._q: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._pw = None
        self._browser = None
        self._context = None
        self._page = None
        self._last_used = 0.0
        self._workspace_id = "default"
        self._show_som = True
        self._last_ssrf_error: str | None = None
        self._dns_cache: dict[str, tuple[float, bool]] = {}
        self._action_log: list[dict] = []
        self._console_logs: list[dict] = []
        self._network_logs: list[dict] = []
        self._downloads: list[dict] = []
        self._last_elements: list[dict] = []
        self._last_cursor: dict | None = None
        self._attached_pages: set[int] = set()
        self._cdp_sessions: dict[int, object] = {}

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._worker_loop, name="luuvan-browser", daemon=True)
            self._thread.start()

    def _validate_public_url(self, raw_url: str, allow_data: bool = False) -> str:
        url = str(raw_url or "").strip()
        if not url or any(ord(c) < 32 or ord(c) == 127 for c in url):
            raise ValueError("URL không hợp lệ.")
        parsed = urllib.parse.urlparse(url)
        if allow_data and parsed.scheme in ("data", "blob", "about"):
            return url
        if parsed.scheme not in ("http", "https") or parsed.username or parsed.password:
            raise ValueError("Chỉ cho phép truy cập địa chỉ http:// hoặc https:// công khai (SSRF guard).")
        host = (parsed.hostname or "").strip().lower().rstrip(".")
        if not host or host in ("localhost", "0.0.0.0", "ip6-localhost", "ip6-loopback") or host.endswith(_PRIVATE_HOSTS):
            raise ValueError("Từ chối địa chỉ nội bộ theo quy tắc bảo vệ SSRF.")
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if not (1 <= port <= 65535):
            raise ValueError("Cổng URL không hợp lệ.")

        ip_lit = _try_parse_ip(host)
        if ip_lit is not None:
            if not _is_public_ip(str(ip_lit)):
                raise ValueError(f"Chặn địa chỉ IP không công khai ({ip_lit}) theo SSRF guard.")
            return url

        now = time.monotonic()
        cached = self._dns_cache.get(host)
        if cached and (now - cached[0]) < DNS_CACHE_TTL_SEC:
            if not cached[1]:
                raise ValueError(f"Chặn địa chỉ IP nội bộ ({host}) theo SSRF guard.")
            return url
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        if not infos:
            raise ValueError(f"Không phân giải được tên miền {host}.")
        for _, _, _, _, sockaddr in infos:
            ip_str = str(sockaddr[0])
            if not _is_public_ip(ip_str):
                self._dns_cache[host] = (now, False)
                raise ValueError(f"Chặn địa chỉ IP không công khai ({ip_str}) theo SSRF guard.")
        self._dns_cache[host] = (now, True)
        return url

    def _route_guard(self, route) -> None:
        req = route.request
        try:
            self._validate_public_url(req.url, allow_data=True)
            route.continue_()
        except Exception as exc:
            if req.is_navigation_request() or not self._last_ssrf_error:
                self._last_ssrf_error = str(exc)
            try:
                route.abort("blockedbyclient")
            except Exception:
                pass

    def _attach_redirect_guard(self, page) -> None:
        pid = id(page)
        if pid in self._cdp_sessions or self._context is None:
            return
        try:
            cdp = self._context.new_cdp_session(page)
            cdp.send("Fetch.enable", {"patterns": [{"urlPattern": "http*", "requestStage": "Response"}]})

            def _on_paused(ev: dict) -> None:
                req_id = ev.get("requestId")
                status = ev.get("responseStatusCode")
                try:
                    if status in (301, 302, 303, 307, 308):
                        hdrs = {
                            str(h.get("name") or "").lower(): str(h.get("value") or "")
                            for h in (ev.get("responseHeaders") or [])
                            if isinstance(h, dict)
                        }
                        loc = hdrs.get("location", "").strip()
                        if loc:
                            base_url = str((ev.get("request") or {}).get("url") or "")
                            target_url = urllib.parse.urljoin(base_url, loc)
                            try:
                                self._validate_public_url(target_url, allow_data=False)
                            except Exception as exc:
                                self._last_ssrf_error = str(exc)
                                cdp.send("Fetch.failRequest", {"requestId": req_id, "errorReason": "BlockedByClient"})
                                return
                    if status is None:
                        cdp.send("Fetch.continueRequest", {"requestId": req_id})
                    else:
                        cdp.send("Fetch.continueResponse", {"requestId": req_id})
                except Exception:
                    pass

            cdp.on("Fetch.requestPaused", _on_paused)
            self._cdp_sessions[pid] = cdp
        except Exception:
            pass

    def _on_console(self, msg) -> None:
        try:
            level = str(getattr(msg, "type", "log") or "log").lower()[:20]
            txt = str(getattr(msg, "text", "") or "")[:400]
            self._console_logs.append({"ts": _utc_hms(), "level": level, "text": txt})
            self._console_logs = self._console_logs[-MAX_TELEMETRY_LOGS:]
        except Exception:
            pass

    def _on_pageerror(self, err) -> None:
        try:
            self._console_logs.append({"ts": _utc_hms(), "level": "error", "text": str(err)[:400]})
            self._console_logs = self._console_logs[-MAX_TELEMETRY_LOGS:]
        except Exception:
            pass

    def _on_response(self, resp) -> None:
        try:
            url = str(resp.url or "")
            if url.startswith(("data:", "blob:")):
                return
            req = resp.request
            status = int(resp.status)
            self._network_logs.append({
                "ts": _utc_hms(),
                "method": str(req.method or "GET"),
                "status": status,
                "url": url[:240],
                "ok": status < 400,
                "resource_type": str(req.resource_type or ""),
            })
            self._network_logs = self._network_logs[-MAX_TELEMETRY_LOGS:]
        except Exception:
            pass

    def _on_requestfailed(self, req) -> None:
        try:
            url = str(req.url or "")
            if url.startswith(("data:", "blob:")):
                return
            self._network_logs.append({
                "ts": _utc_hms(),
                "method": str(req.method or "GET"),
                "status": 0,
                "url": url[:240],
                "ok": False,
                "resource_type": str(req.resource_type or ""),
                "error": str(req.failure or "failed")[:140],
            })
            self._network_logs = self._network_logs[-MAX_TELEMETRY_LOGS:]
        except Exception:
            pass

    def _on_download(self, download) -> None:
        try:
            dl_url = str(download.url or "")
            if dl_url.startswith(("http://", "https://")):
                self._validate_public_url(dl_url, allow_data=False)
            safe_name = _sanitize_filename(download.suggested_filename)
            ws_root = ide_engine._ws_root(self._workspace_id)
            target, norm_rel = ide_engine._jail_path(ws_root, f"downloads/{safe_name}")
            if target.exists():
                stem, suf = target.stem[:80], target.suffix[:20]
                for idx in range(1, 100):
                    cand_name = f"{stem}_{idx}{suf}"
                    cand_target, cand_rel = ide_engine._jail_path(ws_root, f"downloads/{cand_name}")
                    if not cand_target.exists():
                        target, norm_rel, safe_name = cand_target, cand_rel, cand_name
                        break
            target.parent.mkdir(parents=True, exist_ok=True)
            download.save_as(str(target))
            size_bytes = target.stat().st_size if target.is_file() else 0
            self._downloads.append({
                "name": safe_name,
                "workspace_path": norm_rel,
                "url": dl_url[:300],
                "size": size_bytes,
                "ts": _utc_hms(),
            })
            self._downloads = self._downloads[-MAX_TELEMETRY_LOGS:]
            self._log("download", f"{norm_rel} ({size_bytes}B)")
        except Exception as exc:
            self._log("download", f"Lỗi tải tệp: {exc}", ok=False)

    def _on_page_closed(self, page) -> None:
        pid = id(page)
        self._attached_pages.discard(pid)
        self._cdp_sessions.pop(pid, None)
        if page is self._page:
            if self._context is not None:
                rem = [p for p in self._context.pages if not p.is_closed() and p is not page]
                self._page = rem[-1] if rem else None
            else:
                self._page = None

    def _attach_page_listeners(self, page) -> None:
        pid = id(page)
        if pid in self._attached_pages:
            return
        self._attached_pages.add(pid)
        page.on("console", self._on_console)
        page.on("pageerror", self._on_pageerror)
        page.on("response", self._on_response)
        page.on("requestfailed", self._on_requestfailed)
        page.on("download", self._on_download)
        page.on("close", lambda _p=page: self._on_page_closed(_p))
        self._attach_redirect_guard(page)

    def _on_new_page(self, page) -> None:
        self._attach_page_listeners(page)

    def _ensure_browser(self) -> None:
        from playwright.sync_api import sync_playwright

        if self._pw is None:
            self._pw = sync_playwright().start()
        if self._browser is None or not self._browser.is_connected():
            launch_args = [
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--disable-blink-features=AutomationControlled",
            ]
            env_exe = (os.environ.get("LUUVAN_BROWSER_EXECUTABLE") or "").strip()
            if env_exe and Path(env_exe).is_file():
                self._browser = self._pw.chromium.launch(headless=True, executable_path=env_exe, args=launch_args)
            else:
                try:
                    self._browser = self._pw.chromium.launch(headless=True, args=launch_args)
                except Exception as exc:
                    fb = _find_chromium_fallback()
                    if fb and "Executable doesn't exist" in str(exc):
                        self._browser = self._pw.chromium.launch(headless=True, executable_path=fb, args=launch_args)
                    else:
                        raise

    def _create_context(self, storage_state: str | None = None):
        self._ensure_browser()
        kw: dict = {
            "viewport": VIEWPORT,
            "locale": "vi-VN",
            "user_agent": DEFAULT_UA,
            "accept_downloads": True,
        }
        if storage_state:
            kw["storage_state"] = storage_state
        ctx = self._browser.new_context(**kw)
        ctx.add_init_script(_STEALTH_INIT_JS)
        ctx.route("**/*", self._route_guard)
        ctx.on("page", self._on_new_page)
        self._context = ctx
        return ctx

    def _ensure_context(self):
        self._ensure_browser()
        if self._context is None:
            return self._create_context()
        return self._context

    def _ensure_page(self):
        ctx = self._ensure_context()
        if self._page is not None and not self._page.is_closed():
            self._attach_page_listeners(self._page)
            return self._page
        open_pages = [p for p in ctx.pages if not p.is_closed()]
        self._page = open_pages[0] if open_pages else ctx.new_page()
        self._attach_page_listeners(self._page)
        return self._page

    def _close_context_only(self) -> None:
        self._cdp_sessions.clear()
        self._attached_pages.clear()
        if self._context is not None:
            try:
                self._context.close()
            except Exception:
                pass
        self._page = None
        self._context = None
        self._last_elements = []
        self._last_cursor = None

    def _close_internal(self) -> None:
        self._close_context_only()
        try:
            if self._browser is not None:
                self._browser.close()
        except Exception:
            pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass
        self._browser = None
        self._pw = None

    def _log(self, action: str, detail: str, ok: bool = True) -> None:
        self._action_log.append({
            "ts": _utc_hms(),
            "action": action,
            "detail": str(detail or "")[:140],
            "ok": ok,
        })
        self._action_log = self._action_log[-MAX_LOG_ITEMS:]

    def _tabs_info(self) -> list[dict]:
        if self._context is None:
            return []
        tabs: list[dict] = []
        for idx, p in enumerate(p for p in self._context.pages if not p.is_closed()):
            try:
                title = p.title() or ""
            except Exception:
                title = ""
            tabs.append({
                "index": idx,
                "url": p.url or "",
                "title": title[:120],
                "active": p is self._page,
            })
        return tabs

    def _remove_overlay(self, page) -> None:
        try:
            page.evaluate(_JS_REMOVE_SOM)
        except Exception:
            pass

    def _snapshot(
        self,
        summary: str = "",
        ok: bool = True,
        error: str | None = None,
        include_text: bool = False,
        extra: dict | None = None,
    ) -> dict:
        tabs = self._tabs_info()
        if self._page is None or self._page.is_closed():
            res = {
                "ok": ok,
                "active": False,
                "url": "",
                "title": "",
                "screenshot_b64": "",
                "show_som": self._show_som,
                "elements": [],
                "tabs": tabs,
                "downloads": list(self._downloads),
                "console_logs": list(self._console_logs),
                "network_logs": list(self._network_logs),
                "action_log": list(self._action_log),
                "cursor": None,
                "summary": summary or "Trình duyệt đang nghỉ.",
                "error": error,
                "updated_at": int(time.time()),
            }
            if extra:
                res.update(extra)
            return res

        page = self._page
        dom_info: dict = {"url": page.url, "title": "", "text": "", "elements": []}
        shot_b64 = ""
        try:
            dom_info = page.evaluate(_JS_SCAN_AND_OVERLAY, {"maxElements": MAX_ELEMENTS, "drawOverlay": self._show_som})
        except Exception:
            pass
        try:
            shot_b64 = base64.b64encode(page.screenshot(type="jpeg", quality=72)).decode("ascii")
        except Exception:
            shot_b64 = ""
        finally:
            if self._show_som:
                self._remove_overlay(page)

        self._last_elements = dom_info.get("elements") or []
        res = {
            "ok": ok,
            "active": True,
            "url": dom_info.get("url") or page.url,
            "title": dom_info.get("title") or "",
            "screenshot_b64": shot_b64,
            "show_som": self._show_som,
            "elements": self._last_elements,
            "tabs": self._tabs_info(),
            "downloads": list(self._downloads),
            "console_logs": list(self._console_logs),
            "network_logs": list(self._network_logs),
            "action_log": list(self._action_log),
            "cursor": self._last_cursor,
            "summary": summary,
            "error": error,
            "updated_at": int(time.time()),
        }
        if include_text:
            res["text_excerpt"] = dom_info.get("text") or ""
        if extra:
            res.update(extra)
        return res

    def _navigate_guarded(self, page, nav_fn) -> None:
        self._last_ssrf_error = None
        try:
            nav_fn()
        except Exception as exc:
            if self._last_ssrf_error:
                raise ValueError(self._last_ssrf_error) from exc
            raise
        if self._last_ssrf_error:
            raise ValueError(self._last_ssrf_error)
        if page.url and page.url.startswith(("http://", "https://")):
            self._validate_public_url(page.url, allow_data=False)

    def _resolve_target(self, page, payload: dict, allow_text: bool = False, default_selector: str = ""):
        idx = payload.get("index")
        if idx is not None and str(idx).strip() != "":
            idx_int = int(idx)
            loc = page.locator(f'[data-luuvan-idx="{idx_int}"]').first
            try:
                if loc.count() > 0:
                    return ("locator", loc, f"[{idx_int}]")
            except Exception:
                pass
            hit = next((e for e in self._last_elements if e.get("index") == idx_int), None)
            if hit:
                return ("coords", (float(hit["x"]), float(hit["y"])), f"[{idx_int}]")
            raise ValueError(f"Không thấy phần tử số [{idx_int}] trong trang hiện tại.")
        sel = str(payload.get("selector") or default_selector or "").strip()
        if sel:
            return ("locator", page.locator(sel).first, sel)
        if allow_text:
            txt = str(payload.get("text") or "").strip()
            if txt:
                return ("locator", page.get_by_text(txt, exact=False).first, f'"{txt}"')
        return (None, None, "")

    def _focus_popup_if_opened(self, before_ids: set[int]) -> None:
        if self._context is None:
            return
        for p in self._context.pages:
            if not p.is_closed() and id(p) not in before_ids:
                self._attach_page_listeners(p)
                self._page = p
                self._last_cursor = None
                try:
                    p.wait_for_load_state("domcontentloaded", timeout=6000)
                except Exception:
                    pass
                break

    def _require_page(self):
        if self._page is None or self._page.is_closed():
            raise ValueError("Chưa có trang web nào đang mở. Hãy gọi browser_open trước.")
        return self._page

    # ---- Action Handlers ----

    def _act_open(self, payload: dict) -> dict:
        url = self._validate_public_url(payload.get("url", ""), allow_data=False)
        page = self._ensure_page()
        self._last_cursor = None
        self._navigate_guarded(page, lambda: page.goto(url, wait_until="domcontentloaded", timeout=25000))
        page.wait_for_timeout(500)
        self._log("open", url)
        return self._snapshot(f"Đã mở {page.title() or url}", include_text=True)

    def _act_click(self, payload: dict) -> dict:
        page = self._require_page()
        before_ids = {id(p) for p in self._context.pages} if self._context else set()
        self._last_ssrf_error = None
        x, y = payload.get("x"), payload.get("y")
        if x is not None and y is not None:
            cx = max(0.0, min(float(x), float(VIEWPORT["width"])))
            cy = max(0.0, min(float(y), float(VIEWPORT["height"])))
            page.mouse.click(cx, cy)
            self._last_cursor = {"x": int(round(cx)), "y": int(round(cy))}
            label = f"({int(round(cx))}, {int(round(cy))})"
        else:
            kind, target, label = self._resolve_target(page, payload, allow_text=True)
            if kind == "locator":
                box = None
                try:
                    box = target.bounding_box(timeout=8000)
                except Exception:
                    pass
                target.click(timeout=8000)
                if box:
                    self._last_cursor = {"x": int(round(box["x"] + box["width"] / 2)), "y": int(round(box["y"] + box["height"] / 2))}
            elif kind == "coords":
                page.mouse.click(target[0], target[1])
                self._last_cursor = {"x": int(round(target[0])), "y": int(round(target[1]))}
            else:
                raise ValueError("Thiếu tọa độ (x, y), chỉ số [index], selector hoặc văn bản để bấm.")
        page.wait_for_timeout(600)
        self._focus_popup_if_opened(before_ids)
        if self._last_ssrf_error:
            raise ValueError(self._last_ssrf_error)
        if self._page and not self._page.is_closed() and self._page.url.startswith(("http://", "https://")):
            self._validate_public_url(self._page.url, allow_data=False)
        self._log("click", label)
        cur = self._page or page
        return self._snapshot(f"Đã bấm {label} trên {cur.title() or cur.url}", include_text=True)

    def _act_type(self, payload: dict) -> dict:
        page = self._require_page()
        text_val = str(payload.get("text") if payload.get("text") is not None else "")
        clear_first = bool(payload["clear_first"]) if "clear_first" in payload else bool(payload.get("clear", True))
        press_enter = bool(payload["press_enter"]) if "press_enter" in payload else bool(payload.get("submit", False))
        kind, target, label = self._resolve_target(page, payload, allow_text=False)
        if kind == "locator":
            box = None
            try:
                box = target.bounding_box(timeout=8000)
            except Exception:
                pass
            target.click(timeout=8000)
            if box:
                self._last_cursor = {"x": int(round(box["x"] + box["width"] / 2)), "y": int(round(box["y"] + box["height"] / 2))}
        elif kind == "coords":
            page.mouse.click(target[0], target[1])
            self._last_cursor = {"x": int(round(target[0])), "y": int(round(target[1]))}
        if clear_first:
            page.keyboard.press("Control+a")
            page.keyboard.press("Backspace")
        if text_val:
            page.keyboard.type(text_val, delay=18 if len(text_val) <= 120 else 3)
        if press_enter:
            page.keyboard.press("Enter")
            page.wait_for_timeout(700)
        else:
            page.wait_for_timeout(250)
        self._log("type", f"{label + ': ' if label else ''}{text_val[:50]}")
        return self._snapshot(f"Đã nhập văn bản trên {page.title() or page.url}", include_text=True)

    def _act_select(self, payload: dict) -> dict:
        page = self._require_page()
        kind, target, label = self._resolve_target(page, payload, allow_text=False)
        if kind != "locator":
            raise ValueError("Cần chỉ định [index] hoặc CSS selector của thẻ <select>.")
        val = payload.get("value")
        lbl = payload.get("label")
        box = None
        try:
            box = target.bounding_box(timeout=8000)
        except Exception:
            pass
        if val is not None and str(val) != "":
            try:
                target.select_option(value=str(val), timeout=8000)
            except Exception:
                target.select_option(label=str(val), timeout=8000)
            chosen = str(val)
        elif lbl is not None and str(lbl) != "":
            target.select_option(label=str(lbl), timeout=8000)
            chosen = str(lbl)
        else:
            raise ValueError("Thiếu giá trị (value hoặc label) để chọn trong select.")
        if box:
            self._last_cursor = {"x": int(round(box["x"] + box["width"] / 2)), "y": int(round(box["y"] + box["height"] / 2))}
        page.wait_for_timeout(350)
        self._log("select", f"{label} -> {chosen[:60]}")
        return self._snapshot(f"Đã chọn '{chosen}' trên {label}", include_text=True)

    def _act_hover(self, payload: dict) -> dict:
        page = self._require_page()
        x, y = payload.get("x"), payload.get("y")
        if x is not None and y is not None:
            cx = max(0.0, min(float(x), float(VIEWPORT["width"])))
            cy = max(0.0, min(float(y), float(VIEWPORT["height"])))
            page.mouse.move(cx, cy)
            self._last_cursor = {"x": int(round(cx)), "y": int(round(cy))}
            label = f"({int(round(cx))}, {int(round(cy))})"
        else:
            kind, target, label = self._resolve_target(page, payload, allow_text=True)
            if kind == "locator":
                box = None
                try:
                    box = target.bounding_box(timeout=8000)
                except Exception:
                    pass
                target.hover(timeout=8000)
                if box:
                    self._last_cursor = {"x": int(round(box["x"] + box["width"] / 2)), "y": int(round(box["y"] + box["height"] / 2))}
            elif kind == "coords":
                page.mouse.move(target[0], target[1])
                self._last_cursor = {"x": int(round(target[0])), "y": int(round(target[1]))}
            else:
                raise ValueError("Thiếu chỉ số [index], selector hoặc tọa độ (x, y) để di chuột.")
        page.wait_for_timeout(300)
        self._log("hover", label)
        return self._snapshot(f"Đã di chuột tới {label}", include_text=True)

    def _act_press_key(self, payload: dict) -> dict:
        page = self._require_page()
        key = str(payload.get("key") or "Enter").strip() or "Enter"
        page.keyboard.press(key)
        page.wait_for_timeout(450)
        self._log("press_key", key)
        return self._snapshot(f"Đã nhấn phím {key}", include_text=True)

    def _act_scroll(self, payload: dict) -> dict:
        page = self._require_page()
        direction = str(payload.get("direction") or "down").strip().lower()
        amt = max(100, min(int(payload.get("amount") or 600), 5000))
        if direction == "top":
            page.evaluate("window.scrollTo({top: 0, behavior: 'instant'})")
            detail = "top"
        elif direction == "bottom":
            page.evaluate("window.scrollTo({top: document.body ? document.body.scrollHeight : 1e9, behavior: 'instant'})")
            detail = "bottom"
        else:
            dy = -amt if direction == "up" else amt
            page.mouse.wheel(0, dy)
            detail = f"{'up' if direction == 'up' else 'down'} {amt}px"
        page.wait_for_timeout(350)
        self._log("scroll", detail)
        return self._snapshot(f"Đã cuộn {detail}", include_text=True)

    def _act_wait(self, payload: dict) -> dict:
        page = self._require_page()
        sel = str(payload.get("selector") or "").strip()
        txt = str(payload.get("text") or "").strip()
        raw_ms = payload.get("ms") if payload.get("ms") is not None else payload.get("timeout_ms")
        if sel:
            cap = max(200, min(int(raw_ms or 5000), MAX_WAIT_MS))
            page.locator(sel).first.wait_for(state="visible", timeout=cap)
            detail = f"selector {sel}"
        elif txt:
            cap = max(200, min(int(raw_ms or 5000), MAX_WAIT_MS))
            page.get_by_text(txt, exact=False).first.wait_for(state="visible", timeout=cap)
            detail = f'text "{txt}"'
        else:
            cap = max(0, min(int(raw_ms if raw_ms is not None else 1000), MAX_WAIT_MS))
            page.wait_for_timeout(cap)
            detail = f"{cap}ms"
        self._log("wait", detail)
        return self._snapshot(f"Đã chờ {detail}", include_text=True)

    def _act_nav(self, op: str) -> dict:
        page = self._require_page()
        if op == "back":
            self._navigate_guarded(page, lambda: page.go_back(wait_until="domcontentloaded", timeout=15000))
            verb = "Quay lại"
        elif op == "forward":
            self._navigate_guarded(page, lambda: page.go_forward(wait_until="domcontentloaded", timeout=15000))
            verb = "Tiến tới"
        else:
            self._navigate_guarded(page, lambda: page.reload(wait_until="domcontentloaded", timeout=20000))
            verb = "Tải lại"
        page.wait_for_timeout(450)
        self._log(op, page.url)
        return self._snapshot(f"{verb} {page.title() or page.url}", include_text=True)

    def _act_tabs(self, payload: dict) -> dict:
        op = str(payload.get("op") or "list").strip().lower()
        if op == "list":
            self._log("tabs", f"list ({len(self._tabs_info())})")
            return self._snapshot("Danh sách các tab đang mở.")

        if op == "new":
            raw_url = str(payload.get("url") or "").strip()
            valid_url = self._validate_public_url(raw_url, allow_data=False) if raw_url else ""
            ctx = self._ensure_context()
            new_page = ctx.new_page()
            self._attach_page_listeners(new_page)
            self._page = new_page
            self._last_cursor = None
            if valid_url:
                self._navigate_guarded(new_page, lambda: new_page.goto(valid_url, wait_until="domcontentloaded", timeout=25000))
                new_page.wait_for_timeout(450)
            self._log("tabs", f"new {valid_url or 'blank'}")
            return self._snapshot(f"Đã mở tab mới{': ' + (new_page.title() or valid_url) if valid_url else ''}", include_text=bool(valid_url))

        if self._context is None:
            raise ValueError("Chưa có phiên trình duyệt nào đang mở.")
        pages = [p for p in self._context.pages if not p.is_closed()]
        if not pages:
            raise ValueError("Không có tab nào đang mở.")

        if op == "switch":
            if payload.get("tab_index") is None:
                raise ValueError("Thiếu chỉ số tab_index để chuyển tab.")
            idx = int(payload["tab_index"])
            if not (0 <= idx < len(pages)):
                raise ValueError(f"tab_index={idx} nằm ngoài phạm vi 0..{len(pages) - 1}.")
            self._page = pages[idx]
            self._attach_page_listeners(self._page)
            self._last_cursor = None
            try:
                self._page.bring_to_front()
            except Exception:
                pass
            self._log("tabs", f"switch #{idx}")
            return self._snapshot(f"Đã chuyển sang tab [{idx}] {self._page.title() or self._page.url}", include_text=True)

        if op == "close":
            raw_idx = payload.get("tab_index")
            if raw_idx is None:
                idx = pages.index(self._page) if self._page in pages else len(pages) - 1
            else:
                idx = int(raw_idx)
                if not (0 <= idx < len(pages)):
                    raise ValueError(f"tab_index={idx} nằm ngoài phạm vi 0..{len(pages) - 1}.")
            victim = pages[idx]
            remaining = [p for i, p in enumerate(pages) if i != idx]
            try:
                victim.close()
            except Exception:
                pass
            if remaining:
                next_idx = min(idx, len(remaining) - 1)
                self._page = remaining[next_idx]
                self._attach_page_listeners(self._page)
            else:
                self._page = None
            self._last_cursor = None
            self._log("tabs", f"close #{idx}")
            return self._snapshot(f"Đã đóng tab [{idx}].")

        raise ValueError(f"Thao tác tab không hợp lệ: {op} (hỗ trợ list/new/switch/close).")

    def _act_upload_file(self, payload: dict) -> dict:
        page = self._require_page()
        raw_path = str(payload.get("workspace_path") or payload.get("path") or "").strip()
        if not raw_path:
            raise ValueError("Thiếu đường dẫn tệp trong workspace (workspace_path).")
        ws_root = ide_engine._ws_root(self._workspace_id)
        target, norm_rel = ide_engine._jail_path(ws_root, raw_path)
        if not target.is_file():
            raise ValueError(f"Không tìm thấy tệp trong workspace: {norm_rel}")

        kind, loc, label = self._resolve_target(page, payload, allow_text=False, default_selector='input[type="file"]')
        if kind != "locator":
            loc = page.locator('input[type="file"]').first
            label = 'input[type="file"]'
        try:
            loc.set_input_files(str(target), timeout=8000)
        except Exception:
            nested = loc.locator('input[type="file"]').first
            if nested.count() > 0:
                nested.set_input_files(str(target), timeout=8000)
            else:
                page.locator('input[type="file"]').first.set_input_files(str(target), timeout=8000)
        page.wait_for_timeout(400)
        self._log("upload_file", f"{label} <- {norm_rel}")
        return self._snapshot(f"Đã tải lên tệp {norm_rel}", include_text=True, extra={"workspace_path": norm_rel})

    def _act_save_pdf(self, payload: dict) -> dict:
        page = self._require_page()
        raw_out = str(payload.get("output_path") or "").strip() or f"exports/page_{int(time.time())}.pdf"
        if not raw_out.lower().endswith(".pdf"):
            raw_out += ".pdf"
        ws_root = ide_engine._ws_root(self._workspace_id)
        target, norm_rel = ide_engine._jail_path(ws_root, raw_out)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._remove_overlay(page)
        try:
            page.pdf(path=str(target), format="A4", print_background=True)
        except Exception:
            jpeg_bytes = page.screenshot(type="jpeg", full_page=True, quality=82)
            target.write_bytes(_jpeg_to_pdf_bytes(jpeg_bytes))
        self._log("save_pdf", norm_rel)
        return self._snapshot(f"Đã xuất PDF vào {norm_rel}", extra={"workspace_path": norm_rel})

    def _act_full_screenshot(self, payload: dict) -> dict:
        page = self._require_page()
        raw_out = str(payload.get("output_path") or "").strip() or f"exports/screenshot_{int(time.time())}.png"
        if not raw_out.lower().endswith(".png"):
            raw_out += ".png"
        ws_root = ide_engine._ws_root(self._workspace_id)
        target, norm_rel = ide_engine._jail_path(ws_root, raw_out)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._remove_overlay(page)
        page.screenshot(path=str(target), full_page=True, type="png")
        self._log("full_screenshot", norm_rel)
        return self._snapshot(f"Đã lưu ảnh toàn trang vào {norm_rel}", extra={"workspace_path": norm_rel})

    def _act_extract(self, payload: dict) -> dict:
        page = self._require_page()
        mode = str(payload.get("mode") or "markdown").strip().lower()
        if mode not in ("markdown", "links", "tables", "elements", "html"):
            raise ValueError(f"Chế độ extract không hợp lệ: {mode} (hỗ trợ markdown/links/tables/elements/html).")
        self._remove_overlay(page)
        if mode == "elements":
            dom_info = page.evaluate(_JS_SCAN_AND_OVERLAY, {"maxElements": MAX_ELEMENTS, "drawOverlay": False})
            els = dom_info.get("elements") or []
            extracted = els
            text_excerpt = "\n".join(
                f"[{e['index']}] <{e['tag']}> {e.get('text') or e.get('placeholder') or e.get('href') or '(no text)'}"
                for e in els
            )[:12000]
        else:
            extracted = page.evaluate(_JS_EXTRACT, {"mode": mode, "maxChars": MAX_EXTRACT_CHARS, "maxHtml": MAX_HTML_CHARS})
            if mode == "links" and isinstance(extracted, list):
                text_excerpt = "\n".join(
                    f"- [{it.get('text') or it.get('href')}]({it.get('href')})" for it in extracted[:80]
                )[:12000]
            elif mode == "tables" and isinstance(extracted, list):
                blocks: list[str] = []
                for idx, tbl in enumerate(extracted, 1):
                    rows = tbl.get("rows") or []
                    if not rows:
                        continue
                    hdr = f"Bảng {idx}" + (f": {tbl['caption']}" if tbl.get("caption") else "")
                    md_rows = ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
                    if len(md_rows) >= 1:
                        sep = "| " + " | ".join("---" for _ in rows[0]) + " |"
                        md_rows.insert(1, sep)
                    blocks.append(hdr + "\n" + "\n".join(md_rows))
                text_excerpt = "\n\n".join(blocks)[:12000]
            else:
                text_excerpt = str(extracted or "")[:12000]
        self._log("extract", f"{mode} ({page.url[:80]})")
        return self._snapshot(
            f"Đã trích xuất ({mode}) từ {page.title() or page.url}",
            extra={"extract_mode": mode, "extracted": extracted, "text_excerpt": text_excerpt},
        )

    def _act_eval_js(self, payload: dict) -> dict:
        page = self._require_page()
        expr = str(payload.get("expression") or "").strip()
        if not expr:
            raise ValueError("Thiếu biểu thức JavaScript (expression).")
        try:
            raw_val = page.evaluate(expr)
        except Exception as exc:
            msg = str(exc)
            if "SyntaxError" in msg or "Illegal return" in msg:
                raw_val = page.evaluate(f"() => {{ {expr} }}")
            else:
                raise
        safe_val = _json_safe(raw_val)
        dumped = json.dumps(safe_val, ensure_ascii=False)
        if len(dumped) > MAX_EVAL_JSON_CHARS:
            dumped = dumped[:MAX_EVAL_JSON_CHARS] + "...[truncated]"
            safe_val = dumped
        self._log("eval_js", expr[:80])
        return self._snapshot(
            "Đã thực thi JavaScript trên trang.",
            extra={"eval_result": safe_val, "text_excerpt": dumped},
        )

    def _act_session(self, payload: dict) -> dict:
        op = str(payload.get("op") or "save").strip().lower()
        safe_profile = _sanitize_profile(payload.get("profile"))
        prof_dir = _get_profiles_dir()
        prof_path = (prof_dir / f"{safe_profile}.json").resolve()
        if not prof_path.is_relative_to(prof_dir.resolve()):
            raise ValueError("Tên hồ sơ phiên không hợp lệ.")

        if op == "save":
            if self._context is None:
                raise ValueError("Chưa có phiên trình duyệt để lưu.")
            self._context.storage_state(path=str(prof_path))
            self._log("session", f"save {safe_profile}")
            return self._snapshot(f"Đã lưu phiên '{safe_profile}'.", extra={"session_profile": safe_profile})

        if op == "load":
            if not prof_path.is_file():
                raise ValueError(f"Chưa tìm thấy hồ sơ phiên '{safe_profile}'.")
            cur_url = self._page.url if (self._page is not None and not self._page.is_closed()) else ""
            self._close_context_only()
            self._create_context(storage_state=str(prof_path))
            page = self._ensure_page()
            if cur_url and cur_url.startswith(("http://", "https://")):
                try:
                    self._validate_public_url(cur_url, allow_data=False)
                    self._navigate_guarded(page, lambda: page.goto(cur_url, wait_until="domcontentloaded", timeout=20000))
                except Exception:
                    pass
            self._log("session", f"load {safe_profile}")
            return self._snapshot(f"Đã nạp phiên '{safe_profile}'.", include_text=True, extra={"session_profile": safe_profile})

        if op == "clear":
            if self._context is not None:
                try:
                    self._context.clear_cookies()
                except Exception:
                    pass
                for p in list(self._context.pages):
                    if not p.is_closed():
                        try:
                            p.evaluate("() => { try { localStorage.clear(); sessionStorage.clear(); } catch (_) {} }")
                        except Exception:
                            pass
            if prof_path.is_file():
                prof_path.unlink()
            self._log("session", f"clear {safe_profile}")
            return self._snapshot(f"Đã xóa dữ liệu phiên '{safe_profile}'.", extra={"session_profile": safe_profile})

        raise ValueError(f"Thao tác session không hợp lệ: {op} (hỗ trợ save/load/clear).")

    def _act_toggle_som(self, payload: dict) -> dict:
        if "enabled" in payload and payload["enabled"] is not None:
            self._show_som = bool(payload["enabled"])
        else:
            self._show_som = not self._show_som
        self._log("toggle_som", "on" if self._show_som else "off")
        return self._snapshot(f"Đã {'bật' if self._show_som else 'tắt'} đánh số phần tử SoM.")

    def _run_on_worker(self, fn_name: str, payload: dict) -> dict:
        self._last_used = time.monotonic()
        if payload.get("workspace_id"):
            self._workspace_id = ide_engine.validate_ws_id(payload.get("workspace_id"))
        action = str(fn_name or "").strip().lower()
        if action == "click_xy":
            action = "click"
        if action == "get_state":
            return self._snapshot("Trạng thái trình duyệt hiện tại.")
        if action == "close":
            self._close_internal()
            self._log("close", "Đóng phiên trình duyệt")
            return self._snapshot("Đã đóng trình duyệt tự động.")

        handlers = {
            "open": self._act_open,
            "click": self._act_click,
            "type": self._act_type,
            "select": self._act_select,
            "hover": self._act_hover,
            "press_key": self._act_press_key,
            "scroll": self._act_scroll,
            "wait": self._act_wait,
            "back": lambda _p: self._act_nav("back"),
            "forward": lambda _p: self._act_nav("forward"),
            "reload": lambda _p: self._act_nav("reload"),
            "tabs": self._act_tabs,
            "upload_file": self._act_upload_file,
            "save_pdf": self._act_save_pdf,
            "full_screenshot": self._act_full_screenshot,
            "extract": self._act_extract,
            "eval_js": self._act_eval_js,
            "session": self._act_session,
            "toggle_som": self._act_toggle_som,
        }
        handler = handlers.get(action)
        if handler is None:
            raise ValueError(f"Không hỗ trợ thao tác trình duyệt: {fn_name}")
        return handler(payload)

    def _worker_loop(self) -> None:
        while True:
            try:
                fn_name, payload, done_ev, result_box = self._q.get(timeout=15.0)
            except queue.Empty:
                if self._browser is not None and (time.monotonic() - self._last_used) > IDLE_CLOSE_SEC:
                    self._close_internal()
                continue
            try:
                result_box["data"] = self._run_on_worker(fn_name, payload)
            except Exception as exc:
                msg = str(exc)
                self._log(fn_name, msg, ok=False)
                result_box["data"] = self._snapshot(summary=f"Lỗi trình duyệt: {msg}", ok=False, error=msg)
            finally:
                done_ev.set()

    def dispatch(self, fn_name: str, payload: dict | None = None, timeout: float = 45.0) -> dict:
        self._ensure_worker()
        done_ev = threading.Event()
        result_box: dict = {}
        self._q.put((fn_name, dict(payload or {}), done_ev, result_box))
        if not done_ev.wait(timeout=timeout):
            return {
                "ok": False,
                "active": False,
                "error": "Thao tác trình duyệt quá thời gian chờ.",
                "summary": "Timeout trình duyệt",
            }
        return result_box.get("data") or {"ok": False, "error": "Không nhận được phản hồi trình duyệt."}


_CONTROLLER = BrowserController()


def get_browser() -> BrowserController:
    return _CONTROLLER
