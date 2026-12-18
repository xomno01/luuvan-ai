"""Engine Manager & OpenAI-to-SSE Bridge for Qwen 4 (Ollama) <-> DeepSeek-V4.1-Flash (llama.cpp)."""

from __future__ import annotations

from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request

import dot_engine

DEEPSEEK_MODEL_ID = "deepseek-v4.1-flash-uncensored"
DEEPSEEK_DISPLAY_NAME = "DeepSeek-V4.1-Flash 748B Uncensored"
DEEPSEEK_HOST = os.environ.get("LUUVAN_DEEPSEEK_HOST", "127.0.0.1").strip() or "127.0.0.1"
DEEPSEEK_PORT = int(os.environ.get("LUUVAN_DEEPSEEK_PORT", "11436") or 11436)
DEEPSEEK_SHARD_NAME = "DeepSeek-V4.1-Flash-1214-GSQ-RCO-IQ2_XXS-Engram-Q3_K-00001-of-00007.gguf"
DEEPSEEK_SHARD_GLOB = "DeepSeek-V4.1-Flash-1214-GSQ-RCO-IQ2_XXS-Engram-Q3_K-*-of-00007.gguf"
DEEPSEEK_LORA_NAME = "DeepSeek-V4.1-Flash-1214-Uncensored-LoRA.gguf"
DEEPSEEK_LORA_SCALE = os.environ.get("LUUVAN_DEEPSEEK_LORA_SCALE", "2.0").strip() or "2.0"
DEEPSEEK_LOG = Path(
    os.environ.get("LUUVAN_DEEPSEEK_LOG")
    or ("/mnt/local-scratch/ds41_server.log" if Path("/mnt/local-scratch").is_dir() else "/content/ds41_server.log")
)
DEEPSEEK_CTX = str(os.environ.get("LUUVAN_DEEPSEEK_CTX", "24576") or "24576")
DEFAULT_QWEN_MODEL = (
    os.environ.get("LUUVAN_QWEN_MODEL", "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q8_K_XL").strip()
    or "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q8_K_XL"
)
SWITCH_STALE_SEC = 600.0

_STATE_LOCK = threading.Lock()
_HW_LOCK = threading.Lock()
_HW_STATIC_CACHE: dict | None = None
_SIGKILL = getattr(signal, "SIGKILL", signal.SIGTERM)


def resolve_deepseek_paths() -> tuple[Path, str, Path]:
    """Locate llama-server binary, CUDA library path, and DeepSeek shard 1 across scratch/content."""
    env_bin = (os.environ.get("LUUVAN_LLAMA_SERVER_BIN") or "").strip()
    env_libs = (os.environ.get("LUUVAN_LLAMA_LIB_DIRS") or "").strip()
    env_gguf = (os.environ.get("LUUVAN_DEEPSEEK_GGUF") or "").strip()

    bin_candidates = ([Path(env_bin)] if env_bin else []) + [
        Path("/mnt/local-scratch/llama-cpp/llama-b13414/llama-server"),
        Path("/content/llama-cpp/llama-b13414/llama-server"),
    ]
    bin_path = next((p for p in bin_candidates if p.is_file()), bin_candidates[0])

    if env_libs:
        lib_dirs = env_libs
    elif Path("/content/llama-cpp/llama-b13414/llama-server").is_file() and not Path("/mnt/local-scratch/llama-cpp/llama-b13414/llama-server").is_file():
        lib_dirs = "/content/llama-cpp/cudart-llama-b13414-bin-ubuntu-cuda-12.8-x64:/content/llama-cpp/llama-b13414"
    else:
        lib_dirs = "/mnt/local-scratch/llama-cpp/cudart-llama-b13414-bin-ubuntu-cuda-12.8-x64:/mnt/local-scratch/llama-cpp/llama-b13414"

    gguf_candidates = ([Path(env_gguf)] if env_gguf else []) + [
        Path(f"/mnt/local-scratch/deepseek-v41/{DEEPSEEK_SHARD_NAME}"),
        Path(f"/content/deepseek-v41/{DEEPSEEK_SHARD_NAME}"),
    ]
    model_path = next((p for p in gguf_candidates if p.is_file()), gguf_candidates[0])
    return bin_path, lib_dirs, model_path


def resolve_deepseek_mmproj() -> Path | None:
    """Return path to DeepSeek-V4.1 vision projector GGUF if present next to shards."""
    _, _, model_path = resolve_deepseek_paths()
    for name in ("mmproj-DeepSeek-V4.1-Flash-1214-BF16.gguf", "mmproj-BF16.gguf"):
        cand = model_path.parent / name
        if cand.is_file():
            return cand
    return None


def resolve_deepseek_lora() -> tuple[Path, str] | None:
    """Locate Uncensored LoRA GGUF adapter beside DeepSeek shards unless explicitly disabled."""
    if os.environ.get("LUUVAN_DISABLE_DEEPSEEK_LORA", "").strip().lower() in ("1", "true", "yes"):
        return None
    env_lora = (os.environ.get("LUUVAN_DEEPSEEK_LORA") or "").strip()
    _, _, model_path = resolve_deepseek_paths()
    cands = ([Path(env_lora)] if env_lora else []) + [
        model_path.parent / DEEPSEEK_LORA_NAME,
        model_path.parent / "lora" / DEEPSEEK_LORA_NAME,
    ]
    for cand in cands:
        try:
            if cand.is_file() and cand.stat().st_size > 1_000_000:
                return cand, DEEPSEEK_LORA_SCALE
        except OSError:
            continue
    return None


