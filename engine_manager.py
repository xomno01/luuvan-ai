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
DEEPSEEK_BIN = Path(
    os.environ.get(
        "LUUVAN_LLAMA_SERVER_BIN",
        "/mnt/local-scratch/llama-cpp/llama-b13414/llama-server",
    )
)
DEEPSEEK_LIB_DIRS = os.environ.get(
    "LUUVAN_LLAMA_LIB_DIRS",
    "/mnt/local-scratch/llama-cpp/cudart-llama-b13414-bin-ubuntu-cuda-12.8-x64:/mnt/local-scratch/llama-cpp/llama-b13414",
)
DEEPSEEK_MODEL_PATH = Path(
    os.environ.get(
        "LUUVAN_DEEPSEEK_GGUF",
        "/mnt/local-scratch/deepseek-v41/DeepSeek-V4.1-Flash-1214-GSQ-RCO-IQ2_XXS-Engram-Q3_K-00001-of-00007.gguf",
    )
)
DEEPSEEK_LOG = Path(
    os.environ.get("LUUVAN_DEEPSEEK_LOG", "/mnt/local-scratch/ds41_server.log")
)
DEEPSEEK_SHARD_GLOB = "DeepSeek-V4.1-Flash-1214-GSQ-RCO-IQ2_XXS-Engram-Q3_K-*-of-00007.gguf"
DEEPSEEK_NCMOE = str(os.environ.get("LUUVAN_DEEPSEEK_NCMOE", "22") or "22")
DEEPSEEK_CTX = str(os.environ.get("LUUVAN_DEEPSEEK_CTX", "8192") or "8192")
DEEPSEEK_THREADS = str(os.environ.get("LUUVAN_DEEPSEEK_THREADS", "6") or "6")
DEFAULT_QWEN_MODEL = "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q8_K_XL"
SWITCH_STALE_SEC = 360.0

_STATE_LOCK = threading.Lock()
_SIGKILL = getattr(signal, "SIGKILL", signal.SIGTERM)


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _state_path() -> Path:
    return dot_engine.get_data_dir() / "active_engine.json"


def _default_state(qwen_model: str = DEFAULT_QWEN_MODEL) -> dict:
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


def is_deepseek_model(model_name: str | None) -> bool:
    """Return True if the selected model ID refers to the DeepSeek-V4.1 llama-server engine."""
    low = str(model_name or "").strip().lower()
    return low == DEEPSEEK_MODEL_ID or low.startswith("deepseek-v4.1")


