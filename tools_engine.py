"""Modular agentic tool engine and NVIDIA GPU telemetry for Roloc AI."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_tz
import gzip, http.client, io, ipaddress, json, os, re, socket, ssl
import subprocess, sys, tempfile, threading, time, urllib.parse, urllib.request, zlib
from html.parser import HTMLParser
from pathlib import Path

import agent_tools
import context_engine
import ide_engine
import skills_engine

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:
    ZoneInfo, ZoneInfoNotFoundError = None, Exception  # type: ignore[assignment,misc]
try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None  # type: ignore[assignment]
try:
    from ddgs import DDGS  # type: ignore[import-not-found]
except ImportError:
    try: from duckduckgo_search import DDGS  # type: ignore[import-not-found]
    except ImportError: DDGS = None  # type: ignore[assignment]

MAX_DOWNLOAD_BYTES, MAX_DECOMPRESSED_BYTES = 1_572_864, 3_145_728
FETCH_TIMEOUT_SEC, MAX_REDIRECTS, PYTHON_TIMEOUT_SEC = 12, 5, 10
MAX_PYTHON_OUTPUT_CHARS, MAX_CODE_BYTES, TELEMETRY_CACHE_TTL_SEC = 6000, 65_536, 1.5
DEFAULT_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
WIKI_UA = os.environ.get("LUUVAN_WIKI_UA", "RolocAI-Tools/1.0 (+https://github.com/xomno01/luuvan-ai)")
SKIP_TAGS = frozenset({"script", "style", "noscript", "nav", "footer", "svg", "template"})
BLOCK_TAGS = frozenset({"p", "div", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "article", "section"})
BINARY_PREFIXES = ("image/", "video/", "audio/", "application/pdf", "application/octet-stream", "application/zip")
VI_DAYS = ("Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật")


def _schema(name: str, desc: str, props: dict, req: list[str]) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {"type": "object", "properties": props, "required": req}}}


TOOL_SCHEMAS: list[dict] = [
    _schema("web_search", "Search the live web for current events, prices, recent news, facts, or references. Returns titled URLs and snippets.",
            {"query": {"type": "string", "description": "Search query."}, "max_results": {"type": "integer", "description": "Max results (1-10, default 6).", "default": 6}}, ["query"]),
    _schema("fetch_webpage", "Fetch and extract clean readable text from a public http(s) webpage URL.",
            {"url": {"type": "string", "description": "Public http:// or https:// URL."}, "max_chars": {"type": "integer", "description": "Max chars (500-20000, default 8000).", "default": 8000}}, ["url"]),
    _schema("run_python", "Execute Python 3 in an isolated sandbox (10s timeout) for exact math, data analysis, or code verification. Use print() for outputs.",
            {"code": {"type": "string", "description": "Python 3 code snippet to run."}}, ["code"]),
    _schema("get_current_time", "Get the exact current real-world date and time for a timezone.",
            {"timezone": {"type": "string", "description": "IANA timezone (default Asia/Ho_Chi_Minh).", "default": "Asia/Ho_Chi_Minh"}}, []),
] + agent_tools.EXTENDED_TOOL_SCHEMAS
_TOOL_META: list[dict] = [
    {"id": "web_search", "name": "Tìm kiếm web", "description": "Tra cứu thông tin mới nhất trên Internet kèm nguồn trích dẫn."},
    {"id": "fetch_webpage", "name": "Đọc trang web", "description": "Đọc và trích xuất văn bản sạch từ đường dẫn công khai."},
    {"id": "run_python", "name": "Chạy Python", "description": "Thực thi Python 3 trong sandbox cô lập để tính toán chính xác."},
    {"id": "get_current_time", "name": "Thời gian thực", "description": "Lấy ngày giờ hiện tại chính xác theo múi giờ."},
] + agent_tools.EXTENDED_TOOL_META
BASE_TOOL_IDS = frozenset({"web_search", "fetch_webpage", "run_python", "get_current_time"})
VALID_TOOL_IDS = BASE_TOOL_IDS | agent_tools.EXTENDED_TOOL_IDS
MUTATING_TOOLS = agent_tools.MUTATING_TOOLS
_telemetry_lock = threading.Lock()
_telemetry_cache: tuple[float, dict | None] = (0.0, None)


def expand_tools_enabled(raw_tools: object) -> list[str]:
    if not isinstance(raw_tools, list):
        return []
    return agent_tools.expand_tool_ids([str(x or "").strip() for x in raw_tools])


def get_available_tools_meta() -> list[dict]:
    return [dict(item) for item in _TOOL_META]

_BROWSER_INTENT_RE = re.compile(
    r"(browser|trình\s*duyệt|mở\s*web|mở\s*trang|chụp\s*màn\s*hình|screenshot|"
    r"click|bấm\s*nút|đăng\s*nhập|điền\s*form|cào\s*web|scrape|https?://)",
    re.IGNORECASE,
)

_FAST_FILES_RE = re.compile(
    r"(tệp|file|code|mã\s*nguồn|script|word|docx|excel|xlsx|pdf|slide|pptx|workspace|csv|json|html)",
    re.IGNORECASE,
)
_FAST_CORE_TOOL_NAMES = frozenset({"web_search", "fetch_webpage", "run_python", "get_current_time"})


def _compact_schema(schema: dict) -> dict:
    """Return a slim copy of an OpenAI/Ollama tool schema (>50% fewer bytes, preserving array hints)."""
    fn = schema.get("function") or {}
    params = fn.get("parameters") or {}
    raw_props = params.get("properties") if isinstance(params.get("properties"), dict) else {}
    compact_props: dict = {}
    for pk, pv in raw_props.items():
        if not isinstance(pv, dict):
            continue
        cp = {k: v for k, v in pv.items() if k != "description"}
        if pv.get("type") == "array":
            desc = _ws(str(pv.get("description") or ""))
            if desc:
                cp["description"] = desc[:56]
        compact_props[pk] = cp
    return {
        "type": "function",
        "function": {
            "name": fn.get("name", ""),
            "description": _ws(str(fn.get("description") or ""))[:64],
            "parameters": {
                "type": "object",
                "properties": compact_props,
                "required": list(params.get("required") or []),
            },
        },
    }


def get_tools_for_ollama(enabled_ids: list[str] | None) -> list[dict]:
    allowed = {tid for tid in (enabled_ids or []) if tid in VALID_TOOL_IDS}
    return [s for s in TOOL_SCHEMAS if s["function"]["name"] in allowed]


def get_tools_for_request(
    enabled_ids: list[str] | None,
    user_text: str = "",
    is_deepseek: bool = False,
    slash_cmd: str | None = None,
    effort_mode: str = "",
) -> list[dict]:
    """Select full schemas for Qwen/Ollama, or compact domain/effort-filtered schemas for DeepSeek & Nhanh."""
    full = get_tools_for_ollama(enabled_ids)
    eff = str(effort_mode or "").strip().lower()
    slash_low = str(slash_cmd or "").lower()

    if eff == "fast" and slash_low not in ("/code", "/browser", "/debug", "/office", "/plan", "/harness"):
        want_files = bool(_FAST_FILES_RE.search(user_text or ""))
        fast_out: list[dict] = []
        for s in full:
            fn_name = str((s.get("function") or {}).get("name") or "")
            if fn_name in _FAST_CORE_TOOL_NAMES:
                fast_out.append(_compact_schema(s))
            elif want_files and fn_name.startswith(("ws_", "office_", "ide_")):
                fast_out.append(_compact_schema(s))
        return fast_out

    if not is_deepseek:
        return full
    keep_browser = (slash_low == "/browser") or bool(_BROWSER_INTENT_RE.search(user_text or ""))
    out: list[dict] = []
    for s in full:
        fn_name = str((s.get("function") or {}).get("name") or "")
        if not keep_browser and fn_name.startswith("browser_"):
            continue
        out.append(_compact_schema(s))
    return out

_CTX_START = "<!-- luuvan:ctx:start -->"
_CTX_END = "<!-- luuvan:ctx:end -->"
_LEGACY_SYS_PREFIXES = (
    "Bạn là **Roloc AI**, trợ lý AI tự chủ toàn năng chạy trực tiếp trên GPU riêng",
    "Bạn là **Roloc AI**, trợ lý AI tự chủ toàn năng chạy trực tiếp trên GPU riêng",
)


def _resolve_skills_context(active_skills: object) -> tuple[list[dict], str]:
    playbooks: list[dict] = []
    seen_slugs: set[str] = set()
    compact_idx = ""

    if isinstance(active_skills, dict):
        raw_list = active_skills.get("active_skills") or []
        compact_idx = str(active_skills.get("index") or "").strip()
    elif isinstance(active_skills, (list, tuple)):
        raw_list = list(active_skills)
    else:
        raw_list = [sk for sk in skills_engine.list_skills() if sk.get("mode") == "pinned"]

    for item in raw_list:
        sk: dict | None = None
        if isinstance(item, dict) and item.get("slug"):
            sk = item
        elif isinstance(item, str) and item.strip():
            sk = skills_engine.get_skill_playbook(item.strip())
        if not sk or sk.get("mode") == "off":
            continue
        slug = str(sk.get("slug") or "").strip()
        if slug and slug not in seen_slugs:
            seen_slugs.add(slug)
            playbooks.append(sk)

    if not compact_idx:
        compact_idx = skills_engine.build_compact_skill_index()
    return playbooks, compact_idx


def _stable_hour_line(timezone: str = "Asia/Ho_Chi_Minh") -> str:
    """Return a date + whole-hour string (no seconds) so prompt KV-cache prefix stays valid across turns."""
    tz_obj = None
    if ZoneInfo is not None:
        try:
            tz_obj = ZoneInfo(timezone)
        except Exception:
            tz_obj = None
    if tz_obj is None:
        tz_obj = dt_tz(timedelta(hours=7))
    now = datetime.now(tz_obj)
    return (
        f"Thời gian tham chiếu: {VI_DAYS[now.weekday()]}, {now.strftime('%d/%m/%Y')}, "
        f"khung giờ {now.strftime('%H:00')} ({timezone}). Khi cần chính xác từng phút/giây, gọi `get_current_time`."
    )


def build_tool_system_prompt(
    tools_enabled: list[str] | None = None,
    gpu_label: str = "NVIDIA A100-SXM4-80GB",
    workspace_id: str = "default",
    active_skills: object = None,
    slash_meta: dict | None = None,
    session_ledger_text: str = "",
    harness_lessons_text: str = "",
    effort_hint: str = "",
    include_skill_index: bool = True,
) -> str:
    clean_enabled = expand_tools_enabled(tools_enabled) if isinstance(tools_enabled, list) else []
    hints = {
        "web_search": "- `web_search`: dùng cho thông tin thời sự, giá cả, số liệu mới; luôn trích dẫn nguồn thật bằng Markdown `[Tiêu đề](URL)`, không bịa link.",
        "fetch_webpage": "- `fetch_webpage`: dùng để đọc chi tiết nội dung một liên kết công khai.",
        "run_python": "- `run_python`: dùng cho phép tính chính xác, phân tích dữ liệu, kiểm chứng mã; luôn gọi `print(...)` để xuất kết quả.",
        "get_current_time": "- `get_current_time`: dùng khi cần ngày giờ hiện tại theo múi giờ cụ thể.",
    }
    seen_lines: set[str] = set()
    tool_bullets: list[str] = []
    extra_notes: list[str] = []
    for t in clean_enabled:
        h = hints.get(t)
        if h and h not in seen_lines:
            seen_lines.add(h)
            tool_bullets.append(h)
    for h in agent_tools.build_extended_prompt_hints(clean_enabled, workspace_id):
        if h and h not in seen_lines:
            seen_lines.add(h)
            if h.lstrip().startswith("- "):
                tool_bullets.append(h)
            elif h.strip():
                extra_notes.append(h.strip())

    # Line 1 MUST stay 100% static (no live seconds) so llama.cpp / Ollama KV cache reuses prefix across turns.
    sections: list[str] = [
        f"Bạn là **Roloc AI**, trợ lý AI tự chủ toàn năng chạy trực tiếp trên GPU riêng ({gpu_label})."
    ]
    if tool_bullets:
        sections.append(
            "Hãy chủ động phối hợp công cụ để giải quyết triệt để nhiệm vụ; tuyệt đối chỉ báo cáo kết quả đã thực sự quan sát từ công cụ:\n"
            + "\n".join(tool_bullets)
        )
    if extra_notes:
        sections.extend(extra_notes)

    if isinstance(slash_meta, dict) and slash_meta.get("command"):
        cmd = str(slash_meta.get("command") or "")
        title = str(slash_meta.get("title") or "")
        desc = str(slash_meta.get("description") or "")
        sections.append(f"[CHẾ ĐỘ LỆNH {cmd}] {title}: {desc}".strip())

    playbooks, compact_idx = _resolve_skills_context(active_skills)
    if playbooks:
        pb_lines = ["[KỸ NĂNG CHUYÊN SÂU ĐANG KÍCH HOẠT]"]
        for sk in playbooks:
            pb_lines.append(
                f"### [{sk['slug']}] {sk.get('name', sk['slug'])} ({sk.get('source', '')})\n{sk.get('instructions', '')}"
            )
        sections.append("\n\n".join(pb_lines))

    if compact_idx and include_skill_index:
        sections.append(
            "[DANH MỤC KỸ NĂNG RÚT GỌN — gọi `load_skill(slug)` nếu cần nạp sâu thêm giữa chừng]\n"
            + compact_idx
        )

    lessons_clean = str(harness_lessons_text or "").strip()
    if lessons_clean:
        sections.append(lessons_clean)

    effort_clean = str(effort_hint or "").strip()
    if effort_clean:
        sections.append(effort_clean)

    # Rounded hour reference goes near the tail right before ledger to preserve long KV-cache prefix hits
    sections.append(_stable_hour_line("Asia/Ho_Chi_Minh"))

    ledger_clean = str(session_ledger_text or "").strip()
    if ledger_clean:
        sections.append(ledger_clean)

    return "\n\n".join(sec for sec in sections if sec)


def inject_tool_system_prompt(
    messages: list[dict],
    enabled_tools: list[str] | None = None,
    gpu_label: str = "NVIDIA A100-SXM4-80GB",
    workspace_id: str = "default",
    active_skills: object = None,
    slash_meta: dict | None = None,
    session_ledger_text: str = "",
    harness_lessons_text: str = "",
    effort_hint: str = "",
    include_skill_index: bool = True,
) -> list[dict]:
    """Return a new message list with tool, active skill, effort hint, harness lessons, and ledger guidance."""
    guidance = build_tool_system_prompt(
        enabled_tools or [],
        gpu_label,
        workspace_id=workspace_id,
        active_skills=active_skills,
        slash_meta=slash_meta,
        session_ledger_text=session_ledger_text,
        harness_lessons_text=harness_lessons_text,
        effort_hint=effort_hint,
        include_skill_index=include_skill_index,
    )
    tagged = f"{_CTX_START}\n{guidance}\n{_CTX_END}"
    new_messages: list[dict] = []
    merged = False
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        copy = dict(msg)
        if not merged and copy.get("role") == "system":
            existing = str(copy.get("content") or "")
            cleaned = re.sub(
                rf"{re.escape(_CTX_START)}.*?{re.escape(_CTX_END)}",
                "",
                existing,
                flags=re.DOTALL,
            ).strip()
            if cleaned.startswith(_LEGACY_SYS_PREFIXES):
                copy["content"] = tagged
            else:
                copy["content"] = f"{tagged}\n\n{cleaned}" if cleaned else tagged
            merged = True
        new_messages.append(copy)
    if not merged:
        new_messages.insert(0, {"role": "system", "content": tagged})
    return new_messages

def _ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()

def _domain(url: str) -> str:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host

def _decode_ddg_url(href: str) -> str:
    href = (href or "").strip()
    href = f"https:{href}" if href.startswith("//") else (f"https://duckduckgo.com{href}" if href.startswith("/") else href)
    p = urllib.parse.urlparse(href)
    if p.hostname and p.hostname.endswith("duckduckgo.com"):
        uddg = None if p.path.startswith("/y.js") else urllib.parse.parse_qs(p.query).get("uddg")
        return urllib.parse.unquote(uddg[0]).strip() if uddg else ""
    return href if p.scheme in ("http", "https") else ""

def _norm_sources(raw_items: list[tuple[str, str, str]], limit: int) -> list[dict]:
    sources, seen = [], set()
    for title, url, snippet in raw_items:
        u = (url or "").strip()
        p, key = urllib.parse.urlparse(u), u.rstrip("/")
        if p.scheme not in ("http", "https") or not p.hostname or key in seen:
            continue
        seen.add(key)
        dom = _domain(u)
        sources.append({"title": _ws(title)[:180] or dom, "url": u, "domain": dom, "snippet": _ws(snippet)[:350]})
        if len(sources) >= limit:
            break
    return sources

class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip, self._in_title, self.title_parts, self.parts = 0, False, [], []
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in SKIP_TAGS: self._skip += 1
        elif t == "title" and not self._skip: self._in_title = True
        elif t in BLOCK_TAGS and not self._skip: self.parts.append("\n")
    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in SKIP_TAGS and self._skip: self._skip -= 1
        elif t == "title": self._in_title = False
        elif t in BLOCK_TAGS and not self._skip: self.parts.append("\n")
    def handle_data(self, data: str) -> None:
        if not self._skip: (self.title_parts if self._in_title else self.parts).append(data)

class _DDGParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results, self._href, self._mode, self._t, self._s = [], "", "", [], []
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        amap = {k.lower(): (v or "") for k, v in attrs}
        cls = set(amap.get("class", "").split())
        if tag == "a" and ("result__a" in cls or "result-link" in cls):
            self._flush()
            self._href, self._mode, self._t, self._s = amap.get("href", ""), "t", [], []
        elif self._href and ("result__snippet" in cls or "result-snippet" in cls):
            self._mode = "s"
    def handle_endtag(self, tag: str) -> None:
        if (tag == "a" and self._mode == "t") or (tag in ("a", "td", "div", "span") and self._mode == "s"):
            self._mode = ""
    def handle_data(self, data: str) -> None:
        if self._mode == "t": self._t.append(data)
        elif self._mode == "s": self._s.append(data)
    def _flush(self) -> None:
        if url := _decode_ddg_url(self._href): self.results.append(("".join(self._t), url, "".join(self._s)))
        self._href = ""
    def close(self) -> None:
        super().close(); self._flush()

def _extract_text(html_text: str) -> tuple[str, str]:
    if BeautifulSoup is not None:
        soup = BeautifulSoup(html_text, "html.parser")
        title = _ws(soup.title.get_text(" ", strip=True)) if soup.title else ""
        for tag in soup.find_all(list(SKIP_TAGS)): tag.decompose()
        raw = soup.get_text("\n", strip=True)
    else:
        p = _TextExtractor(); p.feed(html_text); p.close()
        title, raw = _ws("".join(p.title_parts)), "".join(p.parts)
    return title, "\n".join(ln for ln in (_ws(x) for x in raw.splitlines()) if ln)

def _is_public_ip(ip_str: str) -> bool:
    if "%" in ip_str: return False
    try: ip = ipaddress.ip_address(ip_str)
    except ValueError: return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None and not _is_public_ip(str(mapped)): return False
    return ip.is_global and not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified)

def _validate_url(raw_url: str) -> tuple[urllib.parse.ParseResult, list[tuple[int, str]], int]:
    url = (raw_url or "").strip()
    if not url or any(ord(c) < 32 or ord(c) == 127 for c in url): raise ValueError("URL không hợp lệ.")
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").strip().lower()
    if parsed.scheme not in ("http", "https") or parsed.username or parsed.password:
        raise ValueError("Chỉ cho phép URL http:// hoặc https:// không chứa thông tin đăng nhập.")
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Từ chối địa chỉ nội bộ (SSRF guard).")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if not (1 <= port <= 65535): raise ValueError("Cổng URL không hợp lệ.")
    addrs, seen = [], set()
    for fam, _, _, _, sockaddr in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM):
        ip_str = str(sockaddr[0])
        if not _is_public_ip(ip_str): raise ValueError(f"Chặn địa chỉ IP không công khai ({ip_str}) theo SSRF guard.")
        if ip_str not in seen: seen.add(ip_str); addrs.append((fam, ip_str))
    if not addrs: raise ValueError(f"Không phân giải được {host}.")
    addrs.sort(key=lambda x: 0 if x[0] == socket.AF_INET else 1)
    return parsed, addrs, port

def _safe_fetch_bytes(url: str) -> tuple[str, str, bytes]:
    cur = url.strip()
    for _ in range(MAX_REDIRECTS + 1):
        parsed, addrs, port = _validate_url(cur)
        host, path = parsed.hostname or "", (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        hdrs = {"Host": host if port in (80, 443) else f"{host}:{port}", "User-Agent": DEFAULT_UA, "Accept": "text/html,application/xhtml+xml,text/plain,application/json;q=0.9,*/*;q=0.5", "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7", "Accept-Encoding": "gzip, deflate", "Connection": "close"}
        conn, last_exc = None, None
        for _, ip_str in addrs:
            raw_sock = None
            try:
                raw_sock = socket.create_connection((ip_str, port), FETCH_TIMEOUT_SEC)
                if parsed.scheme == "https":
                    ctx = ssl.create_default_context()
                    conn = http.client.HTTPSConnection(ip_str, port=port, timeout=FETCH_TIMEOUT_SEC, context=ctx)
                    conn.sock = ctx.wrap_socket(raw_sock, server_hostname=host)
                else:
                    conn = http.client.HTTPConnection(ip_str, port=port, timeout=FETCH_TIMEOUT_SEC)
                    conn.sock = raw_sock
                raw_sock = None
                conn.request("GET", path, headers=hdrs)
                resp = conn.getresponse()
                break
            except Exception as exc:
                last_exc = exc
                if raw_sock: raw_sock.close()
                if conn: conn.close(); conn = None
        else:
            raise OSError(f"Không kết nối được tới {host}: {last_exc}")
        try:
            if resp.status in (301, 302, 303, 307, 308):
                loc = resp.getheader("Location")
                if not loc: raise ValueError(f"HTTP {resp.status} thiếu Location.")
                cur = urllib.parse.urljoin(cur, loc.strip()); continue
            if resp.status >= 400: raise ValueError(f"Trang web trả về HTTP {resp.status}.")
            ctype = (resp.getheader("Content-Type") or "text/html").lower()
            if any(ctype.startswith(p) for p in BINARY_PREFIXES): raise ValueError(f"Không hỗ trợ nội dung nhị phân ({ctype.split(';')[0]}).")
            chunks, total = [], 0
            while total < MAX_DOWNLOAD_BYTES and (part := resp.read(min(65536, MAX_DOWNLOAD_BYTES - total))):
                chunks.append(part); total += len(part)
            raw, enc = b"".join(chunks), (resp.getheader("Content-Encoding") or "").strip().lower()
            if enc == "gzip":
                with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz: raw = gz.read(MAX_DECOMPRESSED_BYTES)
            elif enc == "deflate":
                for wb in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
                    try: raw = zlib.decompressobj(wb).decompress(raw, MAX_DECOMPRESSED_BYTES); break
                    except zlib.error: continue
            return cur, ctype, raw
        finally:
            conn.close()
    raise ValueError(f"Quá nhiều chuyển hướng (>{MAX_REDIRECTS}).")

def _search_ddgs(query: str, max_results: int) -> list[dict]:
    if DDGS is None: return []
    client = DDGS()
    if hasattr(client, "__enter__"):
        with client as ctx: rows = list(ctx.text(query, max_results=max_results))
    else: rows = list(client.text(query, max_results=max_results))
    return _norm_sources([(str(r.get("title") or ""), str(r.get("href") or r.get("url") or ""), str(r.get("body") or r.get("snippet") or "")) for r in rows if isinstance(r, dict)], max_results)

def _search_ddg_html(query: str, max_results: int) -> list[dict]:
    data = urllib.parse.urlencode({"q": query}).encode("utf-8")
    for ep in ("https://html.duckduckgo.com/html/", "https://lite.duckduckgo.com/lite/"):
        try:
            req = urllib.request.Request(ep, data=data, method="POST", headers={"User-Agent": DEFAULT_UA, "Content-Type": "application/x-www-form-urlencoded", "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7"})
            with urllib.request.urlopen(req, timeout=10) as resp: html = resp.read(MAX_DOWNLOAD_BYTES).decode("utf-8", errors="replace")
        except Exception: continue
        items: list[tuple[str, str, str]] = []
        if BeautifulSoup is not None:
            soup = BeautifulSoup(html, "html.parser")
            for blk in soup.select(".result"):
                if "result--ad" not in (blk.get("class") or []) and (a := blk.select_one("a.result__a")) and (u := _decode_ddg_url(str(a.get("href") or ""))):
                    sn = blk.select_one(".result__snippet")
                    items.append((a.get_text(" ", strip=True), u, sn.get_text(" ", strip=True) if sn else ""))
            if not items:
                items = [(a.get_text(" ", strip=True), u, "") for a in soup.select("a.result-link") if (u := _decode_ddg_url(str(a.get("href") or "")))]
        else:
            p = _DDGParser(); p.feed(html); p.close(); items = p.results
        if found := _norm_sources(items, max_results): return found
    return []

def _search_wikipedia(query: str, max_results: int) -> list[dict]:
    items: list[tuple[str, str, str]] = []
    for lang in ("vi", "en"):
        if len(items) >= max_results: break
        try:
            qs = urllib.parse.urlencode({"action": "opensearch", "search": query, "limit": max_results, "namespace": 0, "format": "json"})
            with urllib.request.urlopen(urllib.request.Request(f"https://{lang}.wikipedia.org/w/api.php?{qs}", headers={"User-Agent": WIKI_UA}), timeout=8) as r:
                data = json.loads(r.read(512_000).decode("utf-8", errors="replace"))
            if not (isinstance(data, list) and len(data) >= 4): continue
            titles, descs, urls, sn_map = data[1], data[2], data[3], {}
            if titles and not any(str(d or "").strip() for d in descs):
                q2 = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": query, "srlimit": max_results, "format": "json"})
                with urllib.request.urlopen(urllib.request.Request(f"https://{lang}.wikipedia.org/w/api.php?{q2}", headers={"User-Agent": WIKI_UA}), timeout=8) as r2:
                    hits = (json.loads(r2.read(512_000).decode("utf-8", errors="replace")).get("query") or {}).get("search") or []
                sn_map = {str(h.get("title") or ""): re.sub(r"<[^>]+>", "", str(h.get("snippet") or "")) for h in hits}
            for t, d, u in zip(titles, descs, urls):
                items.append((str(t), str(u), str(d or "").strip() or sn_map.get(str(t), f"Bài viết Wikipedia ({lang}) về {t}.")))
        except Exception: continue
    return _norm_sources(items, max_results)

def web_search(query: str, max_results: int = 6) -> dict:
    clean_q = _ws(str(query or ""))
    if not clean_q: return {"ok": False, "summary": "Truy vấn tìm kiếm trống", "sources": [], "output": "Lỗi: truy vấn tìm kiếm trống."}
    try: limit = max(1, min(int(max_results), 10))
    except (TypeError, ValueError): limit = 6
    sources: list[dict] = []
    for fn in (_search_ddgs, _search_ddg_html, _search_wikipedia):
        try:
            if sources := fn(clean_q, limit): break
        except Exception: continue
    if not sources: return {"ok": False, "summary": "Không tìm thấy nguồn phù hợp", "sources": [], "output": f"Không tìm thấy kết quả web cho: {clean_q}"}
    body = "\n\n".join([f'Kết quả tìm kiếm cho "{clean_q}" ({len(sources)} nguồn):'] + [f"[{i}] {s['title']}\nURL: {s['url']}\nTóm tắt: {s['snippet']}" for i, s in enumerate(sources, 1)])
    return {"ok": True, "summary": f"Tìm thấy {len(sources)} nguồn", "sources": sources, "output": body}

def fetch_webpage(url: str, max_chars: int = 8000) -> dict:
    try: cap = max(500, min(int(max_chars), 20000))
    except (TypeError, ValueError): cap = 8000
    try: final_url, ctype, raw_bytes = _safe_fetch_bytes(str(url or ""))
    except Exception as exc: return {"ok": False, "summary": "Không thể đọc trang web", "sources": [], "output": f"Lỗi đọc trang web: {exc}"}
    m = re.search(r"charset=([a-zA-Z0-9._-]+)", ctype)
    try: text_raw = raw_bytes.decode(m.group(1) if m else "utf-8", errors="replace")
    except LookupError: text_raw = raw_bytes.decode("utf-8", errors="replace")
    dom = _domain(final_url)
    title, clean = _extract_text(text_raw) if ("html" in ctype or "<html" in text_raw[:500].lower()) else (dom, text_raw.strip())
    if len(clean) > cap: clean = clean[:cap] + "\n...[đã cắt bớt]"
    src = {"title": title or dom, "url": final_url, "domain": dom, "snippet": _ws(clean)[:280]}
    return {"ok": True, "summary": f"Đã đọc {dom}", "sources": [src], "output": f"Tiêu đề: {src['title']}\nURL: {final_url}\n\n{clean}"}

def _posix_limits() -> None:
    import resource  # type: ignore[import-not-found]
    for rid, cap in ((resource.RLIMIT_CPU, PYTHON_TIMEOUT_SEC), (resource.RLIMIT_AS, 512 * 1024 * 1024), (resource.RLIMIT_FSIZE, 2 * 1024 * 1024)):
        try:
            _, hard = resource.getrlimit(rid)
            eff = cap if hard == resource.RLIM_INFINITY else min(cap, hard)
            resource.setrlimit(rid, (eff, eff))
        except (ValueError, OSError): pass

def run_python(code: str) -> dict:
    src = str(code or "")
    if not src.strip() or len(src.encode("utf-8", errors="ignore")) > MAX_CODE_BYTES:
        return {"ok": False, "summary": "Lỗi Python", "sources": [], "output": "Lỗi: mã Python trống hoặc vượt quá 64 KB."}
    with tempfile.TemporaryDirectory(prefix="luuvan_py_") as tmpdir:
        script = Path(tmpdir) / "snippet.py"; script.write_text(src, encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", ""), "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "TMP": tmpdir, "TEMP": tmpdir, "TMPDIR": tmpdir}
        if os.name == "nt" and os.environ.get("SYSTEMROOT"): env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
        kw: dict = {"cwd": tmpdir, "env": env, "capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "timeout": PYTHON_TIMEOUT_SEC, "stdin": subprocess.DEVNULL}
        if os.name == "posix": kw["preexec_fn"] = _posix_limits
        try: proc = subprocess.run([sys.executable, "-I", str(script)], **kw)
        except subprocess.TimeoutExpired: return {"ok": False, "summary": "Lỗi Python", "sources": [], "output": f"TimeoutError: Mã Python vượt quá giới hạn {PYTHON_TIMEOUT_SEC} giây và đã bị dừng."}
        except Exception as exc: return {"ok": False, "summary": "Lỗi Python", "sources": [], "output": f"Lỗi khởi chạy Python: {exc}"}
        out = ((proc.stdout or "") + (f"\n[stderr]\n{proc.stderr}" if proc.stderr else "")).strip()
        if len(out) > MAX_PYTHON_OUTPUT_CHARS: out = out[:MAX_PYTHON_OUTPUT_CHARS] + "\n...[đã cắt bớt]"
        ok = proc.returncode == 0
        return {"ok": ok, "summary": "Chạy Python thành công" if ok else "Lỗi Python", "sources": [], "output": out or "(Chạy thành công, không có dữ liệu in ra stdout.)"}

def get_current_time(timezone: str = "Asia/Ho_Chi_Minh") -> dict:
    req_tz, tz_obj = (str(timezone or "").strip()) or "Asia/Ho_Chi_Minh", None
    tz_label = req_tz
    if ZoneInfo is not None:
        try: tz_obj = ZoneInfo(req_tz)
        except (ZoneInfoNotFoundError, KeyError, ValueError): tz_obj = None
    if tz_obj is None:
        tz_obj, tz_label = (dt_tz.utc, "UTC") if req_tz.upper() in ("UTC", "ETC/UTC", "GMT") else (dt_tz(timedelta(hours=7)), "Asia/Ho_Chi_Minh (UTC+07:00)")
    now = datetime.now(tz_obj)
    vi_str = f"{VI_DAYS[now.weekday()]}, {now.strftime('%d/%m/%Y %H:%M:%S')} ({tz_label})"
    return {"ok": True, "summary": f"Hiện tại: {vi_str}", "sources": [], "output": f"Thời gian hiện tại: {vi_str}\nISO-8601: {now.isoformat(timespec='seconds')}"}

def _num(val: str, as_int: bool = False) -> int | float | None:
    try: f = float(val.strip()); return int(round(f)) if as_int else round(f, 1)
    except (ValueError, TypeError): return None

def get_gpu_telemetry(bypass_cache: bool = False) -> dict | None:
    global _telemetry_cache
    with _telemetry_lock:
        if not bypass_cache and (time.monotonic() - _telemetry_cache[0]) < TELEMETRY_CACHE_TTL_SEC:
            return dict(_telemetry_cache[1]) if _telemetry_cache[1] is not None else None
    ctx_def = _num(os.environ.get("OLLAMA_CONTEXT_LENGTH", "65536"), True) or 65536
    n_par = _num(os.environ.get("OLLAMA_NUM_PARALLEL", "4"), True) or 4
    res: dict | None = None
    try:
        proc = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu,power.draw", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=2.0, stdin=subprocess.DEVNULL)
        if proc.returncode == 0 and proc.stdout.strip():
            cols = [c.strip() for c in proc.stdout.strip().splitlines()[0].split(",")]
            if len(cols) >= 6:
                ram_used, ram_total, p = None, None, Path("/proc/meminfo")
                if p.is_file():
                    vals = {s[0]: int(s[1]) for ln in p.read_text(encoding="utf-8", errors="ignore").splitlines() if len(s := ln.split()) >= 2 and s[0] in ("MemTotal:", "MemAvailable:")}
                    if "MemTotal:" in vals and "MemAvailable:" in vals:
                        ram_used, ram_total = round(max(0, vals["MemTotal:"] - vals["MemAvailable:"]) / 1_048_576, 1), round(vals["MemTotal:"] / 1_048_576, 1)
                res = {"name": cols[0], "vram_used_mb": _num(cols[1], True), "vram_total_mb": _num(cols[2], True), "gpu_util_pct": _num(cols[3], True), "temp_c": _num(cols[4], True), "power_w": _num(cols[5]), "ram_used_gb": ram_used, "ram_total_gb": ram_total, "ctx_default": ctx_def, "num_parallel": n_par}
    except Exception: res = None
    with _telemetry_lock: _telemetry_cache = (time.monotonic(), res)
    return dict(res) if res is not None else None

_DISPATCH = {
    "web_search": lambda a: web_search(a.get("query", ""), a.get("max_results", 6)),
    "fetch_webpage": lambda a: fetch_webpage(a.get("url", ""), a.get("max_chars", 8000)),
    "run_python": lambda a: run_python(a.get("code", "")),
    "get_current_time": lambda a: get_current_time(a.get("timezone", "Asia/Ho_Chi_Minh")),
}

def execute_tool(name: str, args: dict | None, context: dict | None = None) -> dict:
    t0 = time.monotonic()
    clean_name = str(name or "").strip()
    clean_args = args if isinstance(args, dict) else {}
    ctx = context if isinstance(context, dict) else {}
    ws_id = ide_engine.validate_ws_id(ctx.get("workspace_id"))
    raw_sid = ctx.get("session_id")
    try:
        session_id = context_engine.validate_session_id(raw_sid) if raw_sid is not None else "default"
    except ValueError:
        session_id = "default"
    res: dict | None = None
    try:
        if clean_name in _DISPATCH:
            res = dict(_DISPATCH[clean_name](clean_args))
        else:
            res = agent_tools.dispatch_extended(clean_name, clean_args, ws_id, session_id=session_id)
    except Exception as exc:
        res = {"ok": False, "summary": f"Lỗi thực thi {clean_name}", "sources": [], "output": f"Lỗi nội bộ khi chạy {clean_name}: {exc}"}
    if res is None:
        return {"ok": False, "summary": f"Công cụ không tồn tại: {name}", "sources": [], "output": f"Lỗi: không hỗ trợ công cụ '{name}'.", "duration_ms": 0}
    res["duration_ms"] = int((time.monotonic() - t0) * 1000)
    for k, v in (("ok", False), ("summary", ""), ("sources", []), ("output", "")):
        res.setdefault(k, v)
    return res