def _read_gpu_identity() -> tuple[str, int]:
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=2.5,
            stdin=subprocess.DEVNULL,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            parts = [c.strip() for c in proc.stdout.strip().splitlines()[0].split(",")]
            name = parts[0] if parts else "NVIDIA GPU"
            vram_mb = int(round(float(parts[1]))) if len(parts) >= 2 else 0
            return name, vram_mb
    except Exception:
        pass
    return "Self-Hosted GPU", 0


def _read_cpu_and_ram() -> tuple[int, int, float]:
    logical = max(1, int(os.cpu_count() or 8))
    phys = max(2, logical // 2)
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        try:
            pairs: set[tuple[str, str]] = set()
            phys_id = "0"
            core_id = None
            for ln in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if not ln.strip():
                    if core_id is not None:
                        pairs.add((phys_id, core_id))
                    phys_id, core_id = "0", None
                elif ln.startswith("physical id"):
                    phys_id = ln.split(":", 1)[1].strip()
                elif ln.startswith("core id"):
                    core_id = ln.split(":", 1)[1].strip()
            if core_id is not None:
                pairs.add((phys_id, core_id))
            if pairs:
                phys = len(pairs)
        except Exception:
            pass
    ram_gb = 0.0
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        try:
            for ln in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if ln.startswith("MemTotal:"):
                    kb = int(ln.split()[1])
                    ram_gb = round(kb / 1_048_576, 1)
                    break
        except Exception:
            pass
    return phys, logical, ram_gb


def _short_gpu_label(gpu_name: str, vram_mb: int) -> str:
    low = gpu_name.lower()
    if "rtx pro 6000" in low:
        return "G4 RTX PRO 6000 96 GB"
    if "a100" in low:
        return "A100 80 GB" if vram_mb >= 70000 else "A100 40 GB"
    if "h100" in low:
        return "H100 80 GB"
    if "l4" in low and "l40" not in low:
        return "L4 24 GB"
    return gpu_name or "GPU"


def detect_hardware_profile(
    vram_override_mb: int | None = None,
    gpu_name_override: str | None = None,
    phys_cores_override: int | None = None,
    logical_cores_override: int | None = None,
) -> dict:
    """Detect GPU VRAM tier, CPU cores, and optimal DeepSeek-V4.1 llama-server parameters."""
    global _HW_STATIC_CACHE
    has_override = any(
        x is not None
        for x in (vram_override_mb, gpu_name_override, phys_cores_override, logical_cores_override)
    )
    if not has_override:
        with _HW_LOCK:
            if _HW_STATIC_CACHE is not None and _HW_STATIC_CACHE.get("vram_total_mb", 0) > 0:
                return {**_HW_STATIC_CACHE, "deepseek_tuning": dict(_HW_STATIC_CACHE["deepseek_tuning"])}

    gpu_name, vram_mb = _read_gpu_identity()
    phys_cores, logical_cores, ram_gb = _read_cpu_and_ram()

    if gpu_name_override is not None:
        gpu_name = str(gpu_name_override)
    if vram_override_mb is not None:
        vram_mb = int(vram_override_mb)
    if phys_cores_override is not None:
        phys_cores = max(1, int(phys_cores_override))
    if logical_cores_override is not None:
        logical_cores = max(phys_cores, int(logical_cores_override))

    if vram_mb >= 90000:
        tier = "g4_96gb"
        ncmoe_def, cache_def, share_def, ctx_def, ubatch_def = 15, 4096, "0.25", 24576, 1024
    elif vram_mb >= 76000:
        tier = "a100_80gb"
        ncmoe_def, cache_def, share_def, ctx_def, ubatch_def = 19, 4096, "0.25", 16384, 1024
    else:
        tier = "fallback_gpu"
        ncmoe_def, cache_def, share_def, ctx_def, ubatch_def = 34, 2048, "0.35", 8192, 512

    ncmoe = int(os.environ.get("LUUVAN_DEEPSEEK_NCMOE", str(ncmoe_def)) or ncmoe_def)
    moe_cache_mib = int(os.environ.get("LUUVAN_DEEPSEEK_MOE_CACHE_MIB", str(cache_def)) or cache_def)
    moe_cache_cpu_share = str(os.environ.get("LUUVAN_DEEPSEEK_MOE_CPU_SHARE", share_def) or share_def)
    ctx = int(os.environ.get("LUUVAN_DEEPSEEK_CTX", str(ctx_def)) or ctx_def)
    np_slots = int(os.environ.get("LUUVAN_DEEPSEEK_NP", "1") or 1)
    batch = int(os.environ.get("LUUVAN_DEEPSEEK_BATCH", "2048") or 2048)
    ubatch = int(os.environ.get("LUUVAN_DEEPSEEK_UBATCH", str(ubatch_def)) or ubatch_def)
    threads = int(os.environ.get("LUUVAN_DEEPSEEK_THREADS", str(max(2, phys_cores))) or max(2, phys_cores))
    tb_default = min(logical_cores, max(threads, 24))
    threads_batch = int(os.environ.get("LUUVAN_DEEPSEEK_THREADS_BATCH", str(tb_default)) or tb_default)

    prof = {
        "gpu_name": gpu_name,
        "gpu_short": _short_gpu_label(gpu_name, vram_mb),
        "vram_total_mb": vram_mb,
        "phys_cores": phys_cores,
        "logical_cores": logical_cores,
        "ram_gb": ram_gb,
        "tier": tier,
        "deepseek_tuning": {
            "tier": tier,
            "ncmoe": ncmoe,
            "moe_cache_mib": moe_cache_mib,
            "moe_cache_cpu_share": moe_cache_cpu_share,
            "ctx": ctx,
            "np": np_slots,
            "batch": batch,
            "ubatch": ubatch,
            "threads": threads,
            "threads_batch": threads_batch,
            "cache_reuse": 256,
        },
    }
    if not has_override and vram_mb > 0:
        with _HW_LOCK:
            _HW_STATIC_CACHE = {**prof, "deepseek_tuning": dict(prof["deepseek_tuning"])}
    return prof


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _state_path() -> Path:
    return dot_engine.get_data_dir() / "active_engine.json"


def get_default_engine() -> str:
    """Return configured default engine ('deepseek' when shards exist unless LUUVAN_DEFAULT_ENGINE=ollama)."""
    raw = (os.environ.get("LUUVAN_DEFAULT_ENGINE") or "").strip().lower()
    if raw in ("ollama", "qwen", "qwen4"):
        return "ollama"
    if raw in ("deepseek", "deepseek41", DEEPSEEK_MODEL_ID):
        return "deepseek" if is_deepseek_available() else "ollama"
    return "deepseek" if is_deepseek_available() else "ollama"


def _default_state(qwen_model: str = DEFAULT_QWEN_MODEL) -> dict:
    if is_deepseek_healthy(timeout=0.8) or (get_default_engine() == "deepseek" and is_deepseek_available()):
        hw = detect_hardware_profile()
        return {
            "engine": "deepseek",
            "target_engine": "deepseek",
            "state": "ready",
            "phase": f"Đang chạy DeepSeek-V4.1-Flash 748B ({hw['gpu_short']})",
            "progress_pct": 100,
            "model_id": DEEPSEEK_MODEL_ID,
            "error": "",
            "updated_at": _utc_iso(),
            "updated_epoch": round(time.time(), 3),
        }
    return {
        "engine": "ollama",
        "target_engine": "ollama",
        "state": "ready",
        "phase": "Đang chạy Qwen 4 35B (100% GPU)",
        "progress_pct": 100,
        "model_id": qwen_model,
        "error": "",
        "updated_at": _utc_iso(),
        "updated_epoch": round(time.time(), 3),
    }


def read_engine_state(qwen_model: str = DEFAULT_QWEN_MODEL) -> dict:
    """Read active_engine.json safely with defaults."""
    p = _state_path()
    base = _default_state(qwen_model)
    if not p.is_file():
        return base
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            base.update({k: v for k, v in raw.items() if v is not None})
    except Exception:
        pass
    return base


def _write_engine_state(patch: dict, qwen_model: str = DEFAULT_QWEN_MODEL) -> dict:
    with _STATE_LOCK:
        cur = read_engine_state(qwen_model)
        cur.update(patch)
        cur["updated_at"] = _utc_iso()
        cur["updated_epoch"] = round(time.time(), 3)
        p = _state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, p)
        return dict(cur)


