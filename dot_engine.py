"""Persistent Memory, Cowork Safe-Mode Approval Broker & Always-On Dot Scheduler."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import threading
import time
from typing import Callable

MAX_MEMORIES = 100
MAX_TASKS = 40
MAX_RUNS_PER_TASK = 10
SCHEDULER_POLL_SEC = 15.0

DEFAULT_CONFIG = {
    "name": "Lưu Vân Dot",
    "persona": "Trợ lý AI tự chủ chạy 24/7 trên GPU riêng NVIDIA A100 80 GB",
    "autonomy_mode": "auto",
    "custom_instructions": "",
}


def get_data_dir() -> Path:
    custom = (os.environ.get("LUUVAN_DATA_DIR") or "").strip()
    if custom:
        d = Path(custom)
    elif Path("/content").is_dir():
        d = Path("/content/luuvan_data")
    else:
        d = Path(__file__).resolve().parent / "_local_data"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json_atomic(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


_store_lock = threading.Lock()


# ---- Persistent Memory ----

def list_memories() -> list[dict]:
    with _store_lock:
        data = _read_json(get_data_dir() / "memory.json", [])
        return data if isinstance(data, list) else []


def save_memory(key: str, content: str, category: str = "general") -> dict:
    clean_k = str(key or "").strip()[:100]
    clean_c = str(content or "").strip()[:1200]
    clean_cat = str(category or "general").strip()[:40] or "general"
    if not clean_k or not clean_c:
        return {"ok": False, "error": "Cần cả nhãn khóa (key) và nội dung ghi nhớ."}
    now = _utc_iso()
    with _store_lock:
        p = get_data_dir() / "memory.json"
        items = _read_json(p, [])
        if not isinstance(items, list):
            items = []
        hit = next((m for m in items if isinstance(m, dict) and str(m.get("key", "")).lower() == clean_k.lower()), None)
        if hit is not None:
            hit["key"] = clean_k
            hit["content"] = clean_c
            hit["category"] = clean_cat
            hit["updated_at"] = now
            entry = hit
        else:
            entry = {
                "id": "mem_" + secrets.token_hex(4),
                "key": clean_k,
                "content": clean_c,
                "category": clean_cat,
                "created_at": now,
                "updated_at": now,
            }
            items.append(entry)
        items = items[-MAX_MEMORIES:]
        _write_json_atomic(p, items)
    return {"ok": True, "memory": entry, "count": len(items)}


def delete_memory(mem_id: str) -> dict:
    target = str(mem_id or "").strip()
    with _store_lock:
        p = get_data_dir() / "memory.json"
        items = _read_json(p, [])
        if not isinstance(items, list):
            return {"ok": False, "error": "Không tìm thấy bộ nhớ."}
        kept = [m for m in items if m.get("id") != target]
        if len(kept) == len(items):
            return {"ok": False, "error": "Không tìm thấy mục ghi nhớ cần xóa."}
        _write_json_atomic(p, kept)
    return {"ok": True, "id": target}


def format_memory_prompt(limit: int = 12) -> str:
    items = list_memories()[-limit:]
    if not items:
        return ""
    lines = ["Bộ nhớ dài hạn của người dùng (ưu tiên tuân thủ nếu phù hợp):"]
    for m in items:
        lines.append(f"- [{m.get('category', 'general')}] {m.get('key')}: {m.get('content')}")
    return "\n".join(lines)


# ---- Dot Config ----

def get_config() -> dict:
    with _store_lock:
        saved = _read_json(get_data_dir() / "dot_config.json", {})
        cfg = dict(DEFAULT_CONFIG)
        if isinstance(saved, dict):
            for k in DEFAULT_CONFIG:
                if k in saved and saved[k] is not None:
                    cfg[k] = saved[k]
        return cfg


def update_config(patch: dict) -> dict:
    with _store_lock:
        cfg = dict(DEFAULT_CONFIG)
        p = get_data_dir() / "dot_config.json"
        saved = _read_json(p, {})
        if isinstance(saved, dict):
            cfg.update({k: saved[k] for k in DEFAULT_CONFIG if k in saved})
        if isinstance(patch, dict):
            if "name" in patch:
                cfg["name"] = str(patch["name"] or DEFAULT_CONFIG["name"]).strip()[:60]
            if "persona" in patch:
                cfg["persona"] = str(patch["persona"] or DEFAULT_CONFIG["persona"]).strip()[:240]
            if patch.get("autonomy_mode") in ("auto", "safe"):
                cfg["autonomy_mode"] = patch["autonomy_mode"]
            if "custom_instructions" in patch:
                cfg["custom_instructions"] = str(patch["custom_instructions"] or "").strip()[:2000]
        _write_json_atomic(p, cfg)
        return cfg


# ---- Always-On Dot Background Tasks ----

def list_tasks() -> list[dict]:
    with _store_lock:
        data = _read_json(get_data_dir() / "dot_tasks.json", [])
        return data if isinstance(data, list) else []


def create_task(
    title: str,
    prompt: str,
    interval_min: int = 0,
    tools_enabled: list[str] | None = None,
    enabled: bool = True,
) -> dict:
    clean_t = str(title or "").strip()[:120]
    clean_p = str(prompt or "").strip()[:4000]
    if not clean_t or not clean_p:
        return {"ok": False, "error": "Cần nhập tiêu đề và nội dung nhiệm vụ cho Dot."}
    try:
        iv = max(0, min(int(interval_min or 0), 7 * 24 * 60))
    except (TypeError, ValueError):
        iv = 0
    tools = [str(x).strip() for x in (tools_enabled or ["web_search", "run_python"]) if str(x).strip()]
    now = time.time()
    task = {
        "id": "dot_" + secrets.token_hex(4),
        "title": clean_t,
        "prompt": clean_p,
        "interval_min": iv,
        "tools_enabled": tools,
        "enabled": bool(enabled),
        "status": "queued" if (enabled and iv == 0) else "idle",
        "created_at": _utc_iso(),
        "next_run_ts": now if (enabled and iv == 0) else (now + iv * 60 if enabled and iv > 0 else 0),
        "runs": [],
    }
    with _store_lock:
        p = get_data_dir() / "dot_tasks.json"
        tasks = _read_json(p, [])
        if not isinstance(tasks, list):
            tasks = []
        tasks.insert(0, task)
        tasks = tasks[:MAX_TASKS]
        _write_json_atomic(p, tasks)
    return {"ok": True, "task": task}


def update_task(task_id: str, patch: dict) -> dict:
    tid = str(task_id or "").strip()
    with _store_lock:
        p = get_data_dir() / "dot_tasks.json"
        tasks = _read_json(p, [])
        if not isinstance(tasks, list):
            return {"ok": False, "error": "Không tìm thấy nhiệm vụ."}
        hit = next((t for t in tasks if t.get("id") == tid), None)
        if not hit:
            return {"ok": False, "error": "Không tìm thấy nhiệm vụ."}
        if isinstance(patch, dict):
            if "enabled" in patch:
                hit["enabled"] = bool(patch["enabled"])
            if "title" in patch and str(patch["title"]).strip():
                hit["title"] = str(patch["title"]).strip()[:120]
            if "prompt" in patch and str(patch["prompt"]).strip():
                hit["prompt"] = str(patch["prompt"]).strip()[:4000]
            if "interval_min" in patch:
                try:
                    hit["interval_min"] = max(0, min(int(patch["interval_min"]), 7 * 24 * 60))
                except (TypeError, ValueError):
                    pass
                if hit["enabled"] and hit["interval_min"] > 0:
                    hit["next_run_ts"] = time.time() + hit["interval_min"] * 60
        _write_json_atomic(p, tasks)
        return {"ok": True, "task": hit}


def delete_task(task_id: str) -> dict:
    tid = str(task_id or "").strip()
    with _store_lock:
        p = get_data_dir() / "dot_tasks.json"
        tasks = _read_json(p, [])
        if not isinstance(tasks, list):
            return {"ok": False, "error": "Không tìm thấy nhiệm vụ."}
        kept = [t for t in tasks if t.get("id") != tid]
        if len(kept) == len(tasks):
            return {"ok": False, "error": "Không tìm thấy nhiệm vụ cần xóa."}
        _write_json_atomic(p, kept)
    return {"ok": True, "id": tid}


def trigger_task_now(task_id: str) -> dict:
    tid = str(task_id or "").strip()
    with _store_lock:
        p = get_data_dir() / "dot_tasks.json"
        tasks = _read_json(p, [])
        hit = next((t for t in (tasks if isinstance(tasks, list) else []) if t.get("id") == tid), None)
        if not hit:
            return {"ok": False, "error": "Không tìm thấy nhiệm vụ."}
        hit["status"] = "queued"
        hit["next_run_ts"] = time.time()
        _write_json_atomic(p, tasks)
        return {"ok": True, "task": hit}


def _record_task_run(task_id: str, run_entry: dict, finished_ok: bool) -> None:
    with _store_lock:
        p = get_data_dir() / "dot_tasks.json"
        tasks = _read_json(p, [])
        if not isinstance(tasks, list):
            return
        hit = next((t for t in tasks if t.get("id") == task_id), None)
        if not hit:
            return
        runs = hit.get("runs") if isinstance(hit.get("runs"), list) else []
        runs.insert(0, run_entry)
        hit["runs"] = runs[:MAX_RUNS_PER_TASK]
        hit["status"] = "done" if finished_ok else "error"
        iv = int(hit.get("interval_min") or 0)
        if hit.get("enabled") and iv > 0:
            hit["next_run_ts"] = time.time() + iv * 60
        else:
            hit["next_run_ts"] = 0
        _write_json_atomic(p, tasks)


class DotScheduler:
    """Always-on background runner executing Dot tasks directly on Colab A100."""

    def __init__(self) -> None:
        self._runner: Callable[[dict], dict] | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, runner_fn: Callable[[dict], dict]) -> None:
        self._runner = runner_fn
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="luuvan-dot-scheduler", daemon=True)
        self._thread.start()

    def wake(self) -> None:
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def _pick_due_task(self) -> dict | None:
        now = time.time()
        with _store_lock:
            p = get_data_dir() / "dot_tasks.json"
            tasks = _read_json(p, [])
            if not isinstance(tasks, list):
                return None
            for t in tasks:
                if t.get("status") == "running":
                    continue
                due_queued = t.get("status") == "queued"
                due_sched = bool(t.get("enabled")) and float(t.get("next_run_ts") or 0) > 0 and now >= float(t.get("next_run_ts") or 0)
                if due_queued or due_sched:
                    t["status"] = "running"
                    _write_json_atomic(p, tasks)
                    return dict(t)
        return None

    def _loop(self) -> None:
        while not self._stop.is_set():
            task = self._pick_due_task()
            if task and self._runner is not None:
                t0 = time.monotonic()
                started = _utc_iso()
                try:
                    res = self._runner(task) or {}
                    ok = bool(res.get("ok", True))
                    run_entry = {
                        "started_at": started,
                        "finished_at": _utc_iso(),
                        "duration_sec": round(time.monotonic() - t0, 2),
                        "ok": ok,
                        "summary": str(res.get("summary") or "")[:300],
                        "answer": str(res.get("answer") or "")[:8000],
                        "tool_calls": res.get("tool_calls") or [],
                        "error": res.get("error"),
                    }
                except Exception as exc:
                    ok = False
                    run_entry = {
                        "started_at": started,
                        "finished_at": _utc_iso(),
                        "duration_sec": round(time.monotonic() - t0, 2),
                        "ok": False,
                        "summary": f"Lỗi chạy Dot: {exc}",
                        "answer": "",
                        "tool_calls": [],
                        "error": str(exc),
                    }
                _record_task_run(task["id"], run_entry, ok)
                continue
            self._wake.wait(timeout=SCHEDULER_POLL_SEC)
            self._wake.clear()


# ---- Safe-Mode Approval Broker ----

class ApprovalBroker:
    """Thread-safe human-in-the-loop gate for Safe autonomy mode."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[threading.Event, dict]] = {}

    def create_request(self, tool: str, args: dict) -> tuple[str, threading.Event]:
        aid = "apr_" + secrets.token_hex(6)
        ev = threading.Event()
        with self._lock:
            self._pending[aid] = (ev, {"tool": tool, "args": args, "approved": False})
        return aid, ev

    def wait_decision(self, aid: str, ev: threading.Event, timeout_sec: float = 120.0) -> bool:
        ev.wait(timeout=timeout_sec)
        with self._lock:
            item = self._pending.pop(aid, None)
        return bool(item[1].get("approved")) if item else False

    def resolve(self, aid: str, approved: bool) -> bool:
        with self._lock:
            item = self._pending.get(aid)
            if not item:
                return False
            ev, box = item
            box["approved"] = bool(approved)
            ev.set()
            return True


_SCHEDULER = DotScheduler()
_APPROVALS = ApprovalBroker()


def get_scheduler() -> DotScheduler:
    return _SCHEDULER


def get_approvals() -> ApprovalBroker:
    return _APPROVALS
