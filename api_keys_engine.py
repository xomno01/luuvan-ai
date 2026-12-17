# -*- coding: utf-8 -*-
"""Multi-API-Key storage, SHA-256 verification, RPM rate limiter & usage metering."""

from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timezone
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import secrets
import threading
import time

import dot_engine

_STORE_LOCK = threading.Lock()
_RL_LOCK = threading.Lock()
_RATE_WINDOWS: dict[str, deque[float]] = defaultdict(deque)


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _store_path() -> Path:
    return dot_engine.get_data_dir() / "api_keys.json"


def _default_store() -> dict:
    return {
        "keys": [],
        "master_usage": {
            "requests": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "last_used_at": "",
            "last_model": "",
            "last_protocol": "",
        },
    }


def _load_locked() -> dict:
    p = _store_path()
    base = _default_store()
    if not p.is_file():
        return base
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            if isinstance(raw.get("keys"), list):
                base["keys"] = [dict(x) for x in raw["keys"] if isinstance(x, dict)]
            if isinstance(raw.get("master_usage"), dict):
                base["master_usage"].update(raw["master_usage"])
    except Exception:
        pass
    return base


def _save_locked(data: dict) -> None:
    p = _store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def _hash_key(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def _public_key_view(rec: dict) -> dict:
    return {k: v for k, v in rec.items() if k != "key_hash"}


def list_keys_summary() -> dict:
    """Return all issued sub-keys (without hashes), master usage, and aggregate totals."""
    with _STORE_LOCK:
        store = _load_locked()
    keys_pub = [_public_key_view(r) for r in reversed(store["keys"])]
    mu = dict(store["master_usage"])
    tot_req = int(mu.get("requests") or 0) + sum(int(r.get("requests") or 0) for r in keys_pub)
    tot_pt = int(mu.get("prompt_tokens") or 0) + sum(int(r.get("prompt_tokens") or 0) for r in keys_pub)
    tot_ct = int(mu.get("completion_tokens") or 0) + sum(int(r.get("completion_tokens") or 0) for r in keys_pub)
    active_cnt = sum(1 for r in keys_pub if not r.get("revoked"))
    return {
        "keys": keys_pub,
        "master_usage": mu,
        "totals": {
            "requests": tot_req,
            "prompt_tokens": tot_pt,
            "completion_tokens": tot_ct,
            "active_keys": active_cnt,
        },
    }


def create_key(name: str, rpm_limit: int = 60, allow_agentic_tools: bool = True) -> dict:
    """Create a scoped sub-key stored only by SHA-256 hash; secret_once is shown once."""
    clean_name = re.sub(r"\s+", " ", str(name or "")).strip()[:64]
    if not clean_name:
        return {"ok": False, "error": "Vui lòng nhập tên gợi nhớ cho khóa API."}
    try:
        rpm = max(1, min(int(rpm_limit if rpm_limit is not None else 60), 600))
    except (TypeError, ValueError):
        rpm = 60

    raw_secret = "lv-ak-" + secrets.token_urlsafe(24)
    key_prefix = f"{raw_secret[:10]}…{raw_secret[-4:]}"
    rec = {
        "id": "key_" + secrets.token_hex(4),
        "name": clean_name,
        "key_prefix": key_prefix,
        "key_hash": _hash_key(raw_secret),
        "created_at": _utc_iso(),
        "revoked": False,
        "rpm_limit": rpm,
        "allow_agentic_tools": bool(allow_agentic_tools),
        "requests": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "last_used_at": "",
        "last_model": "",
        "last_protocol": "",
    }
    with _STORE_LOCK:
        store = _load_locked()
        store["keys"].append(rec)
        _save_locked(store)

    return {"ok": True, "key": _public_key_view(rec), "secret_once": raw_secret}


def revoke_key(key_id: str) -> dict:
    """Revoke an issued sub-key permanently without deleting history."""
    clean_id = str(key_id or "").strip()
    if not clean_id:
        return {"ok": False, "error": "Thiếu mã khóa cần thu hồi."}
    with _STORE_LOCK:
        store = _load_locked()
        for rec in store["keys"]:
            if str(rec.get("id") or "") == clean_id:
                rec["revoked"] = True
                rec["revoked_at"] = _utc_iso()
                _save_locked(store)
                return {"ok": True, "key": _public_key_view(rec)}
    return {"ok": False, "error": f"Không tìm thấy khóa API '{clean_id}'."}


def authenticate_key(candidate: str, master_key: str) -> dict | None:
    """Verify Master key or hashed non-revoked sub-key using constant-time digest match."""
    cand = str(candidate or "").strip()
    if not cand:
        return None
    if master_key and hmac.compare_digest(cand, master_key):
        return {
            "id": "master",
            "name": "Master Key",
            "is_master": True,
            "rpm_limit": 0,
            "allow_agentic_tools": True,
        }
    cand_hash = _hash_key(cand)
    with _STORE_LOCK:
        store = _load_locked()
        for rec in store["keys"]:
            if rec.get("revoked"):
                continue
            stored = str(rec.get("key_hash") or "")
            if stored and hmac.compare_digest(stored, cand_hash):
                return {
                    "id": str(rec.get("id") or ""),
                    "name": str(rec.get("name") or "Sub-key"),
                    "is_master": False,
                    "rpm_limit": int(rec.get("rpm_limit") or 60),
                    "allow_agentic_tools": bool(rec.get("allow_agentic_tools", True)),
                }
    return None


def check_rate_limit(key_info: dict, now: float | None = None) -> tuple[bool, int]:
    """Enforce per-sub-key 60s sliding-window RPM limit (master key bypasses)."""
    if not isinstance(key_info, dict) or key_info.get("is_master"):
        return True, 0
    rpm = int(key_info.get("rpm_limit") or 0)
    if rpm <= 0:
        return True, 0
    kid = str(key_info.get("id") or "")
    ts = time.monotonic() if now is None else float(now)
    cutoff = ts - 60.0
    with _RL_LOCK:
        q = _RATE_WINDOWS[kid]
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= rpm:
            retry = max(1, min(60, int(math.ceil(60.0 - (ts - q[0])))))
            return False, retry
        q.append(ts)
    return True, 0


def reset_rate_limits() -> None:
    """Clear in-memory sliding-window buckets (primarily for deterministic unit tests)."""
    with _RL_LOCK:
        _RATE_WINDOWS.clear()


def record_usage(
    key_id: str,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    model: str = "",
    protocol: str = "",
) -> None:
    """Increment per-key request and token usage counters safely."""
    kid = str(key_id or "").strip()
    if not kid:
        return
    pt = max(0, int(prompt_tokens or 0))
    ct = max(0, int(completion_tokens or 0))
    now_iso = _utc_iso()
    with _STORE_LOCK:
        store = _load_locked()
        target = None
        if kid == "master":
            target = store["master_usage"]
        else:
            for rec in store["keys"]:
                if str(rec.get("id") or "") == kid:
                    target = rec
                    break
        if target is None:
            return
        target["requests"] = int(target.get("requests") or 0) + 1
        target["prompt_tokens"] = int(target.get("prompt_tokens") or 0) + pt
        target["completion_tokens"] = int(target.get("completion_tokens") or 0) + ct
        target["last_used_at"] = now_iso
        if model:
            target["last_model"] = str(model)[:120]
        if protocol:
            target["last_protocol"] = str(protocol)[:40]
        _save_locked(store)