def is_deepseek_locked() -> bool:
    """Return True when deployment locks inference to DeepSeek-V4.1 (unless explicitly unlocked)."""
    return os.environ.get("LUUVAN_LOCK_DEEPSEEK", "1").strip().lower() not in ("0", "false", "no", "off")


def is_deepseek_model(model_name: str | None) -> bool:
    """Return True if the selected model ID refers to the DeepSeek-V4.1 llama-server engine."""
    low = str(model_name or "").strip().lower()
    return low == DEEPSEEK_MODEL_ID or low.startswith("deepseek-v4.1")


def is_deepseek_available() -> bool:
    """Verify llama-server binary and all 7 DeepSeek-V4.1 shards exist on NVMe/content storage."""
    bin_path, _, model_path = resolve_deepseek_paths()
    if not bin_path.is_file() or not model_path.is_file():
        return False
    shards = list(model_path.parent.glob(DEEPSEEK_SHARD_GLOB))
    return len(shards) >= 7


def is_deepseek_healthy(timeout: float = 2.0) -> bool:
    """Probe llama-server /health on port 11436."""
    url = f"http://{DEEPSEEK_HOST}:{DEEPSEEK_PORT}/health"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            body = resp.read().decode("utf-8", errors="replace").lower()
            return "ok" in body
    except Exception:
        return False


def _port_open(host: str, port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.8)
    try:
        return sock.connect_ex((host, port)) == 0
    except OSError:
        return False
    finally:
        sock.close()


def _read_vram_used_mb() -> int | None:
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=2.5,
            stdin=subprocess.DEVNULL,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return int(round(float(proc.stdout.strip().splitlines()[0].strip())))
    except Exception:
        pass
    return None


def _probe_ollama_ps(ollama_host: str, ollama_port: int, timeout: float = 2.5) -> list[dict]:
    url = f"http://{ollama_host}:{ollama_port}/api/ps"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return []
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return data.get("models") or []
    except Exception:
        return []


def _unload_ollama_qwen(ollama_host: str, ollama_port: int, qwen_model: str) -> None:
    base = f"http://{ollama_host}:{ollama_port}"
    for ep, payload in (
        ("/api/chat", {"model": qwen_model, "messages": [], "keep_alive": 0}),
        ("/api/generate", {"model": qwen_model, "keep_alive": 0}),
    ):
        try:
            req = urllib.request.Request(
                base + ep,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=15).read()
        except Exception:
            pass


def _warm_ollama_qwen(ollama_host: str, ollama_port: int, qwen_model: str) -> tuple[bool, str]:
    num_ctx = int(os.environ.get("OLLAMA_CONTEXT_LENGTH", "65536") or 65536)
    url = f"http://{ollama_host}:{ollama_port}/api/chat"
    payload = {
        "model": qwen_model,
        "messages": [{"role": "user", "content": "ping"}],
        "stream": False,
        "think": False,
        "keep_alive": -1,
        "options": {"num_ctx": num_ctx, "num_predict": 4},
    }
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            if resp.status == 200:
                resp.read()
                return True, ""
            return False, f"Ollama HTTP {resp.status}"
    except Exception as exc:
        return False, str(exc)


