"""Standalone self-hosted server for Roloc AI (3D Web Chat + OpenAI /v1 API)."""

from __future__ import annotations

import argparse
from collections import defaultdict, deque
import hashlib
import hmac
import http.client
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import secrets
import signal
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import api_gateway
import api_keys_engine
import context_engine
import dot_engine
import engine_manager
import harness_engine
import ide_engine
import multi_agent_engine
import shield_bridge
import skills_engine
import studio_routes
import tools_engine
from tools_engine import (
    MUTATING_TOOLS,
    VALID_TOOL_IDS,
    build_tool_system_prompt,
    execute_tool,
    expand_tools_enabled,
    get_available_tools_meta,
    get_gpu_telemetry,
    get_tools_for_ollama,
)

APP_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = APP_DIR / "public"
MAX_BODY_BYTES = 4 * 1024 * 1024
MAX_AUTH_BODY_BYTES = 16 * 1024
MAX_CHAT_BODY_BYTES = 16 * 1024 * 1024
MAX_UPLOAD_BODY_BYTES = 20 * 1024 * 1024
COOKIE_NAME = "luuvan_session"
COOKIE_TTL_SEC = 7 * 24 * 3600
DEFAULT_MODEL = (
    os.environ.get("LUUVAN_QWEN_MODEL", "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q8_K_XL").strip()
    or "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q8_K_XL"
)
DEFAULT_NUM_CTX = 65536
MIN_NUM_CTX = 2048
MAX_NUM_CTX = 131072
MAX_TOOL_ROUNDS = 12


