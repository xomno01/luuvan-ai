"""Launch or re-register Luu Van AI stack (Ollama A100 + Server + Tunnel + Watchdog)."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import secrets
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

# Tuned for NVIDIA A100-SXM4-80GB (synced with deploy_luuvan_deps.sh & watchdog_luuvan.py)
OLLAMA_CONTEXT_LENGTH = "65536"
OLLAMA_NUM_PARALLEL = "4"

ENV_FILE = Path("/content/luuvan_secret.env")
CLOUDFLARED_LOG = Path("/content/cloudflared.log")
SERVER_LOG = Path("/content/luuvan_server.log")
DEPLOY_SCRIPT = Path("/content/deploy_luuvan_deps.sh")
WATCHDOG_SCRIPT = Path("/content/watchdog_luuvan.py")
WATCHDOG_PID_FILE = Path("/content/watchdog.pid")
URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
USER_AGENT = "LuuVanAI-Colab-Agent/1.0"


def detect_gpu_label() -> str:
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


def load_secret_env(path: Path) -> dict[str, str]:
    """Read key=value entries from luuvan_secret.env."""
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


def save_secret_env(path: Path, data: dict[str, str]) -> None:
    """Persist all secret env pairs with owner-only permissions (0600)."""
    lines = [f"{k}={v}" for k, v in data.items() if v]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def kill_matching(substr: str) -> None:
    """Terminate existing background processes matching substr."""
    r = subprocess.run(["pgrep", "-f", substr], capture_output=True, text=True)
    pids: list[int] = []
    for line in r.stdout.splitlines():
        try:
            pid = int(line.strip())
            if pid != os.getpid():
                pids.append(pid)
                os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
    if pids:
        time.sleep(1.2)
        for pid in pids:
            try:
                os.kill(pid, 0)
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def register_pages_origin(
    pages_url: str, admin_token: str, public_url: str, retries: int = 6
) -> dict:
    """Register active trycloudflare tunnel origin into Cloudflare Pages KV."""
    endpoint = f"{pages_url.rstrip('/')}/api/internal/register-origin"
    payload = json.dumps({"backend_url": public_url}).encode("utf-8")
    last_err: Exception | None = None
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
                body = resp.read().decode("utf-8", errors="replace")
                if resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status}: {body}")
                return json.loads(body)
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(2)
    raise RuntimeError(f"Failed to register origin after {retries} attempts: {last_err}")


def verify_pages_origin(pages_url: str, admin_token: str) -> dict:
    """Fetch currently registered origin from Cloudflare Pages KV."""
    endpoint = f"{pages_url.rstrip('/')}/api/internal/origin"
    req = urllib.request.Request(
        endpoint,
        headers={"X-Admin-Token": admin_token, "User-Agent": USER_AGENT},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def find_live_tunnel_url(log_path: Path) -> str:
    """Extract active trycloudflare HTTPS URL from cloudflared log."""
    if not log_path.is_file():
        return ""
    matches = URL_RE.findall(log_path.read_text(encoding="utf-8", errors="replace"))
    return matches[-1] if matches else ""


def ensure_ollama_ready(force_restart: bool = False) -> None:
    """Ensure Ollama is alive with A100 tuned env (relaunch via deploy_luuvan_deps.sh if needed)."""
    alive = False
    if not force_restart:
        try:
            with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=5) as resp:
                alive = resp.status == 200
        except Exception:
            alive = False

    if not alive:
        if DEPLOY_SCRIPT.is_file():
            print("LAUNCHING_TUNED_OLLAMA_VIA_DEPLOY_SCRIPT...", flush=True)
            res = subprocess.run(
                ["bash", str(DEPLOY_SCRIPT)],
                cwd="/content",
                text=True,
                capture_output=True,
            )
            if res.stdout:
                print(res.stdout.strip(), flush=True)
            if res.returncode != 0:
                raise SystemExit(
                    f"deploy_luuvan_deps.sh failed (rc={res.returncode}):\n{res.stderr}"
                )
        else:
            raise SystemExit("Ollama is not running and /content/deploy_luuvan_deps.sh is missing")

    with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=5) as resp:
        if resp.status != 200:
            raise SystemExit(f"Ollama /api/tags HTTP {resp.status}")
        try:
            tags_data = json.loads(resp.read().decode("utf-8", errors="replace"))
            installed = [str(m.get("name") or "") for m in (tags_data.get("models") or []) if m.get("name")]
            global MODEL_NAME
            if installed and MODEL_NAME not in installed:
                alt = next((n for n in installed if "qwen4" in n.lower()), installed[0])
                print(f"AUTO_DETECTED_QWEN_MODEL: {alt} (configured default {MODEL_NAME} absent)", flush=True)
                MODEL_NAME = alt
        except Exception:
            pass
    print(f"OLLAMA_ALIVE model={MODEL_NAME}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Start Luu Van AI backend + watchdog on Colab.")
    parser.add_argument(
        "--register-only",
        action="store_true",
        help="Register current tunnel URL from cloudflared.log without restarting processes.",
    )
    parser.add_argument(
        "--restart-ollama",
        action="store_true",
        help="Also restart Ollama using /content/deploy_luuvan_deps.sh with A100 tuning.",
    )
    parser.add_argument(
        "--keep-tunnel",
        action="store_true",
        help="Reuse already-running cloudflared tunnel if alive and reachable.",
    )
    parser.add_argument(
        "--engine",
        choices=("auto", "deepseek", "ollama"),
        default="auto",
        help="Preferred default engine to preload on startup (default: auto).",
    )
    args = parser.parse_args()

    cfg = load_secret_env(ENV_FILE)
    pages_url = cfg.get("LUUVAN_PAGES_URL", "")
    admin_token = cfg.get("LUUVAN_ADMIN_TOKEN", "")

    if args.register_only:
        live_url = find_live_tunnel_url(CLOUDFLARED_LOG)
        if not live_url:
            raise SystemExit("No live trycloudflare URL found in /content/cloudflared.log")
        if not pages_url or not admin_token:
            raise SystemExit("Missing LUUVAN_PAGES_URL or LUUVAN_ADMIN_TOKEN in luuvan_secret.env")
        res = register_pages_origin(pages_url, admin_token, live_url)
        print("PAGES_REGISTER_OK", json.dumps(res, ensure_ascii=False), flush=True)
        return

    app_dir_str = "/content/luuvan-ai"
    if app_dir_str not in sys.path:
        sys.path.insert(0, app_dir_str)
    import engine_manager

    # Pause any existing watchdog and server.py (NEVER touch running llama-server!)
    kill_matching("watchdog_luuvan.py")
    kill_matching("/content/luuvan-ai/server.py")

    keep_existing_cf = False
    existing_url = ""
    if args.keep_tunnel:
        cf_probe = subprocess.run(["pgrep", "-f", "cloudflared tunnel"], capture_output=True, text=True)
        existing_url = find_live_tunnel_url(CLOUDFLARED_LOG)
        if cf_probe.stdout.strip() and existing_url:
            keep_existing_cf = True
            print(f"KEEPING_LIVE_CLOUDFLARED_TUNNEL url={existing_url}", flush=True)
    if not keep_existing_cf:
        kill_matching("cloudflared tunnel")

    # Preserve all existing keys (especially LUUVAN_PAGES_URL & LUUVAN_ADMIN_TOKEN)
    global MODEL_NAME
    if not (os.environ.get("LUUVAN_QWEN_MODEL") or "").strip() and cfg.get("LUUVAN_QWEN_MODEL"):
        MODEL_NAME = cfg["LUUVAN_QWEN_MODEL"].strip()
    api_key = cfg.get("LUUVAN_API_KEY") or ("lv-sk-" + secrets.token_urlsafe(24))
    cookie_secret = cfg.get("LUUVAN_COOKIE_SECRET") or secrets.token_hex(32)
    cfg["LUUVAN_API_KEY"] = api_key
    cfg["LUUVAN_COOKIE_SECRET"] = cookie_secret

    ds_avail = engine_manager.is_deepseek_available()
    ds_healthy_now = engine_manager.is_deepseek_healthy(timeout=1.5) if ds_avail else False
    if args.engine == "ollama":
        default_engine = "ollama"
    elif args.engine == "deepseek":
        default_engine = "deepseek" if (ds_avail or ds_healthy_now) else "ollama"
    elif ds_avail or ds_healthy_now:
        default_engine = "ollama" if cfg.get("LUUVAN_DEFAULT_ENGINE") == "ollama" and not ds_healthy_now else "deepseek"
    else:
        default_engine = "ollama"

    cfg["LUUVAN_DEFAULT_ENGINE"] = default_engine
    os.environ["LUUVAN_DEFAULT_ENGINE"] = default_engine
    save_secret_env(ENV_FILE, cfg)

    if cfg.get("OLLAMA_MODELS") and not os.environ.get("OLLAMA_MODELS"):
        os.environ["OLLAMA_MODELS"] = cfg["OLLAMA_MODELS"]
    ollama_ctx = (
        (os.environ.get("OLLAMA_CONTEXT_LENGTH") or cfg.get("OLLAMA_CONTEXT_LENGTH") or OLLAMA_CONTEXT_LENGTH).strip()
        or OLLAMA_CONTEXT_LENGTH
    )
    ollama_parallel = (
        (os.environ.get("OLLAMA_NUM_PARALLEL") or cfg.get("OLLAMA_NUM_PARALLEL") or OLLAMA_NUM_PARALLEL).strip()
        or OLLAMA_NUM_PARALLEL
    )
    os.environ["OLLAMA_CONTEXT_LENGTH"] = ollama_ctx
    os.environ["OLLAMA_NUM_PARALLEL"] = ollama_parallel
    ensure_ollama_ready(force_restart=args.restart_ollama)
    cfg["LUUVAN_QWEN_MODEL"] = MODEL_NAME
    if os.environ.get("OLLAMA_MODELS"):
        cfg["OLLAMA_MODELS"] = os.environ["OLLAMA_MODELS"]
    cfg["OLLAMA_CONTEXT_LENGTH"] = ollama_ctx
    cfg["OLLAMA_NUM_PARALLEL"] = ollama_parallel
    save_secret_env(ENV_FILE, cfg)

    srv_log = open(SERVER_LOG, "wb")
    srv_env = os.environ.copy()
    srv_env["LUUVAN_API_KEY"] = api_key
    srv_env["LUUVAN_COOKIE_SECRET"] = cookie_secret
    srv_env["LUUVAN_QWEN_MODEL"] = MODEL_NAME
    srv_env["LUUVAN_DEFAULT_ENGINE"] = default_engine
    if cfg.get("OLLAMA_MODELS") or os.environ.get("OLLAMA_MODELS"):
        srv_env["OLLAMA_MODELS"] = os.environ.get("OLLAMA_MODELS") or cfg.get("OLLAMA_MODELS", "")
    srv_env["OLLAMA_CONTEXT_LENGTH"] = ollama_ctx
    srv_env["OLLAMA_NUM_PARALLEL"] = ollama_parallel
    srv_proc = subprocess.Popen(
        [
            "python3",
            "-u",
            "/content/luuvan-ai/server.py",
            "--host",
            "127.0.0.1",
            "--port",
            str(PORT),
            "--ollama-host",
            "127.0.0.1",
            "--ollama-port",
            "11434",
            "--gpu-label",
            detect_gpu_label(),
        ],
        cwd="/content/luuvan-ai",
        env=srv_env,
        stdin=subprocess.DEVNULL,
        stdout=srv_log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        close_fds=True,
    )
    srv_log.close()

    cf_pid = 0
    if not keep_existing_cf:
        # Truncate cloudflared.log in-place (no file deletion)
        cf_log = open(CLOUDFLARED_LOG, "wb")
        cf_proc = subprocess.Popen(
            [
                "/usr/local/bin/cloudflared",
                "tunnel",
                "--no-autoupdate",
                "--url",
                f"http://127.0.0.1:{PORT}",
            ],
            cwd="/content",
            stdin=subprocess.DEVNULL,
            stdout=cf_log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
        cf_log.close()
        cf_pid = cf_proc.pid

    auth_ok = False
    public_url = existing_url if keep_existing_cf else ""
    for _ in range(45):
        if not auth_ok:
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{PORT}/api/auth/me", timeout=2
                ) as r:
                    if r.status == 200:
                        auth_ok = True
                        print(f"LOCAL_SERVER_OK port={PORT}", flush=True)
            except Exception:
                pass
        if not public_url:
            public_url = find_live_tunnel_url(CLOUDFLARED_LOG)
            if public_url:
                print(f"PUBLIC_URL={public_url}", flush=True)
        if auth_ok and public_url:
            break
        time.sleep(1)

    if not auth_ok:
        raise SystemExit(
            "Local server failed:\n" + SERVER_LOG.read_text(encoding="utf-8", errors="replace")
        )
    if not public_url:
        raise SystemExit(
            "Tunnel URL missing:\n"
            + CLOUDFLARED_LOG.read_text(encoding="utf-8", errors="replace")
        )

    print(f"SRV_PID={srv_proc.pid} CF_PID={cf_pid or 'kept'} DEFAULT_ENGINE={default_engine}", flush=True)

    # Wait briefly for trycloudflare DNS edge propagation before registering
    for _ in range(10):
        try:
            probe_req = urllib.request.Request(
                f"{public_url.rstrip('/')}/api/auth/me",
                headers={"User-Agent": USER_AGENT},
                method="GET",
            )
            with urllib.request.urlopen(probe_req, timeout=6) as pr:
                if pr.status == 200:
                    print("PUBLIC_TUNNEL_REACHABLE=True", flush=True)
                    break
        except Exception:
            time.sleep(2)

    if pages_url and admin_token:
        reg = register_pages_origin(pages_url, admin_token, public_url)
        print("PAGES_REGISTER_OK", json.dumps(reg, ensure_ascii=False), flush=True)
        verified = verify_pages_origin(pages_url, admin_token)
        print("PAGES_ORIGIN_VERIFIED", json.dumps(verified, ensure_ascii=False), flush=True)
    else:
        print("PAGES_REGISTER_SKIPPED (LUUVAN_PAGES_URL or LUUVAN_ADMIN_TOKEN unset)", flush=True)

    if default_engine == "deepseek":
        if engine_manager.is_deepseek_healthy(timeout=2.0):
            print("DEEPSEEK_ALREADY_HOT_PRESERVED", flush=True)
            engine_manager.ensure_deepseek_running("127.0.0.1", 11434, MODEL_NAME, warmup=False)
        else:
            print("PRELOADING_DEEPSEEK_DEFAULT (skipping Qwen 4 warmup)...", flush=True)
            ds_res = engine_manager.ensure_deepseek_running("127.0.0.1", 11434, MODEL_NAME, warmup=True)
            print("PRELOAD_DEEPSEEK_RESULT", json.dumps(ds_res, ensure_ascii=False), flush=True)
    else:
        print(f"WARMING_UP_QWEN4 model={MODEL_NAME} ctx={ollama_ctx} keep_alive=-1...", flush=True)
        req = urllib.request.Request(
            f"{OLLAMA_URL}/api/chat",
            data=json.dumps(
                {
                    "model": MODEL_NAME,
                    "messages": [{"role": "user", "content": "ping"}],
                    "stream": False,
                    "think": False,
                    "keep_alive": -1,
                    "options": {"num_ctx": int(ollama_ctx), "num_predict": 8},
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
            method="POST",
        )
        t0 = time.time()
        with urllib.request.urlopen(req, timeout=240) as wr:
            wdata = json.loads(wr.read().decode("utf-8"))
        dt = time.time() - t0
        print(f"WARMUP_OK sec={dt:.2f} eval_count={wdata.get('eval_count')}", flush=True)

    # Launch detached Watchdog + Keepalive Supervisor
    if WATCHDOG_SCRIPT.is_file():
        wd_res = subprocess.run(
            ["python3", "-u", str(WATCHDOG_SCRIPT), "--daemon"],
            cwd="/content",
            env=srv_env,
            text=True,
            capture_output=True,
        )
        if wd_res.stdout:
            print(wd_res.stdout.strip(), flush=True)
        if wd_res.returncode != 0:
            raise SystemExit(f"Watchdog launch failed: {wd_res.stderr}")
    else:
        print("WATCHDOG_SKIPPED (/content/watchdog_luuvan.py not found)", flush=True)


if __name__ == "__main__":
    main()