def _find_deepseek_pids() -> list[int]:
    if os.name == "nt":
        return []
    bin_path, _, _ = resolve_deepseek_paths()
    pids: list[int] = []
    for pat in (str(bin_path), f"llama-server.*{DEEPSEEK_PORT}"):
        try:
            proc = subprocess.run(
                ["pgrep", "-f", pat],
                capture_output=True,
                text=True,
                timeout=4,
            )
            for ln in proc.stdout.splitlines():
                txt = ln.strip()
                if txt.isdigit():
                    pid = int(txt)
                    if pid != os.getpid() and pid not in pids:
                        pids.append(pid)
        except Exception:
            pass
    return pids


def _stop_deepseek_server() -> bool:
    """Terminate llama-server on port 11436 cleanly without touching any model files."""
    pids = _find_deepseek_pids()
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline:
        if not _find_deepseek_pids() and not _port_open(DEEPSEEK_HOST, DEEPSEEK_PORT):
            return True
        time.sleep(0.4)
    for pid in _find_deepseek_pids():
        try:
            os.kill(pid, _SIGKILL)
        except OSError:
            pass
    time.sleep(0.8)
    return not _port_open(DEEPSEEK_HOST, DEEPSEEK_PORT)


def get_virtual_deepseek_model() -> dict | None:
    """Return synthetic /api/tags entry when DeepSeek-V4.1 shards + binary are on disk."""
    if not is_deepseek_available():
        return None
    tuning = detect_hardware_profile()["deepseek_tuning"]
    return {
        "name": DEEPSEEK_MODEL_ID,
        "model": DEEPSEEK_MODEL_ID,
        "size": 222_880_000_000,
        "details": {
            "family": "deepseek41",
            "families": ["deepseek41"],
            "parameter_size": "748B MoE (16B active)",
            "quantization_level": "IQ2_XXS-Engram-Q3_K",
            "context_length": int(tuning["ctx"]),
            "runner": "llama.cpp",
        },
        "capabilities": ["completion", "tools", "thinking"],
    }


def get_engine_status(
    ollama_host: str = "127.0.0.1",
    ollama_port: int = 11434,
    default_model: str = DEFAULT_QWEN_MODEL,
) -> dict:
    """Reconcile persisted active_engine state with live processes and return full status."""
    st = read_engine_state(default_model)
    hw = detect_hardware_profile()
    ds_avail = is_deepseek_available()
    ds_ok = is_deepseek_healthy(timeout=1.5) if ds_avail else False
    ds_locked = bool(is_deepseek_locked() and (ds_avail or ds_ok))
    lora_info = resolve_deepseek_lora()
    ps_models = _probe_ollama_ps(ollama_host, ollama_port, timeout=1.5)
    vram_mb = _read_vram_used_mb()

    # Clear stuck switching state if stale > 6 minutes
    updated_ep = float(st.get("updated_epoch") or 0.0)
    is_switching = st.get("state") == "switching" and (time.time() - updated_ep) < SWITCH_STALE_SEC
    if st.get("state") == "switching" and not is_switching:
        st = _write_engine_state(
            {
                "engine": "deepseek" if (ds_ok or ds_locked) else "ollama",
                "state": "error",
                "phase": "Chuyển engine quá thời gian chờ",
                "error": "Quá trình chuyển engine trước đó không hoàn tất kịp thời.",
            },
            default_model,
        )

    active_engine = st.get("engine") or ("deepseek" if ds_locked else "ollama")
    if not is_switching:
        if ds_ok or ds_locked:
            active_engine = "deepseek"
        elif any(default_model.split(":")[0].lower() in str(m.get("name", "")).lower() for m in ps_models):
            active_engine = "ollama"

    return {
        "active_engine": active_engine,
        "target_engine": st.get("target_engine") or active_engine,
        "state": st.get("state") or "ready",
        "phase": st.get("phase") or (
            f"Đang chạy DeepSeek-V4.1-Flash 748B ({hw['gpu_short']})"
            if active_engine == "deepseek"
            else f"Đang chạy Qwen 4 35B (100% {hw['gpu_short']})"
        ),
        "progress_pct": int(st.get("progress_pct") or 100),
        "model_id": DEEPSEEK_MODEL_ID if active_engine == "deepseek" else default_model,
        "deepseek_available": ds_avail,
        "deepseek_healthy": ds_ok,
        "deepseek_locked": ds_locked,
        "deepseek_lora": lora_info[0].name if lora_info else "",
        "deepseek_lora_scale": lora_info[1] if lora_info else "",
        "deepseek_model_id": DEEPSEEK_MODEL_ID,
        "deepseek_display_name": DEEPSEEK_DISPLAY_NAME,
        "qwen_model_id": default_model,
        "vram_used_mb": vram_mb,
        "hardware_profile": hw,
        "deepseek_tuning": hw["deepseek_tuning"],
        "error": st.get("error") or "",
        "updated_at": st.get("updated_at") or _utc_iso(),
    }