def is_deepseek_available() -> bool:
    """Verify llama-server binary and all 7 DeepSeek-V4.1 shards exist on NVMe scratch."""
    if not DEEPSEEK_BIN.is_file() or not DEEPSEEK_MODEL_PATH.is_file():
        return False
    shards = list(DEEPSEEK_MODEL_PATH.parent.glob(DEEPSEEK_SHARD_GLOB))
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
    pids: list[int] = []
    for pat in (str(DEEPSEEK_BIN), f"llama-server.*{DEEPSEEK_PORT}"):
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
    return {
        "name": DEEPSEEK_MODEL_ID,
        "model": DEEPSEEK_MODEL_ID,
        "size": 222_880_000_000,
        "details": {
            "family": "deepseek41",
            "families": ["deepseek41"],
            "parameter_size": "748B MoE (16B active)",
            "quantization_level": "IQ2_XXS-Engram-Q3_K",
            "context_length": int(DEEPSEEK_CTX),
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
    ds_avail = is_deepseek_available()
    ds_ok = is_deepseek_healthy(timeout=1.5) if ds_avail else False
    ps_models = _probe_ollama_ps(ollama_host, ollama_port, timeout=1.5)
    vram_mb = _read_vram_used_mb()

    # Clear stuck switching state if stale > 6 minutes
    updated_ep = float(st.get("updated_epoch") or 0.0)
    is_switching = st.get("state") == "switching" and (time.time() - updated_ep) < SWITCH_STALE_SEC
    if st.get("state") == "switching" and not is_switching:
        st = _write_engine_state(
            {
                "engine": "deepseek" if ds_ok else "ollama",
                "state": "error",
                "phase": "Chuyển engine quá thời gian chờ",
                "error": "Quá trình chuyển engine trước đó không hoàn tất kịp thời.",
            },
            default_model,
        )

    active_engine = st.get("engine") or "ollama"
    if not is_switching:
        if ds_ok:
            active_engine = "deepseek"
        elif any(default_model.split(":")[0].lower() in str(m.get("name", "")).lower() for m in ps_models):
            active_engine = "ollama"

    return {
        "active_engine": active_engine,
        "target_engine": st.get("target_engine") or active_engine,
        "state": st.get("state") or "ready",
        "phase": st.get("phase") or (
            "Đang chạy DeepSeek-V4.1-Flash 748B" if active_engine == "deepseek" else "Đang chạy Qwen 4 35B (100% GPU)"
        ),
        "progress_pct": int(st.get("progress_pct") or 100),
        "model_id": DEEPSEEK_MODEL_ID if active_engine == "deepseek" else default_model,
        "deepseek_available": ds_avail,
        "deepseek_healthy": ds_ok,
        "deepseek_model_id": DEEPSEEK_MODEL_ID,
        "deepseek_display_name": DEEPSEEK_DISPLAY_NAME,
        "qwen_model_id": default_model,
        "vram_used_mb": vram_mb,
        "error": st.get("error") or "",
        "updated_at": st.get("updated_at") or _utc_iso(),
    }


def _run_switch_to_deepseek(ollama_host: str, ollama_port: int, qwen_model: str) -> None:
    proc = None
    try:
        _write_engine_state(
            {
                "engine": "ollama",
                "target_engine": "deepseek",
                "state": "switching",
                "phase": "Đang gỡ Qwen 4 khỏi VRAM A100...",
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
                "phase": "Đang khởi chạy llama.cpp b13414 & nạp 208 GiB DeepSeek-V4.1-Flash...",
                "progress_pct": 25,
            },
            qwen_model,
        )

        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = f"{DEEPSEEK_LIB_DIRS}:{env.get('LD_LIBRARY_PATH', '')}".strip(":")
        cmd = [
            str(DEEPSEEK_BIN),
            "-m", str(DEEPSEEK_MODEL_PATH),
            "--jinja",
            "-ngl", "99",
            "-ncmoe", DEEPSEEK_NCMOE,
            "-fa", "on",
            "-ctk", "q8_0",
            "-ctv", "q8_0",
            "-c", DEEPSEEK_CTX,
            "-t", DEEPSEEK_THREADS,
            "--host", DEEPSEEK_HOST,
            "--port", str(DEEPSEEK_PORT),
        ]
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
        max_wait = 240.0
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
                        "phase": "Đang chạy DeepSeek-V4.1-Flash 748B (Hybrid A100 + NVMe mmap)",
                        "progress_pct": 100,
                        "model_id": DEEPSEEK_MODEL_ID,
                        "error": "",
                    },
                    qwen_model,
                )
                return
            elapsed = time.monotonic() - t0
            vram = _read_vram_used_mb() or 0
            pct = min(94, 25 + int(elapsed * 68 / 170))
            phase_msg = (
                f"Đang nạp trọng số DeepSeek-V4.1 vào A100 ({vram / 1024:.1f} GB VRAM, {int(elapsed)}s)..."
                if vram > 3000
                else f"Đang ánh xạ 7 mảnh Engram vào RAM/NVMe ({int(elapsed)}s)..."
            )
            _write_engine_state({"phase": phase_msg, "progress_pct": pct}, qwen_model)
            time.sleep(2.5)

        raise TimeoutError("DeepSeek-V4.1 mất quá 240 giây để khởi động.")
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
    if cur["state"] == "switching":
        return {"ok": False, "status": 409, "error": "Đang có tiến trình chuyển đổi engine chạy nền, vui lòng chờ hoàn tất.", "engine_status": cur}

    if clean == "deepseek" and not cur["deepseek_available"]:
        return {"ok": False, "status": 400, "error": "Không tìm thấy tệp trọng số DeepSeek-V4.1 hoặc llama-server trên /mnt/local-scratch.", "engine_status": cur}

    if clean == "deepseek" and cur["deepseek_healthy"]:
        st = _write_engine_state(
            {
                "engine": "deepseek",
                "target_engine": "deepseek",
                "state": "ready",
                "phase": "Đang chạy DeepSeek-V4.1-Flash 748B (Hybrid A100 + NVMe mmap)",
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
            "phase": "Đang chuẩn bị hoán đổi VRAM trên Colab A100...",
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


def convert_messages_to_openai(messages: list[dict]) -> list[dict]:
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
        # DeepSeek llama-server currently runs without mmproj; guard images safely as text note
        if role == "user" and isinstance(msg.get("images"), list) and msg.get("images"):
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
) -> dict:
    """Stream /v1/chat/completions from llama-server and normalize text, thinking & tool calls."""
    opts = options if isinstance(options, dict) else {}
    payload: dict = {
        "model": DEEPSEEK_MODEL_ID,
        "messages": convert_messages_to_openai(messages),
        "stream": True,
        "stream_options": {"include_usage": True},
        "temperature": float(opts.get("temperature", 0.6) if opts.get("temperature") is not None else 0.6),
        "top_p": float(opts.get("top_p", 0.9) if opts.get("top_p") is not None else 0.9),
        "max_tokens": min(int(opts.get("num_predict", 4096) or 4096), int(DEEPSEEK_CTX)),
    }
    if think_flag is not None:
        payload["chat_template_kwargs"] = {"enable_thinking": bool(think_flag)}
    if tools:
        payload["tools"] = tools

    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    conn = http.client.HTTPConnection(DEEPSEEK_HOST, DEEPSEEK_PORT, timeout=timeout)
    t0 = time.monotonic()
    content_parts: list[str] = []
    thinking_parts: list[str] = []
    tc_accum: dict[int, dict] = {}
    eval_count = 0
    eval_duration_ns = 0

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
            if isinstance(usage, dict) and usage.get("completion_tokens"):
                eval_count = int(usage.get("completion_tokens") or 0)
            timings = chunk.get("timings")
            if isinstance(timings, dict):
                if timings.get("predicted_n"):
                    eval_count = int(timings.get("predicted_n") or 0)
                if timings.get("predicted_ms"):
                    eval_duration_ns = int(float(timings["predicted_ms"]) * 1_000_000)

            choices = chunk.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") if isinstance(choices[0], dict) else None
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
        "eval_count": eval_count,
        "eval_duration": eval_duration_ns,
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
