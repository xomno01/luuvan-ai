"""Self-healing Watchdog & Keepalive Supervisor for Luu Van AI on Colab A100."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

PORT = 8790
OLLAMA_HOST = "127.0.0.1:11434"
OLLAMA_URL = f"http://{OLLAMA_HOST}"
MODEL_NAME = (
    os.environ.get("LUUVAN_QWEN_MODEL", "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q8_K_XL").strip()
    or "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q8_K_XL"
)

# A100 80 GB Max Power tuning defaults (synced with deploy_luuvan_deps.sh & start_luuvan.py)
A100_OLLAMA_ENV = {
    "OLLAMA_HOST": OLLAMA_HOST,
    "OLLAMA_KEEP_ALIVE": "-1",
    "OLLAMA_FLASH_ATTENTION": "1",
    "OLLAMA_KV_CACHE_TYPE": "q8_0",
    "OLLAMA_CONTEXT_LENGTH": "65536",
    "OLLAMA_NUM_PARALLEL": "4",
    "OLLAMA_MAX_QUEUE": "64",
}

ENV_FILE = Path("/content/luuvan_secret.env")
PID_FILE = Path("/content/watchdog.pid")
LOCK_FILE = Path("/content/watchdog.lock")
WATCHDOG_LOG = Path("/content/watchdog.log")
HEARTBEAT_FILE = Path("/content/.luuvan_heartbeat")
ENGINE_STATE_FILE = Path("/content/luuvan_data/active_engine.json")
DEEPSEEK_HEALTH_URL = "http://127.0.0.1:11436/health"
SWITCH_STALE_SEC = 600.0
OLLAMA_LOG = Path("/content/ollama.log")
SERVER_LOG = Path("/content/luuvan_server.log")
CLOUDFLARED_LOG = Path("/content/cloudflared.log")
SERVER_SCRIPT = Path("/content/luuvan-ai/server.py")
CLOUDFLARED_BIN = Path("/usr/local/bin/cloudflared")
OLLAMA_BIN = Path("/usr/local/bin/ollama")

LOOP_INTERVAL_SEC = 15.0
TUNNEL_PROBE_INTERVAL_SEC = 45.0
HEARTBEAT_INTERVAL_SEC = 60.0
TUNNEL_FAIL_THRESHOLD = 2
MAX_LOG_BYTES = 2 * 1024 * 1024
ROTATE_KEEP_BYTES = 256 * 1024

URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
USER_AGENT = "LuuVanAI-Watchdog/1.0"

_STOP_REQUESTED = False


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rotate_log_if_needed(path: Path) -> None:
    """Truncate watchdog.log in-place when exceeding 2 MB (keeps tail, no unlink)."""
    try:
        if not path.is_file():
            return
        size = path.stat().st_size
        if size <= MAX_LOG_BYTES:
            return
        with open(path, "rb") as rf:
            rf.seek(max(0, size - ROTATE_KEEP_BYTES))
            tail = rf.read()
        nl = tail.find(b"\n")
        if nl != -1 and nl + 1 < len(tail):
            tail = tail[nl + 1 :]
        with open(path, "wb") as wf:
            wf.write(tail)
    except OSError:
        pass


def log_event(event: str, level: str = "INFO", **fields: object) -> None:
    """Append one structured JSON log entry to /content/watchdog.log."""
    _rotate_log_if_needed(WATCHDOG_LOG)
    record: dict[str, object] = {"ts": _utc_now(), "level": level, "event": event}
    for k, v in fields.items():
        if any(s in k.lower() for s in ("token", "secret", "api_key", "password")):
            continue
        record[k] = v
    line = json.dumps(record, ensure_ascii=False) + "\n"
    try:
        with open(WATCHDOG_LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def load_secret_env(path: Path) -> dict[str, str]:
    """Read key=value entries from luuvan_secret.env without mutating it."""
    data: dict[str, str] = {}
    if not path.is_file():
        return data
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip()
    return data


def _pid_is_watchdog(pid: int) -> bool:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", errors="replace")
        parts = [p for p in raw.split("\x00") if p]
        return any("watchdog_luuvan.py" in p for p in parts) and "--daemon" not in parts
    except OSError:
        return False


def _stop_stale_watchdog() -> None:
    """Terminate any previous watchdog daemon instance referenced by PID file or pgrep."""
    my_pid = os.getpid()
    parent_pid = os.getppid()
    candidate_pids: set[int] = set()
    if PID_FILE.is_file():
        try:
            old_pid = int(PID_FILE.read_text(encoding="utf-8").strip())
            if old_pid not in (my_pid, parent_pid) and _pid_is_watchdog(old_pid):
                candidate_pids.add(old_pid)
        except Exception:
            pass
    try:
        proc = subprocess.run(
            ["pgrep", "-f", "watchdog_luuvan.py"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        for ln in proc.stdout.splitlines():
            try:
                pid = int(ln.strip())
                if pid not in (my_pid, parent_pid) and _pid_is_watchdog(pid):
                    candidate_pids.add(pid)
            except ValueError:
                pass
    except Exception:
        pass

    for pid in candidate_pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    if candidate_pids:
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            alive = [p for p in candidate_pids if _pid_is_watchdog(p)]
            if not alive:
                break
            time.sleep(0.25)
        for pid in candidate_pids:
            if _pid_is_watchdog(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
        time.sleep(0.25)


def acquire_singleton_lock():
    """Kill stale watchdog, lock /content/watchdog.lock, and write /content/watchdog.pid."""
    _stop_stale_watchdog()
    lock_fd = open(LOCK_FILE, "a+", encoding="utf-8")
    for _ in range(10):
        try:
            fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            time.sleep(0.3)
    else:
        raise RuntimeError("Could not acquire /content/watchdog.lock")
    PID_FILE.write_text(f"{os.getpid()}\n", encoding="utf-8")
    return lock_fd


def _kill_matching(pattern: str, exact: bool = False) -> None:
    cmd = ["pgrep", "-x", pattern] if exact else ["pgrep", "-f", pattern]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    except Exception:
        return
    pids: list[int] = []
    for line in r.stdout.splitlines():
        try:
            pid = int(line.strip())
            if pid != os.getpid():
                pids.append(pid)
        except ValueError:
            pass
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    if pids:
        time.sleep(1.5)
        for pid in pids:
            try:
                os.kill(pid, 0)
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def _find_pids(pattern: str, exact: bool = False) -> list[int]:
    cmd = ["pgrep", "-x", pattern] if exact else ["pgrep", "-f", pattern]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        out = []
        for ln in r.stdout.splitlines():
            try:
                pid = int(ln.strip())
                if pid != os.getpid():
                    out.append(pid)
            except ValueError:
                pass
        return out
    except Exception:
        return []


def _http_get_json(url: str, timeout: float = 5.0, headers: dict[str, str] | None = None) -> tuple[int, dict]:
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return resp.status, json.loads(raw) if raw.strip() else {}


def _detect_models_dir() -> str:
    env_dir = (os.environ.get("OLLAMA_MODELS") or "").strip()
    if env_dir:
        return env_dir
    try:
        cfg_dir = (load_secret_env(ENV_FILE).get("OLLAMA_MODELS") or "").strip()
        if cfg_dir:
            return cfg_dir
    except Exception:
        pass
    if Path("/dev/shm/ollama_models/blobs").is_dir():
        return "/dev/shm/ollama_models"
    if Path("/content/ollama_models/blobs").is_dir() and not Path("/root/.ollama/models/blobs").is_dir():
        return "/content/ollama_models"
    return "/root/.ollama/models"


def _resolve_qwen_model_name() -> str:
    env_m = (os.environ.get("LUUVAN_QWEN_MODEL") or "").strip()
    if env_m:
        return env_m
    try:
        cfg_m = (load_secret_env(ENV_FILE).get("LUUVAN_QWEN_MODEL") or "").strip()
        if cfg_m:
            return cfg_m
    except Exception:
        pass
    try:
        st, data = _http_get_json(f"{OLLAMA_URL}/api/tags", timeout=2.0)
        if st == 200:
            names = [str(m.get("name") or "") for m in (data.get("models") or []) if m.get("name")]
            if names and MODEL_NAME not in names:
                return next((n for n in names if "qwen4" in n.lower()), names[0])
    except Exception:
        pass
    return MODEL_NAME


def _probe_deepseek_health(timeout: float = 3.0) -> bool:
    try:
        req = urllib.request.Request(DEEPSEEK_HEALTH_URL, headers={"User-Agent": USER_AGENT}, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            body = resp.read().decode("utf-8", errors="replace").lower()
            return "ok" in body
    except Exception:
        return False


def _default_engine_pref() -> str:
    env_val = (os.environ.get("LUUVAN_DEFAULT_ENGINE") or "").strip().lower()
    if env_val in ("deepseek", "ollama"):
        return env_val
    try:
        cfg_val = (load_secret_env(ENV_FILE).get("LUUVAN_DEFAULT_ENGINE") or "").strip().lower()
        if cfg_val in ("deepseek", "ollama"):
            return cfg_val
    except Exception:
        pass
    return ""


def _find_deepseek_pids() -> list[int]:
    return _find_pids("llama-server.*11436", exact=False)


def _read_engine_mode() -> tuple[str, str]:
    """Return (engine, state) synchronized with active_engine.json; guard stale locks."""
    if not ENGINE_STATE_FILE.is_file():
        return ("deepseek", "ready") if (_probe_deepseek_health(1.5) or _default_engine_pref() == "deepseek") else ("ollama", "ready")
    try:
        raw = json.loads(ENGINE_STATE_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return ("deepseek", "ready") if _default_engine_pref() == "deepseek" else ("ollama", "ready")
        engine = str(raw.get("engine") or "ollama").strip().lower()
        state = str(raw.get("state") or "ready").strip().lower()
        if state == "switching":
            age = max(0.0, time.time() - ENGINE_STATE_FILE.stat().st_mtime)
            if age > SWITCH_STALE_SEC:
                state = "error"
            else:
                return (engine, "switching")
        if engine == "deepseek" or _probe_deepseek_health(1.5):
            return ("deepseek", state if engine == "deepseek" else "ready")
        return ("ollama", state)
    except Exception:
        return ("ollama", "ready")


def ensure_deepseek(eng_name: str, eng_state: str) -> bool:
    """Self-heal DeepSeek llama-server only if process exited; NEVER kill a busy live process."""
    if eng_name != "deepseek" or eng_state == "switching":
        return True
    if _probe_deepseek_health(3.0):
        return True
    pids = _find_deepseek_pids()
    if pids:
        log_event("deepseek_busy_skip_restart", pids=pids)
        return True
    app_dir = "/content/luuvan-ai"
    if app_dir not in sys.path:
        sys.path.insert(0, app_dir)
    try:
        import engine_manager
        if not engine_manager.is_deepseek_available():
            return False
        log_event("deepseek_restarting", level="WARN")
        res = engine_manager.ensure_deepseek_running("127.0.0.1", 11434, _resolve_qwen_model_name(), warmup=True)
        log_event("deepseek_restart_result", level=("INFO" if res.get("ok") else "ERROR"), **res)
        return bool(res.get("ok"))
    except Exception as exc:
        log_event("deepseek_restart_error", level="ERROR", error=str(exc))
        return False


def _ollama_runtime_env() -> dict[str, str]:
    """Merge A100 Ollama defaults with per-GPU OLLAMA_CONTEXT_LENGTH & OLLAMA_NUM_PARALLEL overrides."""
    merged = dict(A100_OLLAMA_ENV)
    cfg = load_secret_env(ENV_FILE)
    for k in ("OLLAMA_CONTEXT_LENGTH", "OLLAMA_NUM_PARALLEL", "OLLAMA_MAX_QUEUE", "OLLAMA_KV_CACHE_TYPE"):
        val = (os.environ.get(k) or cfg.get(k) or "").strip()
        if val:
            merged[k] = val
    return merged


def warm_qwen4() -> bool:
    """Pre-warm Qwen 4 at tuned context length with keep_alive=-1 so it stays pinned in VRAM."""
    ol_env = _ollama_runtime_env()
    num_ctx = int(ol_env["OLLAMA_CONTEXT_LENGTH"])
    model_name = _resolve_qwen_model_name()
    payload = json.dumps(
        {
            "model": model_name,
            "messages": [{"role": "user", "content": "ping"}],
            "stream": False,
            "think": False,
            "keep_alive": -1,
            "options": {"num_ctx": num_ctx, "num_predict": 4},
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=240) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        log_event(
            "qwen4_warmed",
            sec=round(time.monotonic() - t0, 2),
            num_ctx=num_ctx,
            eval_count=data.get("eval_count"),
        )
        return True
    except Exception as exc:
        log_event("qwen4_warm_failed", level="ERROR", error=str(exc))
        return False


def ensure_ollama(allow_warm: bool = True) -> bool:
    """Verify Ollama /api/tags is healthy; relaunch with A100 tuning + warm Qwen 4 if down."""
    _, eng_state = _read_engine_mode()
    if eng_state == "switching":
        return True
    try:
        status, _ = _http_get_json(f"{OLLAMA_URL}/api/tags", timeout=4.0)
        if status == 200:
            return True
    except Exception as exc:
        log_event("ollama_health_failed", level="WARN", error=str(exc))

    ol_env = _ollama_runtime_env()
    log_event("ollama_restarting", env_ctx=ol_env["OLLAMA_CONTEXT_LENGTH"], parallel=ol_env["OLLAMA_NUM_PARALLEL"])
    _kill_matching("ollama", exact=True)
    _kill_matching("/ollama/llama-server", exact=False)

    env = os.environ.copy()
    env.update(ol_env)
    env["OLLAMA_MODELS"] = _detect_models_dir()

    with open(OLLAMA_LOG, "ab") as log_f:
        proc = subprocess.Popen(
            [str(OLLAMA_BIN), "serve"],
            cwd="/content",
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )

    for _ in range(30):
        try:
            status, _ = _http_get_json(f"{OLLAMA_URL}/api/tags", timeout=2.0)
            if status == 200:
                log_event("ollama_restarted", pid=proc.pid)
                if allow_warm:
                    warm_qwen4()
                return True
        except Exception:
            time.sleep(1.0)

    log_event("ollama_restart_timeout", level="ERROR", pid=proc.pid)
    return False


def _detect_gpu_label() -> str:
    env_lbl = (os.environ.get("LUUVAN_GPU_LABEL") or "").strip()
    if env_lbl:
        return env_lbl
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=2.5,
            stdin=subprocess.DEVNULL,
        )
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip().splitlines()[0].strip()
    except Exception:
        pass
    return "NVIDIA GPU"


def ensure_server() -> bool:
    """Verify Luu Van AI server.py on port 8790 is healthy; relaunch if down."""
    try:
        status, _ = _http_get_json(f"http://127.0.0.1:{PORT}/api/auth/me", timeout=4.0)
        if status == 200:
            return True
    except Exception as exc:
        log_event("server_health_failed", level="WARN", error=str(exc))

    cfg = load_secret_env(ENV_FILE)
    api_key = cfg.get("LUUVAN_API_KEY", "")
    cookie_secret = cfg.get("LUUVAN_COOKIE_SECRET", "")
    if not api_key:
        log_event("server_restart_blocked_missing_key", level="ERROR")
        return False

    log_event("server_restarting", port=PORT)
    _kill_matching("/content/luuvan-ai/server.py", exact=False)

    env = os.environ.copy()
    env["LUUVAN_API_KEY"] = api_key
    if cookie_secret:
        env["LUUVAN_COOKIE_SECRET"] = cookie_secret
    env["LUUVAN_QWEN_MODEL"] = _resolve_qwen_model_name()
    def_eng = _default_engine_pref()
    if def_eng:
        env["LUUVAN_DEFAULT_ENGINE"] = def_eng
    env["OLLAMA_MODELS"] = _detect_models_dir()
    ol_env = _ollama_runtime_env()
    env["OLLAMA_CONTEXT_LENGTH"] = ol_env["OLLAMA_CONTEXT_LENGTH"]
    env["OLLAMA_NUM_PARALLEL"] = ol_env["OLLAMA_NUM_PARALLEL"]

    with open(SERVER_LOG, "ab") as log_f:
        proc = subprocess.Popen(
            [
                "python3",
                "-u",
                str(SERVER_SCRIPT),
                "--host",
                "127.0.0.1",
                "--port",
                str(PORT),
                "--ollama-host",
                "127.0.0.1",
                "--ollama-port",
                "11434",
                "--gpu-label",
                _detect_gpu_label(),
            ],
            cwd="/content/luuvan-ai",
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )

    for _ in range(25):
        try:
            status, _ = _http_get_json(f"http://127.0.0.1:{PORT}/api/auth/me", timeout=2.0)
            if status == 200:
                log_event("server_restarted", pid=proc.pid, port=PORT)
                return True
        except Exception:
            time.sleep(1.0)

    log_event("server_restart_timeout", level="ERROR", pid=proc.pid)
    return False


def find_live_tunnel_url(log_path: Path = CLOUDFLARED_LOG) -> str:
    if not log_path.is_file():
        return ""
    text = log_path.read_text(encoding="utf-8", errors="replace")
    matches = URL_RE.findall(text)
    return matches[-1] if matches else ""


def register_pages_origin(pages_url: str, admin_token: str, public_url: str, retries: int = 6) -> bool:
    """Register active trycloudflare tunnel origin into Cloudflare Pages KV."""
    if not pages_url or not admin_token or not public_url:
        log_event("origin_register_skipped", level="WARN", has_pages_url=bool(pages_url), has_url=bool(public_url))
        return False
    endpoint = f"{pages_url.rstrip('/')}/api/internal/register-origin"
    payload = json.dumps({"backend_url": public_url}).encode("utf-8")
    last_err = ""
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(
            endpoint,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "X-Admin-Token": admin_token,
                "User-Agent": USER_AGENT,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                    log_event("origin_registered", backend_url=data.get("backend_url", public_url), attempt=attempt)
                    return True
                last_err = f"HTTP {resp.status}"
        except Exception as exc:
            last_err = str(exc)
        if attempt < retries:
            time.sleep(2.0)
    log_event("origin_register_failed", level="ERROR", backend_url=public_url, error=last_err)
    return False


def get_registered_origin(pages_url: str, admin_token: str) -> str:
    """Read currently registered origin from Cloudflare Pages KV."""
    if not pages_url or not admin_token:
        return ""
    endpoint = f"{pages_url.rstrip('/')}/api/internal/origin"
    try:
        status, data = _http_get_json(endpoint, timeout=15.0, headers={"X-Admin-Token": admin_token})
        if status == 200:
            return str(data.get("backend_url") or "")
    except Exception as exc:
        log_event("origin_check_failed", level="WARN", error=str(exc))
    return ""


def probe_public_tunnel(url: str) -> bool:
    """Probe the public trycloudflare tunnel /api/auth/me endpoint."""
    if not url:
        return False
    try:
        status, data = _http_get_json(f"{url.rstrip('/')}/api/auth/me", timeout=10.0)
        return status == 200 and isinstance(data, dict) and "brand" in data
    except Exception:
        return False


def restart_cloudflared() -> str:
    """Restart cloudflared tunnel, extract fresh trycloudflare URL, and register it."""
    log_event("cloudflared_restarting")
    _kill_matching("cloudflared tunnel", exact=False)

    # Truncate log in-place (no file deletion) so only the new tunnel URL appears
    with open(CLOUDFLARED_LOG, "wb") as log_f:
        proc = subprocess.Popen(
            [
                str(CLOUDFLARED_BIN),
                "tunnel",
                "--no-autoupdate",
                "--url",
                f"http://127.0.0.1:{PORT}",
            ],
            cwd="/content",
            stdin=subprocess.DEVNULL,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )

    new_url = ""
    for _ in range(45):
        new_url = find_live_tunnel_url(CLOUDFLARED_LOG)
        if new_url:
            break
        time.sleep(1.0)

    if not new_url:
        log_event("cloudflared_url_timeout", level="ERROR", pid=proc.pid)
        return ""

    log_event("cloudflared_started", pid=proc.pid, public_url=new_url)

    # Brief propagation settle & verify tunnel responds before registering
    for _ in range(6):
        if probe_public_tunnel(new_url):
            break
        time.sleep(2.0)

    cfg = load_secret_env(ENV_FILE)
    register_pages_origin(
        cfg.get("LUUVAN_PAGES_URL", ""),
        cfg.get("LUUVAN_ADMIN_TOKEN", ""),
        new_url,
    )
    return new_url


def _read_vram_used_mb() -> int | None:
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return int(round(float(proc.stdout.strip().splitlines()[0].strip())))
    except Exception:
        pass
    return None


def do_keepalive_heartbeat(active_url: str, ollama_ok: bool, server_ok: bool) -> None:
    """Touch heartbeat file, check active engine, and re-warm Qwen 4 only when ollama engine owns VRAM."""
    eng_name, eng_state = _read_engine_mode()
    model_loaded = False
    model_processor = ""

    if eng_state == "switching":
        model_processor = "Switching..."
    elif eng_name == "deepseek":
        model_loaded = _probe_deepseek_health(3.0)
        model_processor = "Hybrid GPU+RAM" if model_loaded else "DeepSeek Down"
    else:
        try:
            status, data = _http_get_json(f"{OLLAMA_URL}/api/ps", timeout=5.0)
            active_qwen = _resolve_qwen_model_name()
            if status == 200:
                models = data.get("models") or []
                for m in models:
                    if active_qwen.split(":")[0].lower() in str(m.get("name", "")).lower():
                        model_loaded = True
                        size_vram = m.get("size_vram", 0)
                        size = m.get("size", 1) or 1
                        model_processor = f"{int(round(100 * size_vram / size))}% GPU"
                        break
                if ollama_ok and not model_loaded and eng_name == "ollama":
                    log_event("model_unloaded_rewarming", level="WARN", model=active_qwen)
                    model_loaded = warm_qwen4()
        except Exception as exc:
            log_event("keepalive_ps_failed", level="WARN", error=str(exc))

    vram_mb = _read_vram_used_mb()
    hb = {
        "ts": _utc_now(),
        "watchdog_pid": os.getpid(),
        "active_engine": eng_name,
        "engine_state": eng_state,
        "ollama_ok": ollama_ok,
        "server_ok": server_ok,
        "model_loaded": model_loaded,
        "model_processor": model_processor,
        "vram_used_mb": vram_mb,
        "tunnel_url": active_url,
    }
    try:
        HEARTBEAT_FILE.write_text(json.dumps(hb, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError:
        pass
    log_event("heartbeat", **hb)


def run_supervisor() -> None:
    """Main 15s supervision loop with 45s tunnel probe and 60s anti-idle keepalive."""
    global _STOP_REQUESTED

    def _on_signal(signum, frame):
        global _STOP_REQUESTED
        _STOP_REQUESTED = True

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    lock_fd = acquire_singleton_lock()
    ol_boot_env = _ollama_runtime_env()
    log_event(
        "watchdog_started",
        pid=os.getpid(),
        loop_sec=LOOP_INTERVAL_SEC,
        probe_sec=TUNNEL_PROBE_INTERVAL_SEC,
        heartbeat_sec=HEARTBEAT_INTERVAL_SEC,
        ctx=ol_boot_env["OLLAMA_CONTEXT_LENGTH"],
        parallel=ol_boot_env["OLLAMA_NUM_PARALLEL"],
    )

    active_url = find_live_tunnel_url(CLOUDFLARED_LOG)
    # Give brand-new trycloudflare DNS ~15s to propagate before first public probe
    last_probe_ts = time.monotonic() - TUNNEL_PROBE_INTERVAL_SEC + 15.0
    last_heartbeat_ts = 0.0
    consecutive_tunnel_failures = 0
    origin_synced = False

    try:
        while not _STOP_REQUESTED:
            now = time.monotonic()

            eng_name, eng_state = _read_engine_mode()
            ollama_ok = ensure_ollama(allow_warm=(eng_name == "ollama" and eng_state != "switching"))
            ensure_deepseek(eng_name, eng_state)
            server_ok = ensure_server()

            cf_pids = _find_pids("cloudflared tunnel", exact=False)
            if not cf_pids or not active_url:
                log_event(
                    "cloudflared_missing",
                    level="WARN",
                    pids=cf_pids,
                    has_url=bool(active_url),
                )
                active_url = restart_cloudflared()
                consecutive_tunnel_failures = 0
                last_probe_ts = time.monotonic()
                origin_synced = bool(active_url)
            else:
                if not origin_synced:
                    cfg = load_secret_env(ENV_FILE)
                    pages_url = cfg.get("LUUVAN_PAGES_URL", "")
                    admin_token = cfg.get("LUUVAN_ADMIN_TOKEN", "")
                    current_kv = get_registered_origin(pages_url, admin_token)
                    if current_kv != active_url:
                        log_event("origin_drift_detected", level="WARN", kv_url=current_kv, local_url=active_url)
                        origin_synced = register_pages_origin(pages_url, admin_token, active_url)
                    else:
                        origin_synced = True

                if (now - last_probe_ts) >= TUNNEL_PROBE_INTERVAL_SEC:
                    last_probe_ts = now
                    if probe_public_tunnel(active_url):
                        if consecutive_tunnel_failures > 0:
                            log_event("tunnel_probe_recovered", url=active_url)
                        consecutive_tunnel_failures = 0
                    else:
                        consecutive_tunnel_failures += 1
                        log_event(
                            "tunnel_probe_failed",
                            level="WARN",
                            url=active_url,
                            consecutive_failures=consecutive_tunnel_failures,
                        )
                        if consecutive_tunnel_failures >= TUNNEL_FAIL_THRESHOLD:
                            active_url = restart_cloudflared()
                            consecutive_tunnel_failures = 0
                            last_probe_ts = time.monotonic()
                            origin_synced = bool(active_url)

            if (now - last_heartbeat_ts) >= HEARTBEAT_INTERVAL_SEC:
                last_heartbeat_ts = now
                do_keepalive_heartbeat(active_url, ollama_ok, server_ok)

            # Sleep in 1s slices so SIGTERM stops promptly
            sleep_until = time.monotonic() + LOOP_INTERVAL_SEC
            while not _STOP_REQUESTED and time.monotonic() < sleep_until:
                time.sleep(min(1.0, max(0.1, sleep_until - time.monotonic())))
    finally:
        log_event("watchdog_stopped", pid=os.getpid())
        try:
            fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
            lock_fd.close()
        except Exception:
            pass


def spawn_daemon() -> int:
    """Spawn detached watchdog_luuvan.py process and confirm its PID."""
    _stop_stale_watchdog()
    with open(WATCHDOG_LOG, "ab") as log_f:
        proc = subprocess.Popen(
            ["python3", "-u", str(Path(__file__).resolve())],
            cwd="/content",
            stdin=subprocess.DEVNULL,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
    for _ in range(20):
        if PID_FILE.is_file():
            try:
                pid = int(PID_FILE.read_text(encoding="utf-8").strip())
                if pid == proc.pid and _pid_is_watchdog(pid):
                    return pid
            except Exception:
                pass
        time.sleep(0.25)
    return proc.pid


def main() -> None:
    parser = argparse.ArgumentParser(description="Luu Van AI Watchdog Supervisor")
    parser.add_argument(
        "--daemon",
        action="store_true",
        help="Start watchdog detached in background and print WATCHDOG_PID.",
    )
    args = parser.parse_args()
    if args.daemon:
        pid = spawn_daemon()
        print(f"WATCHDOG_PID={pid}", flush=True)
        return
    run_supervisor()


if __name__ == "__main__":
    main()