def _run_switch_to_deepseek(ollama_host: str, ollama_port: int, qwen_model: str) -> None:
    proc = None
    hw = detect_hardware_profile()
    gpu_short = hw["gpu_short"]
    tune = hw["deepseek_tuning"]
    bin_path, lib_dirs, model_path = resolve_deepseek_paths()
    try:
        _write_engine_state(
            {
                "engine": "ollama",
                "target_engine": "deepseek",
                "state": "switching",
                "phase": f"Đang gỡ Qwen 4 khỏi VRAM {gpu_short}...",
                "progress_pct": 12,
                "error": "",
            },
            qwen_model,
        )
        _unload_ollama_qwen(ollama_host, ollama_port, qwen_model)
        deadline_vram = time.monotonic() + 25.0
        while time.monotonic() < deadline_vram:
            vram = _read_vram_used_mb()
            if vram is None or vram < 2500:
                break
            time.sleep(0.8)

        _stop_deepseek_server()
        _write_engine_state(
            {
                "phase": (
                    f"Đang khởi chạy llama.cpp Turbo trên {gpu_short} "
                    f"(-ncmoe {tune['ncmoe']}, cache {tune['moe_cache_mib']} MiB, np=1)..."
                ),
                "progress_pct": 25,
            },
            qwen_model,
        )

        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = f"{lib_dirs}:{env.get('LD_LIBRARY_PATH', '')}".strip(":")
        cmd = [
            str(bin_path),
            "-m", str(model_path),
            "--jinja",
            "-ngl", "99",
            "-ncmoe", str(tune["ncmoe"]),
            "--moe-cache-mib", str(tune["moe_cache_mib"]),
            "--moe-cache-cpu-share", str(tune["moe_cache_cpu_share"]),
            "-fa", "on",
            "-ctk", "q8_0",
            "-ctv", "q8_0",
            "-c", str(tune["ctx"]),
            "-np", str(tune["np"]),
            "-b", str(tune["batch"]),
            "-ub", str(tune["ubatch"]),
            "-t", str(tune["threads"]),
            "-tb", str(tune["threads_batch"]),
            "--cache-prompt",
            "--cache-reuse", str(tune["cache_reuse"]),
            "--no-reasoning-preserve",
            "--host", DEEPSEEK_HOST,
            "--port", str(DEEPSEEK_PORT),
        ]
        mmproj_path = resolve_deepseek_mmproj()
        if mmproj_path is not None:
            cmd.extend(["--mmproj", str(mmproj_path)])
        lora_info = resolve_deepseek_lora()
        if lora_info is not None:
            lora_path, lora_scale = lora_info
            cmd.extend(["--lora-scaled", f"{lora_path}:{lora_scale}"])
        DEEPSEEK_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(DEEPSEEK_LOG, "wb") as lf:
            proc = subprocess.Popen(
                cmd,
                stdout=lf,
                stderr=subprocess.STDOUT,
                env=env,
                stdin=subprocess.DEVNULL,
                start_new_session=(os.name != "nt"),
            )

        t0 = time.monotonic()
        max_wait = 540.0
        while time.monotonic() - t0 < max_wait:
            rc = proc.poll()
            if rc is not None:
                tail = ""
                try:
                    tail = "\n".join(DEEPSEEK_LOG.read_text(errors="replace").splitlines()[-8:])
                except OSError:
                    pass
                raise RuntimeError(f"llama-server thoát sớm (mã {rc}). {tail[:260]}")
            if is_deepseek_healthy(timeout=2.0):
                _write_engine_state(
                    {
                        "engine": "deepseek",
                        "target_engine": "deepseek",
                        "state": "ready",
                        "phase": f"Đang chạy DeepSeek-V4.1-Flash 748B Turbo ({gpu_short}, -ncmoe {tune['ncmoe']})",
                        "progress_pct": 100,
                        "model_id": DEEPSEEK_MODEL_ID,
                        "error": "",
                    },
                    qwen_model,
                )
                return
            elapsed = time.monotonic() - t0
            vram = _read_vram_used_mb() or 0
            io_gib = 0.0
            try:
                io_p = Path(f"/proc/{proc.pid}/io")
                if io_p.is_file():
                    for io_ln in io_p.read_text(encoding="utf-8", errors="ignore").splitlines():
                        if io_ln.startswith("read_bytes:"):
                            io_gib = int(io_ln.split(":", 1)[1].strip()) / (1024**3)
                            break
            except Exception:
                pass
            pct = min(94, 25 + int(max(elapsed / 320.0, io_gib / 95.0) * 68))
            if vram > 3000:
                phase_msg = f"Đang nạp trọng số DeepSeek-V4.1 vào {gpu_short} ({vram / 1024:.1f} GB VRAM, {int(elapsed)}s)..."
            elif io_gib > 0.2:
                phase_msg = f"Đang ánh xạ 7 mảnh Engram vào RAM/GPU ({io_gib:.1f} GiB, {int(elapsed)}s)..."
            else:
                phase_msg = f"Đang ánh xạ 7 mảnh Engram vào RAM/NVMe ({int(elapsed)}s)..."
            _write_engine_state({"phase": phase_msg, "progress_pct": pct}, qwen_model)
            time.sleep(2.5)

        raise TimeoutError("DeepSeek-V4.1 mất quá 540 giây để khởi động.")
    except Exception as exc:
        _stop_deepseek_server()
        # Recover Qwen 4 automatically so the user is never left stranded without an LLM
        _write_engine_state(
            {
                "phase": "Nạp DeepSeek thất bại, đang tự động khôi phục Qwen 4 35B...",
                "progress_pct": 80,
                "error": str(exc)[:300],
            },
            qwen_model,
        )
        _warm_ollama_qwen(ollama_host, ollama_port, qwen_model)
        _write_engine_state(
            {
                "engine": "ollama",
                "target_engine": "ollama",
                "state": "error",
                "phase": "Đã khôi phục Qwen 4 35B sau lỗi nạp DeepSeek",
                "progress_pct": 100,
                "model_id": qwen_model,
                "error": str(exc)[:300],
            },
            qwen_model,
        )