class _UpstreamError(Exception):
    """Error opening upstream Ollama HTTP stream."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class LoginRateLimiter:
    """Sliding-window rate limiter against login brute-force attempts."""

    def __init__(self, max_failures: int = 10, window_sec: int = 300) -> None:
        self.max_failures = max_failures
        self.window_sec = window_sec
        self._lock = threading.Lock()
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _prune_locked(self, ip: str, now: float) -> deque[float]:
        q = self._failures[ip]
        cutoff = now - self.window_sec
        while q and q[0] < cutoff:
            q.popleft()
        return q

    def is_blocked(self, ip: str) -> bool:
        """Return True when IP exceeded failed attempts within window."""
        now = time.monotonic()
        with self._lock:
            q = self._prune_locked(ip, now)
            return len(q) >= self.max_failures

    def record_failure(self, ip: str) -> None:
        """Record a failed login attempt for IP."""
        now = time.monotonic()
        with self._lock:
            q = self._prune_locked(ip, now)
            q.append(now)

    def clear(self, ip: str) -> None:
        """Clear failure history after a successful login."""
        with self._lock:
            self._failures.pop(ip, None)


def fetch_ollama_json(host: str, port: int, path: str, timeout: float = 4.0) -> dict:
    """GET JSON from local Ollama backend."""
    url = f"http://{host}:{port}{path}"
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def normalize_ollama_messages(raw_messages: object) -> list[dict]:
    """Validate and sanitize chat messages for Ollama /api/chat."""
    if not isinstance(raw_messages, list):
        return []
    out: list[dict] = []
    for item in raw_messages:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "")
        if role not in ("system", "user", "assistant"):
            continue
        entry: dict = {"role": role, "content": str(item.get("content") or "")}
        images = item.get("images")
        if isinstance(images, list) and images:
            norm_imgs: list[str] = []
            for img in images[:4]:
                if not isinstance(img, str):
                    continue
                b64 = img.split(",", 1)[1] if img.startswith("data:") and "," in img else img
                if b64:
                    norm_imgs.append(b64)
            if norm_imgs:
                entry["images"] = norm_imgs
        out.append(entry)
    return out


def normalize_chat_options(raw_options: object) -> dict:
    """Copy chat options and enforce default/clamped num_ctx (2048..131072, default 65536)."""
    opts = dict(raw_options) if isinstance(raw_options, dict) else {}
    raw_ctx = opts.get("num_ctx")
    try:
        ctx_val = int(raw_ctx) if raw_ctx is not None else DEFAULT_NUM_CTX
    except (TypeError, ValueError):
        ctx_val = DEFAULT_NUM_CTX
    opts["num_ctx"] = max(MIN_NUM_CTX, min(ctx_val, MAX_NUM_CTX))
    return opts


def normalize_tools_enabled(raw_tools: object) -> list[str]:
    """Expand tool group IDs and deduplicate valid tool IDs preserving order."""
    return expand_tools_enabled(raw_tools)


inject_tool_system_prompt = tools_engine.inject_tool_system_prompt


def extract_tool_calls(msg: dict, round_idx: int, start_idx: int) -> list[dict]:
    """Parse Ollama streaming message.tool_calls (supporting dict or JSON-str arguments)."""
    raw_calls = msg.get("tool_calls")
    if not isinstance(raw_calls, list) or not raw_calls:
        return []
    out: list[dict] = []
    for tc in raw_calls:
        if not isinstance(tc, dict):
            continue
        fn = tc.get("function")
        if not isinstance(fn, dict):
            continue
        fn_name = str(fn.get("name") or "").strip()
        if not fn_name:
            continue
        raw_args = fn.get("arguments")
        fn_args: dict = {}
        if isinstance(raw_args, dict):
            fn_args = dict(raw_args)
        elif isinstance(raw_args, str) and raw_args.strip():
            try:
                parsed = json.loads(raw_args)
                if isinstance(parsed, dict):
                    fn_args = parsed
            except json.JSONDecodeError:
                fn_args = {}
        call_id = str(tc.get("id") or f"call_{round_idx}_{start_idx + len(out)}")
        out.append({"call_id": call_id, "name": fn_name, "args": fn_args})
    return out


class LuuVanHandler(BaseHTTPRequestHandler):
    """HTTP handler serving Roloc AI UI, auth, Web Chat SSE, and OpenAI /v1 API."""

    api_key: str
    cookie_secret: bytes
    ollama_host: str
    ollama_port: int
    gpu_label: str
    default_model: str = DEFAULT_MODEL
    preview_unlocked: bool
    rate_limiter: LoginRateLimiter

    def log_message(self, format: str, *args) -> None:
        return

    def _client_ip(self) -> str:
        cf_ip = self.headers.get("CF-Connecting-IP")
        if cf_ip:
            return cf_ip.strip()
        xff = self.headers.get("X-Forwarded-For")
        if xff:
            return xff.split(",")[0].strip()
        return self.client_address[0]

    def _send_security_headers(self, is_v1: bool = False) -> None:
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        if not is_v1:
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; "
                "style-src 'self' https://fonts.googleapis.com; "
                "font-src 'self' https://fonts.gstatic.com; "
                "img-src 'self' data: blob:; "
                "connect-src 'self'; "
                "script-src 'self'; "
                "frame-src blob: data: 'self'; "
                "frame-ancestors 'none'; "
                "base-uri 'self'",
            )
        else:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header(
                "Access-Control-Allow-Headers",
                "Authorization, Content-Type, X-API-Key, x-api-key, x-goog-api-key, anthropic-version, anthropic-beta, openai-beta",
            )
            self.send_header(
                "Access-Control-Expose-Headers",
                "X-Request-Id, X-LuuVan-Model, X-LuuVan-Key-Id, X-LuuVan-Effort-Mode, X-LuuVan-Tool-Rounds, Retry-After",
            )
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _send_json(
        self, status: int, payload: object, is_v1: bool = False, extra_headers: dict | None = None
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers(is_v1=is_v1)
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def finish(self) -> None:
        try:
            super().finish()
        finally:
            unread = getattr(self, "_oversized_unread", 0)
            if unread <= 0 and not getattr(self, "_body_consumed", False):
                hdr_cl = self.headers.get("Content-Length") if getattr(self, "headers", None) else None
                if hdr_cl and hdr_cl.isdigit():
                    cl_val = int(hdr_cl)
                    if 0 < cl_val <= 65536:
                        unread = cl_val
            if unread > 0:
                self._oversized_unread = 0
                try:
                    self.connection.shutdown(socket.SHUT_WR)
                    self.connection.settimeout(0.15)
                    remaining = min(unread, 8 * 1024 * 1024)
                    while remaining > 0:
                        chunk = self.connection.recv(min(65536, remaining))
                        if not chunk:
                            break
                        remaining -= len(chunk)
                except OSError:
                    pass

    def _read_chunked_body(self, max_bytes: int) -> bytes:
        chunks: list[bytes] = []
        total = 0
        while True:
            line = self.rfile.readline(256)
            if not line:
                raise ValueError("Truncated chunked request body")
            size_hex = line.split(b";", 1)[0].strip()
            try:
                chunk_size = int(size_hex, 16)
            except ValueError as exc:
                raise ValueError("Invalid chunk size") from exc
            if chunk_size < 0:
                raise ValueError("Invalid chunk size")
            if chunk_size == 0:
                while True:
                    trailer = self.rfile.readline(4096)
                    if not trailer or trailer in (b"\r\n", b"\n"):
                        break
                break
            total += chunk_size
            if total > max_bytes:
                limit_mb = max(1, max_bytes // (1024 * 1024))
                raise ValueError(f"Request body exceeds {limit_mb} MB limit")
            data = self.rfile.read(chunk_size)
            if len(data) != chunk_size:
                raise ValueError("Truncated chunk payload")
            chunks.append(data)
            eol = self.rfile.readline(4)
            if eol not in (b"\r\n", b"\n"):
                raise ValueError("Malformed chunk terminator")
        return b"".join(chunks)

    def _read_json_body(self, max_bytes: int = MAX_BODY_BYTES) -> dict:
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        self._body_consumed = True
        if "chunked" in te:
            raw = self._read_chunked_body(max_bytes)
        else:
            hdr = self.headers.get("Content-Length")
            if not hdr:
                return {}
            try:
                length = int(hdr)
            except ValueError as exc:
                raise ValueError("Invalid Content-Length") from exc
            if length < 0 or length > max_bytes:
                self.close_connection = True
                if length > 0:
                    self._oversized_unread = length
                limit_label = (
                    f"{max_bytes // (1024 * 1024)} MB"
                    if max_bytes >= 1024 * 1024
                    else f"{max_bytes} bytes"
                )
                raise ValueError(f"Request body exceeds {limit_label} limit")
            raw = self.rfile.read(length)
        if not raw:
            return {}
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("JSON object expected")
        return parsed

    def _sign_session(self, expires_at: int) -> str:
        msg = str(expires_at).encode("ascii")
        sig = hmac.new(self.cookie_secret, msg, hashlib.sha256).hexdigest()
        return f"{expires_at}.{sig}"

    def _verify_session_token(self, token: str) -> bool:
        if "." not in token:
            return False
        exp_str, sig = token.split(".", 1)
        if not exp_str.isdigit():
            return False
        exp = int(exp_str)
        if exp <= int(time.time()):
            return False
        expected = hmac.new(
            self.cookie_secret, exp_str.encode("ascii"), hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(sig, expected)

    def _extract_bearer_or_key(self, raw_query: str = "", allow_query_key: bool = False) -> str:
        auth = self.headers.get("Authorization") or ""
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        xkey = (self.headers.get("X-API-Key") or "").strip()
        if xkey:
            return xkey
        gkey = (self.headers.get("x-goog-api-key") or "").strip()
        if gkey:
            return gkey
        if allow_query_key and raw_query:
            q_vals = urllib.parse.parse_qs(raw_query).get("key")
            if q_vals and q_vals[0].strip():
                return q_vals[0].strip()
        return ""

    def _has_valid_api_key(self) -> bool:
        if self.preview_unlocked:
            return True
        candidate = self._extract_bearer_or_key()
        if not candidate:
            return False
        return hmac.compare_digest(candidate, self.api_key)

    def _authenticate_v1_request(self, path: str, raw_query: str = "") -> dict | None:
        proto = "gemini" if path.startswith("/v1beta/") else ("anthropic" if path.startswith("/v1/messages") else "openai")
        if self.preview_unlocked:
            return {
                "id": "master",
                "name": "Master Key",
                "is_master": True,
                "rpm_limit": 0,
                "allow_agentic_tools": True,
            }
        cand = self._extract_bearer_or_key(raw_query, allow_query_key=path.startswith("/v1beta/"))
        key_info = api_keys_engine.authenticate_key(cand, self.api_key)
        if key_info is None:
            err_type = "authentication_error" if proto == "anthropic" else "invalid_api_key"
            api_gateway.send_protocol_error(self, proto, 401, "Invalid or missing API key", err_type)
            return None
        allowed, retry_after = api_keys_engine.check_rate_limit(key_info)
        if not allowed:
            api_gateway.send_protocol_error(
                self,
                proto,
                429,
                f"Rate limit exceeded ({key_info['rpm_limit']} req/min). Retry in {retry_after}s.",
                "rate_limit_error",
                extra_headers={"Retry-After": str(retry_after)},
            )
            return None
        return key_info

    def _has_valid_web_auth(self) -> bool:
        if self.preview_unlocked or self._has_valid_api_key():
            return True
        raw_cookie = self.headers.get("Cookie")
        if not raw_cookie:
            return False
        cookie = SimpleCookie()
        try:
            cookie.load(raw_cookie)
        except Exception:
            return False
        morsel = cookie.get(COOKIE_NAME)
        if morsel is None:
            return False
        return self._verify_session_token(morsel.value)

    def _serve_static(self, rel_path: str) -> None:
        raw = urllib.parse.unquote(rel_path or "")
        if "\\" in raw or "\x00" in raw:
            self._send_json(404, {"error": "Not found"})
            return
        clean = "index.html" if raw in ("", "/") else raw.lstrip("/")
        clean_parts = Path(clean).parts
        if not clean_parts or any(part.startswith(".") or part == ".." for part in clean_parts):
            self._send_json(404, {"error": "Not found"})
            return
        pub_root = PUBLIC_DIR.resolve()
        target = (pub_root / clean).resolve()
        if not target.is_relative_to(pub_root) or not target.is_file():
            self._send_json(404, {"error": "Not found"})
            return
        ext = target.suffix.lower()
        mime_map = {
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".mjs": "application/javascript; charset=utf-8",
            ".html": "text/html; charset=utf-8",
            ".htm": "text/html; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".map": "application/json; charset=utf-8",
            ".svg": "image/svg+xml",
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".woff2": "font/woff2",
            ".woff": "font/woff",
            ".ico": "image/x-icon",
        }
        ctype = mime_map.get(ext) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self._send_security_headers(is_v1=False)
        self.end_headers()
        self.wfile.write(data)

    def _is_https_request(self) -> bool:
        proto = (self.headers.get("X-Forwarded-Proto") or "").lower()
        cf_vis = (self.headers.get("CF-Visitor") or "").lower()
        return proto == "https" or '"scheme":"https"' in cf_vis

    def do_OPTIONS(self) -> None:
        path = self.path.split("?", 1)[0]
        if path.startswith(("/v1/", "/v1beta/")):
            self.send_response(204)
            self._send_security_headers(is_v1=True)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(204)
        self._send_security_headers(is_v1=False)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        if "?" in self.path:
            path, raw_query = self.path.split("?", 1)
        else:
            path, raw_query = self.path, ""

        if path == "/api/auth/me":
            ds_healthy = engine_manager.is_deepseek_healthy(timeout=0.6)
            st_engine = str(engine_manager.read_engine_state(DEFAULT_MODEL).get("engine") or "").strip().lower()
            use_ds_default = ds_healthy or (
                engine_manager.is_deepseek_available()
                and (
                    engine_manager.is_deepseek_locked()
                    or st_engine == "deepseek"
                )
            )
            self._send_json(
                200,
                {
                    "authenticated": self._has_valid_web_auth(),
                    "brand": "Roloc AI",
                    "host_mode": "Self-Hosted Local GPU",
                    "gpu_label": self.gpu_label,
                    "default_model": engine_manager.DEEPSEEK_MODEL_ID if use_ds_default else DEFAULT_MODEL,
                },
            )
            return

        if path == "/api/health":
            if not self._has_valid_web_auth():
                self._send_json(401, {"error": "Unauthorized"})
                return
            self._handle_health()
            return

        if path == "/api/telemetry":
            if not self._has_valid_web_auth():
                self._send_json(401, {"error": "Unauthorized"})
                return
            self._send_json(200, {"ok": True, "gpu_telemetry": get_gpu_telemetry()})
            return

        if (
            path in ("/api/skills", "/api/harness", "/api/engine/status", "/api/keys", "/api/shield")
            or path.startswith(
                ("/api/workspace", "/api/browser", "/api/memory", "/api/dot", "/api/skills/", "/api/session/", "/api/harness/", "/api/engine/", "/api/shield/")
            )
        ):
            if not self._has_valid_web_auth():
                self._send_json(401, {"error": "Unauthorized"})
                return
            if shield_bridge.handle_shield_api_get(self, path, raw_query):
                return
            if studio_routes.handle_studio_get(self, path, raw_query):
                return
            self._send_json(404, {"error": "Not found"})
            return

        if path.startswith(("/v1/", "/v1beta/")):
            key_info = self._authenticate_v1_request(path, raw_query)
            if key_info is None:
                return
            api_gateway.handle_api_get(self, path, raw_query, key_info)
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        if "?" in self.path:
            path, raw_query = self.path.split("?", 1)
        else:
            path, raw_query = self.path, ""

        if path == "/api/auth/login":
            ip = self._client_ip()
            if self.rate_limiter.is_blocked(ip):
                self._send_json(
                    429,
                    {"error": "Quá nhiều lần nhập sai mã, vui lòng đợi vài phút rồi thử lại."},
                )
                return
            try:
                body = self._read_json_body(MAX_AUTH_BODY_BYTES)
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json(400, {"error": str(exc)})
                return
            candidate = str(body.get("key") or "").strip()
            if not candidate or not hmac.compare_digest(candidate, self.api_key):
                self.rate_limiter.record_failure(ip)
                self._send_json(401, {"error": "Mã truy cập chưa đúng."})
                return
            self.rate_limiter.clear(ip)
            exp = int(time.time()) + COOKIE_TTL_SEC
            token = self._sign_session(exp)
            secure_attr = "; Secure" if self._is_https_request() else ""
            cookie_val = (
                f"{COOKIE_NAME}={token}; HttpOnly; SameSite=Lax; Path=/; "
                f"Max-Age={COOKIE_TTL_SEC}{secure_attr}"
            )
            self._send_json(
                200,
                {"authenticated": True, "brand": "Roloc AI"},
                extra_headers={"Set-Cookie": cookie_val},
            )
            return

        if path == "/api/auth/logout":
            secure_attr = "; Secure" if self._is_https_request() else ""
            cookie_val = (
                f"{COOKIE_NAME}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0{secure_attr}"
            )
            self._send_json(
                200,
                {"authenticated": False},
                extra_headers={"Set-Cookie": cookie_val},
            )
            return

        if path == "/api/chat/stream":
            if not self._has_valid_web_auth():
                self._send_json(401, {"error": "Phiên đăng nhập hết hạn, hãy mở khóa lại."})
                return
            self._handle_web_stream()
            return

        if (
            path == "/api/keys"
            or path.startswith(
                ("/api/workspace", "/api/browser", "/api/memory", "/api/dot", "/api/approvals", "/api/skills/", "/api/session/", "/api/engine/", "/api/harness/", "/api/shield/")
            )
        ):
            if not self._has_valid_web_auth():
                self._send_json(401, {"error": "Unauthorized"})
                return
            if shield_bridge.handle_shield_api_post(self, path):
                return
            if studio_routes.handle_studio_post(self, path):
                return
            self._send_json(404, {"error": "Not found"})
            return

        if path.startswith(("/v1/", "/v1beta/")):
            key_info = self._authenticate_v1_request(path, raw_query)
            if key_info is None:
                return
            api_gateway.handle_api_post(self, path, raw_query, key_info, MAX_CHAT_BODY_BYTES)
            return

        self._send_json(404, {"error": "Not found"})

    def do_PUT(self) -> None:
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/dot"):
            if not self._has_valid_web_auth():
                self._send_json(401, {"error": "Unauthorized"})
                return
            if studio_routes.handle_studio_put(self, path):
                return
        self._send_json(404, {"error": "Not found"})

    def do_DELETE(self) -> None:
        path, raw_query = self.path.split("?", 1) if "?" in self.path else (self.path, "")
        if path.startswith(("/api/workspace", "/api/memory", "/api/dot", "/api/skills/", "/api/session/", "/api/harness/", "/api/keys/", "/api/shield/")):
            if not self._has_valid_web_auth():
                self._send_json(401, {"error": "Unauthorized"})
                return
            if shield_bridge.handle_shield_api_delete(self, path, raw_query):
                return
            if studio_routes.handle_studio_delete(self, path, raw_query):
                return
        self._send_json(404, {"error": "Not found"})

    def _handle_health(self) -> None:
        telemetry = get_gpu_telemetry()
        tools_meta = get_available_tools_meta()
        engine_status = engine_manager.get_engine_status(self.ollama_host, self.ollama_port, DEFAULT_MODEL)
        harness_state = harness_engine.get_harness_state()
        ds_virtual = engine_manager.get_virtual_deepseek_model()
        ds_locked = bool(engine_status.get("deepseek_locked"))
        active_default = (
            engine_manager.DEEPSEEK_MODEL_ID
            if (ds_locked or engine_status.get("active_engine") == "deepseek")
            else DEFAULT_MODEL
        )
        try:
            tags = fetch_ollama_json(self.ollama_host, self.ollama_port, "/api/tags")
            ps = fetch_ollama_json(self.ollama_host, self.ollama_port, "/api/ps")
            if ds_locked:
                models = [ds_virtual] if ds_virtual else []
            else:
                models = list(tags.get("models") or [])
                if ds_virtual and not any(engine_manager.is_deepseek_model(m.get("name")) for m in models):
                    models.append(ds_virtual)
            running = list(ps.get("models") or [])
            if engine_status.get("deepseek_healthy"):
                running.insert(
                    0,
                    {
                        "name": engine_manager.DEEPSEEK_MODEL_ID,
                        "model": engine_manager.DEEPSEEK_MODEL_ID,
                        "size": 222_880_000_000,
                        "size_vram": int((engine_status.get("vram_used_mb") or 68320) * 1024 * 1024),
                        "context_length": int(engine_manager.DEEPSEEK_CTX),
                        "runner": "llama.cpp",
                    },
                )
            self._send_json(
                200,
                {
                    "ok": True,
                    "brand": "Roloc AI",
                    "host_mode": "Self-Hosted Local GPU",
                    "gpu_label": self.gpu_label,
                    "default_model": active_default,
                    "models": models,
                    "running_models": running,
                    "gpu_telemetry": telemetry,
                    "available_tools": tools_meta,
                    "engine_status": engine_status,
                    "harness_stats": harness_state["stats"],
                    "harness_config": harness_state["config"],
                    "error": None,
                },
            )
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            fallback_models = [ds_virtual] if (ds_virtual and engine_status.get("deepseek_healthy")) else []
            self._send_json(
                200,
                {
                    "ok": bool(engine_status.get("deepseek_healthy")),
                    "brand": "Roloc AI",
                    "host_mode": "Self-Hosted Local GPU",
                    "gpu_label": self.gpu_label,
                    "default_model": active_default,
                    "models": fallback_models,
                    "running_models": [],
                    "gpu_telemetry": telemetry,
                    "available_tools": tools_meta,
                    "engine_status": engine_status,
                    "harness_stats": harness_state["stats"],
                    "harness_config": harness_state["config"],
                    "error": None if engine_status.get("deepseek_healthy") else str(exc),
                },
            )

    def _open_ollama_post(
        self, upstream_path: str, payload: dict, allow_think_fallback: bool = False
    ) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse]:
        encoded = json.dumps(payload).encode("utf-8")
        for attempt in range(2):
            conn = http.client.HTTPConnection(
                self.ollama_host, self.ollama_port, timeout=300
            )
            try:
                conn.request(
                    "POST",
                    upstream_path,
                    body=encoded,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                if (
                    allow_think_fallback
                    and resp.status == 400
                    and "think" in payload
                    and attempt == 0
                ):
                    err_body = resp.read().decode("utf-8", errors="replace")
                    conn.close()
                    if "think" in err_body.lower():
                        payload = dict(payload)
                        payload.pop("think", None)
                        encoded = json.dumps(payload).encode("utf-8")
                        continue
                    raise _UpstreamError(400, err_body or "Bad request from Ollama")
                if resp.status >= 400:
                    err_body = resp.read().decode("utf-8", errors="replace")
                    conn.close()
                    raise _UpstreamError(
                        resp.status, err_body or f"Ollama HTTP {resp.status}"
                    )
                return conn, resp
            except _UpstreamError:
                raise
            except (OSError, http.client.HTTPException) as exc:
                conn.close()
                raise _UpstreamError(502, f"Ollama unreachable: {exc}") from exc
        raise _UpstreamError(502, "Failed to reach Ollama")

    def _open_ollama_chat_stream(
        self, payload: dict
    ) -> tuple[http.client.HTTPConnection, http.client.HTTPResponse, bool]:
        """Open /api/chat stream with automatic HTTP 400 fallback for unsupported tools/think."""
        cur_payload = dict(payload)
        tools_unsupported = False
        for _ in range(3):
            encoded = json.dumps(cur_payload).encode("utf-8")
            conn = http.client.HTTPConnection(
                self.ollama_host, self.ollama_port, timeout=300
            )
            try:
                conn.request(
                    "POST",
                    "/api/chat",
                    body=encoded,
                    headers={"Content-Type": "application/json"},
                )
                resp = conn.getresponse()
                if resp.status == 400:
                    err_body = resp.read().decode("utf-8", errors="replace")
                    conn.close()
                    err_low = err_body.lower()
                    if "tools" in cur_payload and ("tool" in err_low or "does not support" in err_low):
                        cur_payload = dict(cur_payload)
                        cur_payload.pop("tools", None)
                        tools_unsupported = True
                        continue
                    if "think" in cur_payload and "think" in err_low:
                        cur_payload = dict(cur_payload)
                        cur_payload.pop("think", None)
                        continue
                    raise _UpstreamError(400, err_body or "Bad request from Ollama")
                if resp.status >= 400:
                    err_body = resp.read().decode("utf-8", errors="replace")
                    conn.close()
                    raise _UpstreamError(
                        resp.status, err_body or f"Ollama HTTP {resp.status}"
                    )
                return conn, resp, tools_unsupported
            except _UpstreamError:
                raise
            except (OSError, http.client.HTTPException) as exc:
                conn.close()
                raise _UpstreamError(502, f"Ollama unreachable: {exc}") from exc
        raise _UpstreamError(502, "Failed to reach Ollama")

    def _write_sse(self, obj: dict) -> None:
        lock = getattr(self, "_sse_lock", None)
        line = f"data: {json.dumps(obj, ensure_ascii=False)}\n\n".encode("utf-8")
        if lock is not None:
            with lock:
                self.wfile.write(line)
                self.wfile.flush()
        else:
            self.wfile.write(line)
            self.wfile.flush()

    def _begin_sse(self) -> None:
        if not hasattr(self, "_sse_lock"):
            self._sse_lock = threading.Lock()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self._send_security_headers(is_v1=False)
        self.end_headers()

    def _execute_tool_with_hooks(
        self,
        fn_name: str,
        fn_args: dict,
        enabled_tool_set: set[str],
        autonomy_mode: str,
        workspace_id: str,
        session_id: str,
        hook_tracker: harness_engine.TurnHookTracker,
    ) -> dict:
        tool_ctx = {"workspace_id": workspace_id, "session_id": session_id}
        if fn_name not in enabled_tool_set:
            res = {
                "ok": False,
                "duration_ms": 0,
                "summary": f"Công cụ '{fn_name}' chưa được bật",
                "sources": [],
                "output": f"Lỗi: công cụ '{fn_name}' không được kích hoạt.",
            }
        elif autonomy_mode == "safe" and fn_name in MUTATING_TOOLS:
            aid, apr_ev = dot_engine.get_approvals().create_request(fn_name, fn_args)
            self._write_sse(
                {
                    "type": "approval_required",
                    "approval_id": aid,
                    "tool": fn_name,
                    "args": fn_args,
                }
            )
            approved = dot_engine.get_approvals().wait_decision(aid, apr_ev, timeout_sec=120.0)
            if not approved:
                res = {
                    "ok": False,
                    "duration_ms": 0,
                    "summary": f"Đã từ chối thao tác '{fn_name}'",
                    "sources": [],
                    "output": f"Người dùng từ chối hoặc hết hạn xác nhận thao tác '{fn_name}' ở chế độ Hỏi duyệt.",
                }
            else:
                res = execute_tool(fn_name, fn_args, context=tool_ctx)
        else:
            res = execute_tool(fn_name, fn_args, context=tool_ctx)

        return harness_engine.run_post_tool_hooks(hook_tracker, fn_name, fn_args, res, workspace_id)

    def _emit_tool_side_events(
        self,
        call_id: str,
        fn_name: str,
        fn_args: dict,
        res: dict,
        session_id: str,
    ) -> None:
        self._write_sse(
            {
                "type": "tool_result",
                "call_id": call_id,
                "tool": fn_name,
                "ok": bool(res.get("ok")),
                "duration_ms": int(res.get("duration_ms", 0)),
                "summary": str(res.get("summary") or ""),
                "sources": res.get("sources") or [],
                "hook_events": res.get("hook_events") or [],
                "output": str(res.get("output") or "")[:2500],
            }
        )
        if res.get("workspace_event"):
            self._write_sse({"type": "workspace_update", **res["workspace_event"]})
        if res.get("ok") and fn_name in (
            "ide_write_file",
            "ide_edit_file",
            "ide_multi_edit",
            "office_create_docx",
            "office_create_xlsx",
            "office_create_pdf",
            "office_create_slides",
            "ws_rename",
            "ws_compress",
            "ws_extract",
            "ide_delete_file",
            "browser_save_pdf",
        ):
            ws_ev = res.get("workspace_event") or {}
            ev_path = (
                ws_ev.get("active_file")
                or (res.get("browser_event") or {}).get("workspace_path")
                or (fn_args.get("output_path") if fn_name == "ws_compress" else None)
                or (fn_args.get("new_path") if fn_name == "ws_rename" else None)
                or (fn_args.get("archive_path") if fn_name == "ws_extract" else None)
                or (fn_args.get("path") if fn_name in ("ide_write_file", "ide_edit_file", "ide_delete_file") else None)
            )
            if ev_path:
                context_engine.record_touched_file(session_id, str(ev_path))
        if res.get("file_event"):
            self._write_sse({"type": "file_attachment", **res["file_event"]})
        if res.get("browser_event"):
            self._write_sse({"type": "browser_frame", "state": res["browser_event"]})
        if res.get("plan_event"):
            self._write_sse({"type": "plan_update", **res["plan_event"]})
        if res.get("session_event"):
            self._write_sse({"type": "session_pinned", **res["session_event"], "state": res["session_event"]})

    def _call_model_once(
        self,
        model: str,
        messages: list[dict],
        max_tokens: int = 600,
        think: bool = False,
    ) -> str:
        if engine_manager.is_deepseek_model(model):
            return engine_manager.call_deepseek_once(
                messages,
                options={"temperature": 0.4, "num_predict": max_tokens},
                think_flag=think,
                timeout=180.0,
            )
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "think": think,
            "options": {"num_ctx": DEFAULT_NUM_CTX, "temperature": 0.4, "num_predict": max_tokens},
        }
        conn, resp = self._open_ollama_post("/api/chat", payload, allow_think_fallback=True)
        try:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return str((data.get("message") or {}).get("content") or "")
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _run_agent_rollout(
        self,
        *,
        model: str,
        base_messages: list[dict],
        options: dict,
        think_flag: bool | None,
        max_rounds: int,
        ollama_tools: list[dict],
        enabled_tool_set: set[str],
        autonomy_mode: str,
        workspace_id: str,
        session_id: str,
        stream_to_client: bool = True,
        extra_system_patch: str = "",
        preamble_fn=None,
        emit_sse_events: bool = True,
        on_text_delta=None,
    ) -> dict:
        use_deepseek = engine_manager.is_deepseek_model(model)
        working = [dict(m) for m in base_messages]
        if extra_system_patch.strip():
            patch_msg = {"role": "system", "content": extra_system_patch.strip()}
            if working and working[0].get("role") == "system":
                working.insert(1, patch_msg)
            else:
                working.insert(0, patch_msg)

        hook_tracker = harness_engine.TurnHookTracker()
        active_tools = list(ollama_tools)
        final_content = ""
        final_thinking = ""
        last_done_chunk: dict = {}
        rounds_used = 0
        prompt_tokens_total = 0
        preamble_sent = False
        plan_touched = False

        for round_idx in range(max_rounds + 1):
            rounds_used = round_idx
            round_content_parts: list[str] = []
            round_thinking_parts: list[str] = []
            round_tool_calls: list[dict] = []
            try:
                working = shield_bridge.shield_pack_round(
                    session_id or "web_agent",
                    working,
                    active_tools if round_idx < max_rounds else None,
                    model,
                    use_ds=use_deepseek,
                    explicit_ctx=options.get("num_ctx"),
                ).messages
            except Exception:
                pass

            if use_deepseek:
                if not preamble_sent and callable(preamble_fn):
                    preamble_fn(False)
                    preamble_sent = True

                def _on_ds_delta(cd: str, td: str) -> None:
                    if callable(on_text_delta) and (cd or td):
                        on_text_delta(cd, td)
                    if stream_to_client and (cd or td):
                        self._write_sse(
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": cd,
                                    "thinking": td,
                                },
                                "done": False,
                            }
                        )

                try:
                    ds_res = engine_manager.stream_deepseek_chat(
                        working,
                        tools=(active_tools if (active_tools and round_idx < max_rounds) else None),
                        options=options,
                        think_flag=think_flag,
                        on_delta=_on_ds_delta,
                        timeout=300.0,
                    )
                except engine_manager.DeepSeekUpstreamError as exc:
                    raise _UpstreamError(exc.status, exc.message) from exc

                final_content = str(ds_res.get("content") or "")
                final_thinking = str(ds_res.get("thinking") or "")
                round_content_parts.append(final_content)
                round_tool_calls = ds_res.get("tool_calls") or []
                prompt_tokens_total += int(ds_res.get("prompt_tokens") or 0)
                last_done_chunk = {
                    "eval_count": int(ds_res.get("eval_count") or 0),
                    "eval_duration": int(ds_res.get("eval_duration") or 0),
                }
            else:
                round_payload: dict = {
                    "model": model,
                    "messages": working,
                    "stream": True,
                    "options": options,
                }
                if think_flag is not None:
                    round_payload["think"] = think_flag
                if active_tools and round_idx < max_rounds:
                    round_payload["tools"] = active_tools

                http_conn, resp, tools_unsupported = self._open_ollama_chat_stream(round_payload)
                if tools_unsupported:
                    active_tools = []
                if not preamble_sent and callable(preamble_fn):
                    preamble_fn(tools_unsupported)
                    preamble_sent = True

                try:
                    while True:
                        raw_line = resp.readline()
                        if not raw_line:
                            break
                        text = raw_line.decode("utf-8", errors="replace").strip()
                        if not text:
                            continue
                        try:
                            chunk = json.loads(text)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(chunk, dict):
                            continue
                        msg = chunk.get("message") if isinstance(chunk.get("message"), dict) else {}
                        c_delta = str(msg.get("content") or "")
                        t_delta = str(msg.get("thinking") or "")
                        if c_delta:
                            round_content_parts.append(c_delta)
                        if t_delta:
                            round_thinking_parts.append(t_delta)
                        if callable(on_text_delta) and (c_delta or t_delta):
                            on_text_delta(c_delta, t_delta)
                        found_calls = extract_tool_calls(msg, round_idx, len(round_tool_calls))
                        if found_calls:
                            round_tool_calls.extend(found_calls)
                        if chunk.get("done"):
                            last_done_chunk = chunk
                            prompt_tokens_total += int(chunk.get("prompt_eval_count") or 0)
                            break
                        if stream_to_client:
                            if found_calls:
                                if c_delta or t_delta:
                                    clean_chunk = dict(chunk)
                                    clean_msg = dict(msg)
                                    clean_msg.pop("tool_calls", None)
                                    clean_chunk["message"] = clean_msg
                                    self._write_sse(clean_chunk)
                            else:
                                self.wfile.write(f"data: {text}\n\n".encode("utf-8"))
                                self.wfile.flush()
                finally:
                    try:
                        http_conn.close()
                    except Exception:
                        pass

                final_content = "".join(round_content_parts)
                final_thinking = "".join(round_thinking_parts)

            if round_tool_calls and round_idx < max_rounds:
                working.append(
                    {
                        "role": "assistant",
                        "content": final_content,
                        "tool_calls": [
                            {"id": tc["call_id"], "function": {"name": tc["name"], "arguments": tc["args"]}}
                            for tc in round_tool_calls
                        ],
                    }
                )
                for tc in round_tool_calls:
                    call_id = tc["call_id"]
                    fn_name = tc["name"]
                    fn_args = tc["args"]
                    if emit_sse_events:
                        self._write_sse(
                            {
                                "type": "tool_start",
                                "call_id": call_id,
                                "tool": fn_name,
                                "args": fn_args,
                            }
                        )
                    res = self._execute_tool_with_hooks(
                        fn_name,
                        fn_args,
                        enabled_tool_set,
                        autonomy_mode,
                        workspace_id,
                        session_id,
                        hook_tracker,
                    )
                    if fn_name == "plan_update" or res.get("plan_event"):
                        plan_touched = True
                    if emit_sse_events:
                        self._emit_tool_side_events(call_id, fn_name, fn_args, res, session_id)
                    working.append(
                        {
                            "role": "tool",
                            "tool_call_id": call_id,
                            "tool_name": fn_name,
                            "content": str(res.get("output") or "")[:12000],
                        }
                    )
                continue
            break

        return {
            "content": final_content,
            "thinking": final_thinking,
            "trajectory": hook_tracker.format_trajectory(),
            "last_done_chunk": last_done_chunk,
            "prompt_tokens": prompt_tokens_total,
            "eval_count": int(last_done_chunk.get("eval_count") or 0),
            "eval_duration": int(last_done_chunk.get("eval_duration") or 0),
            "tool_rounds": rounds_used,
            "plan_touched": plan_touched,
        }

    def _handle_web_stream(self) -> None:
        try:
            body = self._read_json_body(MAX_CHAT_BODY_BYTES)
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json(400, {"error": str(exc)})
            return

        model = str(body.get("model") or DEFAULT_MODEL).strip()
        messages = normalize_ollama_messages(body.get("messages"))
        if not model or not messages:
            self._send_json(400, {"error": "Thiếu model hoặc nội dung tin nhắn."})
            return

        options = normalize_chat_options(body.get("options"))
        try:
            workspace_id = ide_engine.validate_ws_id(body.get("workspace_id"))
            session_id = context_engine.validate_session_id(body.get("session_id") or "default")
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return
        autonomy_mode = "safe" if body.get("autonomy_mode") == "safe" else "auto"

        raw_effort = body.get("effort_mode")
        has_effort = raw_effort is not None and str(raw_effort).strip() != ""
        if has_effort:
            effort_profile = multi_agent_engine.get_effort_profile(raw_effort)
            effort_id = str(effort_profile["id"])
            effort_label = str(effort_profile["label"])
            agent_mode = str(effort_profile["agent_mode"])
            think_flag = bool(effort_profile["think"])
            max_rounds = int(effort_profile["max_rounds"])
            max_auto_skills = int(effort_profile["max_auto_skills"])
            include_skill_index = bool(effort_profile["include_skill_index"])
            use_harness_lessons = bool(effort_profile["use_harness_lessons"])
            effort_hint = str(effort_profile["system_hint"] or "")
            specialist_max_rounds = int(effort_profile["specialist_max_rounds"])
        else:
            effort_id = ""
            effort_label = ""
            agent_mode = multi_agent_engine.normalize_agent_mode(body.get("agent_mode"))
            think_flag = body.get("think") if isinstance(body.get("think"), bool) else None
            max_rounds = MAX_TOOL_ROUNDS
            max_auto_skills = 3
            include_skill_index = True
            use_harness_lessons = True
            effort_hint = ""
            specialist_max_rounds = 6

        last_user_idx = next(
            (i for i in range(len(messages) - 1, -1, -1) if messages[i].get("role") == "user"),
            None,
        )
        last_user_text = str(messages[last_user_idx].get("content") or "") if last_user_idx is not None else ""
        parsed_slash = skills_engine.parse_slash_command(last_user_text)
        slash_cmd = parsed_slash.get("command")
        slash_meta = parsed_slash.get("meta")
        clean_user_text = str(parsed_slash.get("clean_text") or "")
        if isinstance(slash_meta, dict) and slash_meta.get("agent_mode_override"):
            agent_mode = multi_agent_engine.normalize_agent_mode(slash_meta["agent_mode_override"])
        is_compact_cmd = slash_cmd == "/compact"
        is_clear_cmd = slash_cmd == "/clear"
        is_harness_cmd = slash_cmd == "/harness"
        is_reflect_cmd = slash_cmd == "/reflect"

        if last_user_idx is not None and slash_cmd and clean_user_text:
            messages[last_user_idx] = {**messages[last_user_idx], "content": clean_user_text}
        elif last_user_idx is not None and (is_clear_cmd or is_compact_cmd) and not clean_user_text:
            messages = messages[:last_user_idx]

        # Enforce clean VRAM isolation before starting SSE stream
        if not ((is_clear_cmd or is_compact_cmd) and not clean_user_text):
            eng_st = engine_manager.get_engine_status(self.ollama_host, self.ollama_port, DEFAULT_MODEL)
            if eng_st.get("state") == "switching":
                self._send_json(
                    409,
                    {"error": f"Hệ thống đang chuyển engine ({eng_st.get('phase')}). Vui lòng đợi hoàn tất."},
                )
                return
            if eng_st.get("deepseek_locked"):
                model = engine_manager.DEEPSEEK_MODEL_ID
                if not eng_st.get("deepseek_healthy"):
                    self._send_json(
                        409,
                        {"error": f"DeepSeek-V4.1 đang được nạp vào {self.gpu_label}, vui lòng thử lại sau giây lát."},
                    )
                    return
            else:
                use_ds_req = engine_manager.is_deepseek_model(model)
                if use_ds_req and not eng_st.get("deepseek_healthy"):
                    self._send_json(
                        409,
                        {"error": f"DeepSeek-V4.1 chưa được nạp lên {self.gpu_label}. Vui lòng bấm nút chuyển 'DeepSeek V4.1' trên thanh công cụ trước."},
                    )
                    return
                if not use_ds_req and eng_st.get("deepseek_healthy"):
                    self._send_json(
                        409,
                        {"error": f"{self.gpu_label} đang nạp DeepSeek-V4.1. Hãy chuyển Engine về 'Qwen 4' trước khi gọi Qwen 4."},
                    )
                    return

        skill_routing = skills_engine.route_skills(
            clean_user_text or last_user_text,
            slash_meta=slash_meta,
            max_auto=max_auto_skills,
            include_pinned=(effort_id != "fast" or bool(slash_meta)),
        )
        active_skills = skill_routing.get("active_skills") or []

        raw_tools_in = body.get("tools_enabled") if isinstance(body.get("tools_enabled"), list) else []
        slash_auto_tools = (slash_meta.get("auto_tools") or []) if isinstance(slash_meta, dict) else []
        tools_enabled = normalize_tools_enabled(list(raw_tools_in) + list(slash_auto_tools))
        is_ds_req = engine_manager.is_deepseek_model(model)
        ollama_tools = tools_engine.get_tools_for_request(
            tools_enabled,
            user_text=(clean_user_text or last_user_text),
            is_deepseek=is_ds_req,
            slash_cmd=slash_cmd,
            effort_mode=effort_id,
        )
        enabled_tool_set = set(tools_enabled)

        if isinstance(slash_meta, dict) and slash_meta.get("max_rounds") is not None:
            try:
                max_rounds = max(1, min(int(slash_meta["max_rounds"]), 24))
            except (TypeError, ValueError):
                pass

        if isinstance(slash_meta, dict) and isinstance(slash_meta.get("think_override"), bool):
            think_flag = slash_meta["think_override"]

        ctx_model = (
            ""
            if (engine_manager.is_deepseek_model(model) or engine_manager.is_deepseek_healthy(timeout=0.4))
            else model
        )
        ctx_res = context_engine.prepare_context(
            session_id,
            messages,
            max_ctx=options.get("num_ctx", DEFAULT_NUM_CTX),
            ollama_host=self.ollama_host,
            ollama_port=self.ollama_port,
            model=ctx_model,
            force_compact=is_compact_cmd,
        )
        prepared_messages = ctx_res["messages"]
        ctx_meta = ctx_res["meta"]
        session_ledger_text = context_engine.format_ledger_block(session_id)

        matched_lessons = (
            []
            if (not use_harness_lessons or is_clear_cmd or is_compact_cmd or is_reflect_cmd)
            else harness_engine.retrieve_lessons(clean_user_text or last_user_text, active_skills=active_skills)
        )
        harness_lessons_text = harness_engine.format_lessons_block(matched_lessons)
        task_domain = harness_engine.infer_domain(clean_user_text or last_user_text, active_skills=active_skills)

        working_messages = tools_engine.inject_tool_system_prompt(
            prepared_messages,
            enabled_tools=tools_enabled,
            gpu_label=self.gpu_label,
            workspace_id=workspace_id,
            active_skills=skill_routing,
            slash_meta=slash_meta,
            session_ledger_text=session_ledger_text,
            harness_lessons_text=harness_lessons_text,
            effort_hint=effort_hint,
            include_skill_index=include_skill_index,
        )
        skills_payload = [
            {
                "slug": sk.get("slug"),
                "name": sk.get("name"),
                "source": sk.get("source"),
                "category": sk.get("category"),
                "mode": sk.get("mode"),
                "reason": sk.get("reason"),
            }
            for sk in active_skills
        ]

        def _emit_preamble(tools_unsupported: bool = False) -> None:
            self._begin_sse()
            self._write_sse({
                "type": "skills_activated",
                "skills": skills_payload,
                "slash": slash_meta,
                "slash_command": slash_cmd,
                "effort_mode": effort_id,
                "effort_label": effort_label,
            })
            self._write_sse({"type": "context_update", **ctx_meta})
            if matched_lessons:
                self._write_sse({"type": "harness_context", "lessons": matched_lessons})
            if tools_unsupported:
                self._write_sse(
                    {
                        "type": "tool_notice",
                        "message": "Model hiện tại không hỗ trợ gọi công cụ; chuyển sang trả lời trực tiếp.",
                    }
                )

        if (is_clear_cmd or is_compact_cmd) and not clean_user_text:
            try:
                _emit_preamble(False)
                if is_clear_cmd:
                    notice = "Đã làm mới phiên hội thoại."
                else:
                    notice = (
                        f"Đã nén ngữ cảnh phiên `{session_id}`: hiện còn {ctx_meta['est_tokens']} tokens "
                        f"({ctx_meta['usage_pct']}%), bảo toàn {ctx_meta['pinned_count']} mục ghim."
                    )
                self._write_sse({"message": {"role": "assistant", "content": notice}, "done": False})
                self._write_sse({
                    "done": True,
                    "tool_rounds": 0,
                    "cleared": is_clear_cmd,
                    "compacted": bool(ctx_meta.get("compacted")),
                })
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            return

        if is_reflect_cmd:
            try:
                _emit_preamble(False)
                traj_lines = [
                    f"[{m.get('role')}] {str(m.get('content') or '')[:450]}"
                    for m in prepared_messages[-8:]
                    if m.get("role") != "system" and str(m.get("content") or "").strip()
                ]
                if session_ledger_text:
                    traj_lines.append(session_ledger_text[:1200])
                ref_out = harness_engine.reflect_on_trajectory(
                    lambda msgs, max_tokens=500, think=False: self._call_model_once(model, msgs, max_tokens=max_tokens, think=think),
                    task_domain,
                    clean_user_text or last_user_text,
                    "\n".join(traj_lines) or "(Chưa có lịch sử hội thoại để phản chiếu)",
                )
                if ref_out.get("saved") and ref_out.get("lesson"):
                    ls = ref_out["lesson"]
                    self._write_sse({"type": "harness_lesson", "lesson": ls})
                    reply = (
                        f"**Harness² Experience Library đã lưu bài học mới** (`{ls.get('domain')}`):\n"
                        f"- **Khi gặp:** {ls.get('cue')}\n"
                        f"- **Thao tác chuẩn:** {ls.get('lesson')}\n"
                        f"- **Bằng chứng:** {ls.get('evidence')}"
                    )
                else:
                    reply = f"Kết quả phản chiếu Harness²: {ref_out.get('reason') or 'NO_ENTRY'}"
                self._write_sse({"message": {"role": "assistant", "content": reply}, "done": False})
                self._write_sse({"done": True, "tool_rounds": 0})
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            return

        if is_harness_cmd:
            try:
                _emit_preamble(False)
                if not clean_user_text:
                    msg = "Hãy nhập nội dung sau lệnh `/harness` để kích hoạt quy trình Propose–Probe–Compose (ví dụ: `/harness Viết class Python cache TTL và tự kiểm thử`)."
                    self._write_sse({"message": {"role": "assistant", "content": msg}, "done": False})
                    self._write_sse({"done": True, "tool_rounds": 0})
                    return

                def _rollout_for_harness(extra_patch: str, max_rounds: int = 8) -> dict:
                    return self._run_agent_rollout(
                        model=model,
                        base_messages=working_messages,
                        options=options,
                        think_flag=think_flag,
                        max_rounds=max_rounds,
                        ollama_tools=ollama_tools,
                        enabled_tool_set=enabled_tool_set,
                        autonomy_mode=autonomy_mode,
                        workspace_id=workspace_id,
                        session_id=session_id,
                        stream_to_client=False,
                        extra_system_patch=extra_patch,
                        preamble_fn=None,
                    )

                wf_res = harness_engine.run_harness_workflow(
                    user_prompt=clean_user_text,
                    run_rollout_fn=_rollout_for_harness,
                    llm_call_fn=lambda msgs, max_tokens=600, think=False: self._call_model_once(
                        model, msgs, max_tokens=max_tokens, think=think
                    ),
                    domain=task_domain,
                    emit_sse=self._write_sse,
                )
                ans = str(wf_res.get("answer") or "")
                # Stream winning response smoothly in chunks
                for idx in range(0, len(ans), 96):
                    self._write_sse({"message": {"role": "assistant", "content": ans[idx : idx + 96]}, "done": False})
                if context_engine.clear_plan_state(session_id).get("cleared"):
                    self._write_sse({"type": "plan_clear"})
                self._write_sse(
                    {
                        "done": True,
                        "eval_count": int(wf_res.get("eval_count") or 0),
                        "eval_duration": int(wf_res.get("eval_duration") or 0),
                        "tool_rounds": int(wf_res.get("tool_rounds") or 0),
                    }
                )
                return
            except _UpstreamError as exc:
                try:
                    self._write_sse({"error": exc.message, "done": True, "tool_rounds": 0})
                except OSError:
                    pass
                return
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                return

        headers_sent = False

        def _preamble_once(tools_unsupported: bool) -> None:
            nonlocal headers_sent
            if not headers_sent:
                headers_sent = True
                _emit_preamble(tools_unsupported)

        try:
            if agent_mode in ("multi_2", "multi_3"):
                _preamble_once(False)

                def _rollout_for_agent(
                    extra_patch: str,
                    max_rounds: int = 6,
                    stream_to_client: bool = False,
                    allow_tools: bool = True,
                ) -> dict:
                    return self._run_agent_rollout(
                        model=model,
                        base_messages=working_messages,
                        options=options,
                        think_flag=think_flag,
                        max_rounds=max_rounds,
                        ollama_tools=(ollama_tools if allow_tools else []),
                        enabled_tool_set=(enabled_tool_set if allow_tools else set()),
                        autonomy_mode=autonomy_mode,
                        workspace_id=workspace_id,
                        session_id=session_id,
                        stream_to_client=stream_to_client,
                        extra_system_patch=extra_patch,
                        preamble_fn=None,
                    )

                rollout = multi_agent_engine.run_multi_agent_workflow(
                    mode=agent_mode,
                    user_prompt=clean_user_text or last_user_text,
                    domain=task_domain,
                    run_specialist_fn=_rollout_for_agent,
                    emit_sse=self._write_sse,
                    can_parallel=(not is_ds_req),
                    specialist_max_rounds=specialist_max_rounds,
                )
            else:
                rollout = self._run_agent_rollout(
                    model=model,
                    base_messages=working_messages,
                    options=options,
                    think_flag=think_flag,
                    max_rounds=max_rounds,
                    ollama_tools=ollama_tools,
                    enabled_tool_set=enabled_tool_set,
                    autonomy_mode=autonomy_mode,
                    workspace_id=workspace_id,
                    session_id=session_id,
                    stream_to_client=True,
                    preamble_fn=_preamble_once,
                )
            if not headers_sent:
                _preamble_once(False)
            if context_engine.clear_plan_state(session_id).get("cleared") or rollout.get("plan_touched"):
                self._write_sse({"type": "plan_clear"})
            final_chunk = dict(rollout.get("last_done_chunk") or {})
            final_chunk["done"] = True
            final_chunk["tool_rounds"] = int(rollout.get("tool_rounds") or 0)
            self._write_sse(final_chunk)
            return
        except _UpstreamError as exc:
            if not headers_sent:
                self._send_json(exc.status, {"error": exc.message})
            else:
                try:
                    self._write_sse({"error": exc.message, "done": True, "tool_rounds": 0})
                except OSError:
                    pass
            return
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return

    def _proxy_v1_get(self, path: str) -> None:
        if path not in ("/v1/models",) and not path.startswith("/v1/models/"):
            self._send_json(404, {"error": {"message": "Not found"}}, is_v1=True)
            return
        ds_ok = engine_manager.is_deepseek_healthy(timeout=1.5)
        ds_locked = bool(engine_manager.is_deepseek_locked() and (engine_manager.is_deepseek_available() or ds_ok))
        if ds_locked:
            ds_entry = {
                "id": engine_manager.DEEPSEEK_MODEL_ID,
                "object": "model",
                "owned_by": "luuvan-ai-llama-cpp",
            }
            if path == "/v1/models":
                self._send_json(200, {"object": "list", "data": [ds_entry]}, is_v1=True)
                return
            target = urllib.parse.unquote(path[len("/v1/models/"):].strip("/"))
            if engine_manager.is_deepseek_model(target):
                self._send_json(200, ds_entry, is_v1=True)
            else:
                self._send_json(404, {"error": {"message": f"The model '{target}' is locked to {engine_manager.DEEPSEEK_MODEL_ID}."}}, is_v1=True)
            return
        try:
            data = fetch_ollama_json(self.ollama_host, self.ollama_port, path, timeout=5.0)
            if path == "/v1/models" and ds_ok:
                items = list(data.get("data") or [])
                if not any(engine_manager.is_deepseek_model(m.get("id")) for m in items if isinstance(m, dict)):
                    items.insert(
                        0,
                        {
                            "id": engine_manager.DEEPSEEK_MODEL_ID,
                            "object": "model",
                            "owned_by": "luuvan-ai-llama-cpp",
                        },
                    )
                data["data"] = items
            self._send_json(200, data, is_v1=True)
        except urllib.error.HTTPError as exc:
            self._send_json(
                exc.code,
                {"error": {"message": exc.read().decode("utf-8", "replace")}},
                is_v1=True,
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            self._send_json(502, {"error": {"message": str(exc)}}, is_v1=True)

    def _proxy_v1_post(self, path: str) -> None:
        try:
            body = self._read_json_body(MAX_CHAT_BODY_BYTES)
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json(
                400,
                {"error": {"message": str(exc), "type": "invalid_request_error"}},
                is_v1=True,
            )
            return

        if engine_manager.is_deepseek_locked() and (engine_manager.is_deepseek_available() or engine_manager.is_deepseek_healthy(timeout=1.0)):
            body["model"] = engine_manager.DEEPSEEK_MODEL_ID
        elif not body.get("model"):
            body["model"] = DEFAULT_MODEL
        is_stream = bool(body.get("stream"))
        use_ds = engine_manager.is_deepseek_model(str(body.get("model") or ""))

        if use_ds:
            if not engine_manager.is_deepseek_healthy(timeout=2.0):
                self._send_json(
                    409,
                    {"error": {"message": "DeepSeek-V4.1 engine is not currently loaded on A100. Switch via POST /api/engine/switch first.", "type": "conflict_error"}},
                    is_v1=True,
                )
                return
            conn = http.client.HTTPConnection(engine_manager.DEEPSEEK_HOST, engine_manager.DEEPSEEK_PORT, timeout=300)
            try:
                conn.request("POST", path, body=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"})
                resp = conn.getresponse()
                if resp.status >= 400:
                    err_body = resp.read().decode("utf-8", errors="replace")
                    conn.close()
                    self._send_json(resp.status, {"error": {"message": err_body, "type": "api_error"}}, is_v1=True)
                    return
                http_conn = conn
            except (OSError, http.client.HTTPException) as exc:
                conn.close()
                self._send_json(502, {"error": {"message": str(exc), "type": "api_error"}}, is_v1=True)
                return
        else:
            try:
                http_conn, resp = self._open_ollama_post(path, body, allow_think_fallback=False)
            except _UpstreamError as exc:
                self._send_json(
                    exc.status,
                    {"error": {"message": exc.message, "type": "api_error"}},
                    is_v1=True,
                )
                return

        if is_stream:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")
            self._send_security_headers(is_v1=True)
            self.end_headers()
            try:
                while True:
                    raw_line = resp.readline()
                    if not raw_line:
                        break
                    self.wfile.write(raw_line)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                try:
                    http_conn.close()
                except Exception:
                    pass
            return

        try:
            raw_body = resp.read()
            self.send_response(resp.status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw_body)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers(is_v1=True)
            self.end_headers()
            self.wfile.write(raw_body)
        finally:
            try:
                http_conn.close()
            except Exception:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Roloc AI Self-Hosted Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--ollama-host", default="127.0.0.1")
    parser.add_argument("--ollama-port", type=int, default=11434)
    parser.add_argument("--gpu-label", default="NVIDIA A100-SXM4-80GB")
    parser.add_argument("--preview-unlocked", action="store_true")
    args = parser.parse_args()

    api_key = (os.environ.get("LUUVAN_API_KEY") or "").strip()
    if not args.preview_unlocked and not api_key:
        print(
            "ERROR: LUUVAN_API_KEY environment variable is required unless --preview-unlocked is set.",
            file=sys.stderr,
        )
        sys.exit(2)

    cookie_secret_env = os.environ.get("LUUVAN_COOKIE_SECRET")
    cookie_secret = (
        cookie_secret_env.encode("utf-8")
        if cookie_secret_env
        else secrets.token_bytes(32)
    )

    class BoundHandler(LuuVanHandler):
        pass

    BoundHandler.api_key = api_key
    BoundHandler.cookie_secret = cookie_secret
    BoundHandler.ollama_host = args.ollama_host
    BoundHandler.ollama_port = args.ollama_port
    BoundHandler.gpu_label = args.gpu_label
    BoundHandler.preview_unlocked = args.preview_unlocked
    BoundHandler.rate_limiter = LoginRateLimiter()

    def handle_sig(signum, frame):
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, handle_sig)

    server = ThreadingHTTPServer((args.host, args.port), BoundHandler)
    if not args.preview_unlocked:
        dot_engine.get_scheduler().start(
            lambda task: studio_routes.run_dot_background_task(
                args.ollama_host, args.ollama_port, DEFAULT_MODEL, args.gpu_label, task
            )
        )
    print(
        f"[luuvan-ai] Listening on http://{args.host}:{args.port} "
        f"-> Ollama http://{args.ollama_host}:{args.ollama_port}",
        flush=True,
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