def _run_switch_to_ollama(ollama_host: str, ollama_port: int, qwen_model: str) -> None:
    try:
        _write_engine_state(
            {
                "engine": "deepseek" if is_deepseek_healthy(timeout=1.0) else "ollama",
                "target_engine": "ollama",
                "state": "switching",
                "phase": "Đang tắt DeepSeek-V4.1 và giải phóng 68 GB VRAM...",
                "progress_pct": 25,
                "error": "",
            },
            qwen_model,
        )
        _stop_deepseek_server()
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            vram = _read_vram_used_mb()
            if vram is None or vram < 2500:
                break
            time.sleep(0.6)

        _write_engine_state(
            {
                "phase": "Đang nạp lại Qwen 4 35B UD-Q8_K_XL lên 100% GPU...",
                "progress_pct": 60,
            },
            qwen_model,
        )
        ok, err = _warm_ollama_qwen(ollama_host, ollama_port, qwen_model)
        if not ok:
            raise RuntimeError(f"Không thể nạp Qwen 4 vào Ollama: {err}")

        _write_engine_state(
            {
                "engine": "ollama",
                "target_engine": "ollama",
                "state": "ready",
                "phase": "Đang chạy Qwen 4 35B (100% GPU)",
                "progress_pct": 100,
                "model_id": qwen_model,
                "error": "",
            },
            qwen_model,
        )
    except Exception as exc:
        _write_engine_state(
            {
                "engine": "ollama",
                "target_engine": "ollama",
                "state": "error",
                "phase": "Lỗi khôi phục Qwen 4 35B",
                "progress_pct": 100,
                "model_id": qwen_model,
                "error": str(exc)[:300],
            },
            qwen_model,
        )


def switch_engine(
    target: str,
    ollama_host: str = "127.0.0.1",
    ollama_port: int = 11434,
    qwen_model: str = DEFAULT_QWEN_MODEL,
) -> dict:
    """Initiate safe VRAM-coordinated switch between 'ollama' (Qwen 4) and 'deepseek' (DeepSeek-V4.1)."""
    clean = str(target or "").strip().lower()
    if clean in ("qwen", "qwen4", "ollama"):
        clean = "ollama"
    elif clean in ("deepseek", "deepseek41", DEEPSEEK_MODEL_ID):
        clean = "deepseek"
    else:
        return {"ok": False, "status": 400, "error": f"Engine không hợp lệ: {target}. Chỉ hỗ trợ 'ollama' hoặc 'deepseek'."}

    cur = get_engine_status(ollama_host, ollama_port, qwen_model)
    if clean == "ollama" and cur.get("deepseek_locked"):
        return {
            "ok": False,
            "status": 403,
            "locked": True,
            "error": "Hệ thống đang khóa cố định ở DeepSeek-V4.1-Flash để giữ nóng VRAM (Qwen 4 vẫn được giữ nguyên trên ổ đĩa).",
            "engine_status": cur,
        }
    if cur["state"] == "switching":
        return {"ok": False, "status": 409, "error": "Đang có tiến trình chuyển đổi engine chạy nền, vui lòng chờ hoàn tất.", "engine_status": cur}

    if clean == "deepseek" and not cur["deepseek_available"]:
        return {"ok": False, "status": 400, "error": "Không tìm thấy tệp trọng số DeepSeek-V4.1 hoặc llama-server trên ổ đĩa.", "engine_status": cur}

    gpu_short = (cur.get("hardware_profile") or {}).get("gpu_short") or "GPU"
    if clean == "deepseek" and cur["deepseek_healthy"]:
        st = _write_engine_state(
            {
                "engine": "deepseek",
                "target_engine": "deepseek",
                "state": "ready",
                "phase": f"Đang chạy DeepSeek-V4.1-Flash 748B Turbo ({gpu_short})",
                "progress_pct": 100,
                "model_id": DEEPSEEK_MODEL_ID,
                "error": "",
            },
            qwen_model,
        )
        return {"ok": True, "status": 200, "already_ready": True, "engine_status": {**cur, **st}}

    if clean == "ollama" and cur["active_engine"] == "ollama" and not cur["deepseek_healthy"]:
        st = _write_engine_state(
            {
                "engine": "ollama",
                "target_engine": "ollama",
                "state": "ready",
                "phase": "Đang chạy Qwen 4 35B (100% GPU)",
                "progress_pct": 100,
                "model_id": qwen_model,
                "error": "",
            },
            qwen_model,
        )
        return {"ok": True, "status": 200, "already_ready": True, "engine_status": {**cur, **st}}

    # Mark switching atomically BEFORE spawning worker so watchdog respects handoff immediately
    st = _write_engine_state(
        {
            "target_engine": clean,
            "state": "switching",
            "phase": f"Đang chuẩn bị hoán đổi VRAM trên {gpu_short}...",
            "progress_pct": 8,
            "error": "",
        },
        qwen_model,
    )
    fn = _run_switch_to_deepseek if clean == "deepseek" else _run_switch_to_ollama
    threading.Thread(
        target=fn,
        args=(ollama_host, ollama_port, qwen_model),
        daemon=True,
        name=f"engine-switch-{clean}",
    ).start()
    return {
        "ok": True,
        "status": 202,
        "started": True,
        "engine_status": get_engine_status(ollama_host, ollama_port, qwen_model),
    }


def convert_messages_to_openai(messages: list[dict], has_vision: bool = False) -> list[dict]:
    """Translate Luu Van / Ollama internal message list to OpenAI /v1/chat/completions schema."""
    out: list[dict] = []
    pending_call_ids: list[tuple[str, str]] = []
    seq = 0

    for msg in messages:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "")
        if role not in ("system", "user", "assistant", "tool"):
            continue

        if role == "assistant":
            raw_tcs = msg.get("tool_calls")
            if isinstance(raw_tcs, list) and raw_tcs:
                oai_tcs: list[dict] = []
                pending_call_ids = []
                for tc in raw_tcs:
                    if not isinstance(tc, dict):
                        continue
                    fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                    fn_name = str(fn.get("name") or "").strip()
                    if not fn_name:
                        continue
                    seq += 1
                    cid = str(tc.get("id") or f"call_lv_{seq}")
                    raw_args = fn.get("arguments")
                    if isinstance(raw_args, str):
                        args_str = raw_args
                    else:
                        args_str = json.dumps(raw_args if isinstance(raw_args, dict) else {}, ensure_ascii=False)
                    oai_tcs.append({
                        "id": cid,
                        "type": "function",
                        "function": {"name": fn_name, "arguments": args_str},
                    })
                    pending_call_ids.append((cid, fn_name))
                entry: dict = {"role": "assistant", "content": str(msg.get("content") or "")}
                if oai_tcs:
                    entry["tool_calls"] = oai_tcs
                out.append(entry)
                continue

        if role == "tool":
            tname = str(msg.get("tool_name") or msg.get("name") or "").strip()
            call_id = str(msg.get("tool_call_id") or "").strip()
            if not call_id:
                for idx, (cid, cname) in enumerate(pending_call_ids):
                    if not tname or cname == tname:
                        call_id = cid
                        pending_call_ids.pop(idx)
                        break
            if not call_id and pending_call_ids:
                call_id, _ = pending_call_ids.pop(0)
            out.append({
                "role": "tool",
                "tool_call_id": call_id or f"call_lv_orphan_{seq}",
                **({"name": tname} if tname else {}),
                "content": str(msg.get("content") or ""),
            })
            continue

        content_str = str(msg.get("content") or "")
        imgs = msg.get("images")
        if role == "user" and isinstance(imgs, list) and imgs:
            if has_vision:
                parts: list[dict] = []
                if content_str:
                    parts.append({"type": "text", "text": content_str})
                for im in imgs[:4]:
                    if isinstance(im, str) and im.strip():
                        url = im if im.startswith("data:") else f"data:image/jpeg;base64,{im}"
                        parts.append({"type": "image_url", "image_url": {"url": url}})
                out.append({"role": role, "content": parts if parts else content_str})
                continue
            content_str = f"{content_str}\n\n[Ghi chú hệ thống: Người dùng có đính kèm ảnh; hiện engine DeepSeek-V4.1 chỉ đọc văn bản.]".strip()
        out.append({"role": role, "content": content_str})

    return out


class DeepSeekUpstreamError(Exception):
    """Error talking to llama-server on port 11436."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def stream_deepseek_chat(
    messages: list[dict],
    tools: list[dict] | None = None,
    options: dict | None = None,
    think_flag: bool | None = None,
    on_delta=None,
    timeout: float = 300.0,
    response_format: dict | None = None,
    stop: object = None,
    tool_choice: object = None,
) -> dict:
    """Stream /v1/chat/completions from llama-server and normalize text, thinking & tool calls."""
    opts = options if isinstance(options, dict) else {}
    max_ctx_cur = int(detect_hardware_profile()["deepseek_tuning"]["ctx"])
    has_vision = resolve_deepseek_mmproj() is not None
    payload: dict = {
        "model": DEEPSEEK_MODEL_ID,
        "messages": convert_messages_to_openai(messages, has_vision=has_vision),
        "stream": True,
        "stream_options": {"include_usage": True},
        "cache_prompt": True,
        "temperature": float(opts.get("temperature", 0.6) if opts.get("temperature") is not None else 0.6),
        "top_p": float(opts.get("top_p", 0.9) if opts.get("top_p") is not None else 0.9),
        "max_tokens": min(int(opts.get("num_predict", 4096) or 4096), max_ctx_cur),
    }
    if think_flag is not None:
        payload["chat_template_kwargs"] = {"enable_thinking": bool(think_flag)}
    if tools:
        payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
    if isinstance(response_format, dict) and response_format:
        payload["response_format"] = response_format
    if stop:
        payload["stop"] = stop

    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    conn = http.client.HTTPConnection(DEEPSEEK_HOST, DEEPSEEK_PORT, timeout=timeout)
    t0 = time.monotonic()
    content_parts: list[str] = []
    thinking_parts: list[str] = []
    tc_accum: dict[int, dict] = {}
    prompt_tokens = 0
    cached_tokens = 0
    eval_count = 0
    eval_duration_ns = 0
    finish_reason = ""

    try:
        conn.request(
            "POST",
            "/v1/chat/completions",
            body=encoded,
            headers={"Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        if resp.status >= 400:
            err_body = resp.read().decode("utf-8", errors="replace")
            raise DeepSeekUpstreamError(resp.status, err_body or f"DeepSeek HTTP {resp.status}")

        while True:
            raw_line = resp.readline()
            if not raw_line:
                break
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line or not line.startswith("data:"):
                continue
            body_str = line[5:].strip()
            if body_str == "[DONE]":
                break
            try:
                chunk = json.loads(body_str)
            except json.JSONDecodeError:
                continue
            if not isinstance(chunk, dict):
                continue

            usage = chunk.get("usage")
            if isinstance(usage, dict):
                if usage.get("prompt_tokens") is not None:
                    prompt_tokens = max(prompt_tokens, int(usage.get("prompt_tokens") or 0))
                if usage.get("completion_tokens") is not None:
                    eval_count = max(eval_count, int(usage.get("completion_tokens") or 0))
                ptd = usage.get("prompt_tokens_details")
                if isinstance(ptd, dict) and ptd.get("cached_tokens") is not None:
                    cached_tokens = max(cached_tokens, int(ptd.get("cached_tokens") or 0))
            timings = chunk.get("timings")
            if isinstance(timings, dict):
                t_cache = int(timings.get("cache_n") or 0)
                t_prompt = int(timings.get("prompt_n") or 0)
                if t_cache > 0:
                    cached_tokens = max(cached_tokens, t_cache)
                if t_cache + t_prompt > 0:
                    prompt_tokens = max(prompt_tokens, t_cache + t_prompt)
                if timings.get("predicted_n") and eval_count <= 0:
                    eval_count = int(timings.get("predicted_n") or 0)
                if timings.get("predicted_ms"):
                    eval_duration_ns = int(float(timings["predicted_ms"]) * 1_000_000)

            choices = chunk.get("choices") or []
            if not choices:
                continue
            c0 = choices[0] if isinstance(choices[0], dict) else {}
            if c0.get("finish_reason"):
                finish_reason = str(c0["finish_reason"])
            delta = c0.get("delta") if isinstance(c0, dict) else None
            if not isinstance(delta, dict):
                continue

            c_delta = str(delta.get("content") or "")
            t_delta = str(delta.get("reasoning_content") or delta.get("reasoning") or "")
            if c_delta:
                content_parts.append(c_delta)
            if t_delta:
                thinking_parts.append(t_delta)
            if (c_delta or t_delta) and callable(on_delta):
                on_delta(c_delta, t_delta)

            raw_tcs = delta.get("tool_calls")
            if isinstance(raw_tcs, list):
                for item in raw_tcs:
                    if not isinstance(item, dict):
                        continue
                    idx = int(item.get("index", 0) or 0)
                    slot = tc_accum.setdefault(idx, {"id": "", "name": "", "args_parts": []})
                    if item.get("id"):
                        slot["id"] = str(item["id"])
                    fn = item.get("function") if isinstance(item.get("function"), dict) else {}
                    if fn.get("name"):
                        slot["name"] += str(fn["name"])
                    if fn.get("arguments"):
                        slot["args_parts"].append(str(fn["arguments"]))
    except DeepSeekUpstreamError:
        raise
    except (OSError, http.client.HTTPException) as exc:
        raise DeepSeekUpstreamError(502, f"Không kết nối được DeepSeek llama-server: {exc}") from exc
    finally:
        try:
            conn.close()
        except Exception:
            pass

    if eval_duration_ns <= 0:
        eval_duration_ns = max(1, int((time.monotonic() - t0) * 1_000_000_000))

    tool_calls: list[dict] = []
    for idx in sorted(tc_accum.keys()):
        slot = tc_accum[idx]
        name = str(slot.get("name") or "").strip()
        if not name:
            continue
        raw_arg_str = "".join(slot["args_parts"]).strip()
        parsed_args: dict = {}
        if raw_arg_str:
            try:
                obj = json.loads(raw_arg_str)
                if isinstance(obj, dict):
                    parsed_args = obj
            except json.JSONDecodeError:
                parsed_args = {}
        tool_calls.append({
            "call_id": str(slot.get("id") or f"call_ds_{idx}"),
            "name": name,
            "args": parsed_args,
        })

    return {
        "content": "".join(content_parts),
        "thinking": "".join(thinking_parts),
        "tool_calls": tool_calls,
        "prompt_tokens": prompt_tokens,
        "cached_tokens": cached_tokens,
        "eval_count": eval_count,
        "eval_duration": eval_duration_ns,
        "finish_reason": finish_reason or ("tool_calls" if tool_calls else "stop"),
    }


def call_deepseek_once(
    messages: list[dict],
    options: dict | None = None,
    think_flag: bool = False,
    timeout: float = 180.0,
) -> str:
    """Run one synchronous completion on DeepSeek llama-server."""
    res = stream_deepseek_chat(
        messages,
        tools=None,
        options=options,
        think_flag=think_flag,
        on_delta=None,
        timeout=timeout,
    )
    return str(res.get("content") or "")


def warm_deepseek_prompt(timeout: float = 120.0) -> tuple[bool, float]:
    """Send 1 minimal completion to warm RAM page cache & MoE buffers after cold DeepSeek launch."""
    t0 = time.monotonic()
    payload = json.dumps(
        {
            "model": DEEPSEEK_MODEL_ID,
            "messages": [{"role": "user", "content": "ping"}],
            "max_tokens": 4,
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"http://{DEEPSEEK_HOST}:{DEEPSEEK_PORT}/v1/chat/completions",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                resp.read()
                return True, round(time.monotonic() - t0, 2)
            return False, round(time.monotonic() - t0, 2)
    except Exception:
        return False, round(time.monotonic() - t0, 2)


def ensure_deepseek_running(
    ollama_host: str = "127.0.0.1",
    ollama_port: int = 11434,
    qwen_model: str = DEFAULT_QWEN_MODEL,
    warmup: bool = True,
) -> dict:
    """Ensure llama-server is running without restarting an already healthy instance."""
    hw = detect_hardware_profile()
    gpu_short = hw["gpu_short"]
    tune = hw["deepseek_tuning"]
    if is_deepseek_healthy(timeout=2.0):
        _write_engine_state(
            {
                "engine": "deepseek",
                "target_engine": "deepseek",
                "state": "ready",
                "phase": f"Đang chạy DeepSeek-V4.1-Flash 748B Turbo ({gpu_short}, -ncmoe {tune['ncmoe']})",
                "progress_pct": 100,
                "model_id": DEEPSEEK_MODEL_ID,
                "error": "",
            },
            qwen_model,
        )
        return {"ok": True, "already_running": True, "warmed": False, "warm_sec": 0.0}

    if not is_deepseek_available():
        return {"ok": False, "already_running": False, "warmed": False, "error": "DeepSeek shards not found"}

    _run_switch_to_deepseek(ollama_host, ollama_port, qwen_model)
    ok = is_deepseek_healthy(timeout=2.0)
    warm_ok, warm_sec = (False, 0.0)
    if ok and warmup:
        warm_ok, warm_sec = warm_deepseek_prompt()
    return {
        "ok": ok,
        "already_running": False,
        "warmed": warm_ok,
        "warm_sec": warm_sec,
        "error": "" if ok else "DeepSeek failed to reach healthy state",
    }
