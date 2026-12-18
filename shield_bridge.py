# -*- coding: utf-8 -*-
"""Server-side bridge wiring embedded Context Shield into Roloc AI & /api/shield/* routes."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, unquote

import engine_manager
from luuvan_context_shield import (
    ContextVault,
    EngineProfile,
    PackResult,
    ShieldConfig,
    TokenizerCalibrator,
    __version__ as SHIELD_VERSION,
    is_overflow_response,
    load_config,
    pack_context,
    profile_for_model,
    resolve_session_id,
    validate_artifact_id,
    validate_session_id,
)


_STORE_LOCK = threading.RLock()
_STORE: Optional[Tuple[ShieldConfig, ContextVault, TokenizerCalibrator]] = None
_ROOT_DIR = Path(__file__).resolve().parent


def _resolve_db_path() -> Path:
    explicit = str(os.environ.get("LUUVAN_SHIELD_DB") or "").strip()
    if explicit:
        return Path(explicit)
    data_env = str(os.environ.get("LUUVAN_DATA_DIR") or "").strip()
    if data_env:
        return Path(data_env) / "context_shield.sqlite3"
    if Path("/content/luuvan_data").is_dir():
        return Path("/content/luuvan_data/context_shield.sqlite3")
    return _ROOT_DIR / "_local_data" / "context_shield.sqlite3"


def get_shield_store() -> Tuple[ShieldConfig, ContextVault, TokenizerCalibrator]:
    """Return lazily initialized singleton (ShieldConfig, ContextVault, TokenizerCalibrator)."""
    global _STORE
    with _STORE_LOCK:
        if _STORE is None:
            db_path = _resolve_db_path()
            cfg = load_config({"db_path": str(db_path)})
            vault = ContextVault(db_path)
            cal = TokenizerCalibrator(vault)
            _STORE = (cfg, vault, cal)
        return _STORE


def reset_shield_store_for_tests(db_path: str = ":memory:") -> Tuple[ShieldConfig, ContextVault, TokenizerCalibrator]:
    """Reset singleton store to an isolated DB (e.g. ':memory:') during tests."""
    global _STORE
    with _STORE_LOCK:
        if _STORE is not None:
            try:
                _STORE[1].close()
            except Exception:
                pass
        cfg = load_config({"db_path": db_path})
        vault = ContextVault(db_path)
        cal = TokenizerCalibrator(vault)
        _STORE = (cfg, vault, cal)
        return _STORE


def live_profile_for_engine(
    model_id: str,
    use_ds: bool,
    explicit_ctx: Optional[int] = None,
) -> EngineProfile:
    """Resolve active server engine context limit, bounded by any calibrated overflow ceiling."""
    cfg, _, cal = get_shield_store()
    if explicit_ctx is not None and int(explicit_ctx) >= 4096:
        live_ctx = int(explicit_ctx)
    elif use_ds:
        live_ctx = int(engine_manager.detect_hardware_profile()["deepseek_tuning"]["ctx"])
    else:
        live_ctx = int(os.environ.get("OLLAMA_CONTEXT_LENGTH", "65536") or 65536)

    cal_ctx = cal.get_known_n_ctx(model_id)
    if cal_ctx is not None and cal_ctx >= 4096:
        live_ctx = min(live_ctx, cal_ctx)
    return profile_for_model(cfg, model_id, live_n_ctx=live_ctx)


def resolve_server_session_id(
    headers: Dict[str, str],
    body: Dict[str, Any],
    messages: List[Dict[str, Any]],
    protocol: str,
    key_id: str = "",
) -> str:
    """Resolve stable session ID, salting derived auto_* IDs by API key owner."""
    body_sid = str(body.get("session_id") or "").strip() if isinstance(body, dict) else ""
    if body_sid:
        clean = re.sub(r"[^A-Za-z0-9._-]", "_", body_sid)[:90]
        try:
            return validate_session_id(clean)
        except ValueError:
            pass

    base_sid = resolve_session_id(headers, body if isinstance(body, dict) else {}, messages, protocol)
    if not base_sid.startswith("auto_") or not key_id:
        return base_sid
    safe_key = re.sub(r"[^A-Za-z0-9_-]", "_", str(key_id))[:20]
    digest = hashlib.sha256(f"{safe_key}:{base_sid}".encode("utf-8", errors="replace")).hexdigest()[:14]
    return f"k_{safe_key}_{digest}"[:90]


def shield_diag_headers(pack_res: PackResult, session_id: str, retries: int = 0) -> Dict[str, str]:
    return {
        "X-Shield-Session-Id": session_id,
        "X-Shield-Model-Budget": str(pack_res.n_ctx),
        "X-Shield-Tokens": f"{pack_res.after_tokens}/{pack_res.budget_tokens}",
        "X-Shield-Compacted": "true" if pack_res.compacted else "false",
        "X-Shield-Vault-Hits": str(len(pack_res.recalled_refs)),
        "X-Shield-Overflow-Retries": str(retries),
    }


def shield_pack_round(
    session_id: str,
    messages: List[Dict[str, Any]],
    tools: Optional[List[Dict[str, Any]]],
    model_id: str,
    use_ds: bool,
    explicit_ctx: Optional[int] = None,
    force_compact: bool = False,
    tighten_factor: float = 1.0,
) -> PackResult:
    """Run 5-stage lossless Context Shield packing for a single server round."""
    _, vault, cal = get_shield_store()
    prof = live_profile_for_engine(model_id, use_ds=use_ds, explicit_ctx=explicit_ctx)
    return pack_context(
        messages=messages,
        tools=tools,
        profile=prof,
        vault=vault,
        session_id=session_id,
        calibrator=cal,
        model_id=model_id,
        force_compact=force_compact,
        tighten_factor=tighten_factor,
    )


def observe_prompt_tokens(model_id: str, est_tokens: int, real_prompt_tokens: int) -> None:
    """Update calibrator scale safely once upstream returns real usage."""
    if real_prompt_tokens >= 100 and est_tokens >= 100:
        _, _, cal = get_shield_store()
        cal.observe_usage(model_id, est_tokens, real_prompt_tokens)


def run_shielded_direct_completion(
    model: str,
    use_ds: bool,
    messages: List[Dict[str, Any]],
    tools: Optional[List[Dict[str, Any]]],
    explicit_ctx: Optional[int],
    session_id: str,
    resp_hdrs: Dict[str, str],
    run_fn: Callable[[List[Dict[str, Any]]], Dict[str, Any]],
    streamed_flag: Optional[Callable[[], bool]] = None,
    bypass: bool = False,
) -> Dict[str, Any]:
    """Protect direct completions with pre-flight packing and up to 2 overflow-catch retries."""
    if bypass:
        resp_hdrs["X-Shield-Session-Id"] = session_id
        resp_hdrs["X-Shield-Bypassed"] = "true"
        return run_fn(messages)

    _, vault, cal = get_shield_store()
    forced_n_ctx = explicit_ctx
    for attempt in range(3):
        tighten = max(0.45, 1.0 - (0.16 * attempt))
        pack_res = shield_pack_round(
            session_id=session_id,
            messages=messages,
            tools=tools,
            model_id=model,
            use_ds=use_ds,
            explicit_ctx=forced_n_ctx,
            force_compact=(attempt > 0),
            tighten_factor=tighten,
        )
        resp_hdrs.update(shield_diag_headers(pack_res, session_id, retries=attempt))
        try:
            res = run_fn(pack_res.messages)
            pt = int((res or {}).get("prompt_tokens") or 0)
            if pt > 0:
                cal.observe_usage(model, pack_res.after_tokens, pt)
            return res
        except Exception as exc:
            status = int(getattr(exc, "status", 0) or 0)
            msg = str(getattr(exc, "message", str(exc)))
            is_ovf, _ = is_overflow_response(status, msg.encode("utf-8", errors="replace"))
            already_streamed = bool(streamed_flag()) if callable(streamed_flag) else False
            if is_ovf and attempt < 2 and not already_streamed:
                _, avail_ctx = cal.observe_overflow(model, pack_res.after_tokens, msg)
                if avail_ctx is not None and avail_ctx >= 4096:
                    forced_n_ctx = avail_ctx
                vault.increment_session_stats(
                    session_id, overflow_saves=1, model_id=model, n_ctx=avail_ctx or pack_res.n_ctx
                )
                continue
            raise
    raise RuntimeError("Context Shield retries unexpectedly exhausted")


def handle_shield_api_get(handler: Any, path: str, raw_query: str) -> bool:
    """Serve authenticated /api/shield/* inspector GET endpoints."""
    if path != "/api/shield" and not path.startswith("/api/shield/"):
        return False
    _, vault, cal = get_shield_store()

    if path == "/api/shield/health":
        eng = engine_manager.get_engine_status(
            getattr(handler, "ollama_host", "127.0.0.1"),
            getattr(handler, "ollama_port", 11434),
            engine_manager.DEFAULT_QWEN_MODEL,
        )
        active_model = str(eng.get("model_id") or engine_manager.DEFAULT_QWEN_MODEL)
        is_ds = eng.get("active_engine") == "deepseek"
        ds_ctx = int((eng.get("deepseek_tuning") or {}).get("ctx") or 24576)
        qw_ctx = int(os.environ.get("OLLAMA_CONTEXT_LENGTH", "65536") or 65536)
        handler._send_json(200, {
            "ok": True,
            "service": "luuvan-context-shield-embedded",
            "version": SHIELD_VERSION,
            "mode": "server-side",
            "db_path": str(_resolve_db_path()),
            "tracker": {
                "active_model": active_model,
                "active_engine": eng.get("active_engine"),
                "known_models": {
                    engine_manager.DEEPSEEK_MODEL_ID.lower(): ds_ctx,
                    str(eng.get("qwen_model_id") or engine_manager.DEFAULT_QWEN_MODEL).lower(): qw_ctx,
                },
                "active_n_ctx": ds_ctx if is_ds else qw_ctx,
                "ts": int(time.time()),
            },
            "calibrations": cal.snapshot(),
            "stats": vault.get_aggregate_stats(),
        })
        return True

    if path == "/api/shield/sessions":
        handler._send_json(200, {"sessions": vault.list_sessions(limit=60)})
        return True

    if path.startswith("/api/shield/artifacts/"):
        raw_aid = unquote(path[len("/api/shield/artifacts/") :]).strip("/")
        try:
            validate_artifact_id(raw_aid)
        except ValueError as exc:
            handler._send_json(400, {"error": str(exc)})
            return True
        art = vault.get_artifact(raw_aid)
        handler._send_json(200 if art else 404, art if art else {"error": "Artifact not found"})
        return True

    if path.startswith("/api/shield/sessions/"):
        parts = path[len("/api/shield/sessions/") :].strip("/").split("/")
        try:
            sid = validate_session_id(unquote(parts[0]))
        except ValueError as exc:
            handler._send_json(400, {"error": str(exc)})
            return True
        if len(parts) == 1:
            detail = vault.get_session_detail(sid)
            handler._send_json(200 if detail else 404, detail if detail else {"error": "Session not found"})
            return True
        if len(parts) == 2 and parts[1] == "search":
            q_str = (parse_qs(raw_query or "").get("q") or [""])[0]
            handler._send_json(200, {"session_id": sid, "query": q_str, "results": vault.search_fts(sid, q_str, limit=8)})
            return True
        if len(parts) == 2 and parts[1] == "export":
            md = vault.export_session_markdown(sid)
            if md is None:
                handler._send_json(404, {"error": "Session not found"})
                return True
            raw = md.encode("utf-8")
            handler.send_response(200)
            handler.send_header("Content-Type", "text/markdown; charset=utf-8")
            handler.send_header("Content-Length", str(len(raw)))
            handler.send_header("Content-Disposition", f'attachment; filename="handoff-{sid}.md"')
            handler._send_security_headers(is_v1=False)
            handler.end_headers()
            handler.wfile.write(raw)
            return True

    handler._send_json(404, {"error": f"Unknown shield endpoint: {path}"})
    return True


def handle_shield_api_post(handler: Any, path: str) -> bool:
    """Serve authenticated /api/shield/* POST actions."""
    if not path.startswith("/api/shield/"):
        return False
    _, vault, _ = get_shield_store()
    if path.startswith("/api/shield/sessions/") and path.endswith("/pin"):
        middle = path[len("/api/shield/sessions/") : -len("/pin")].strip("/")
        try:
            sid = validate_session_id(unquote(middle))
            body = handler._read_json_body(65536)
            anchor = vault.pin_anchor(sid, str(body.get("text") or ""), str(body.get("category") or "constraint"))
            handler._send_json(200, {"ok": True, "anchor": anchor})
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"error": str(exc)})
        return True
    handler._send_json(404, {"error": f"Unknown shield POST endpoint: {path}"})
    return True


def handle_shield_api_delete(handler: Any, path: str, _raw_query: str = "") -> bool:
    """Serve authenticated /api/shield/* DELETE actions."""
    if not path.startswith("/api/shield/"):
        return False
    _, vault, _ = get_shield_store()
    parts = path[len("/api/shield/") :].strip("/").split("/")
    if len(parts) == 4 and parts[0] == "sessions" and parts[2] == "anchors":
        try:
            sid = validate_session_id(unquote(parts[1]))
            aid = int(parts[3])
        except ValueError as exc:
            handler._send_json(400, {"error": str(exc)})
            return True
        deleted = vault.remove_anchor(sid, aid)
        handler._send_json(200 if deleted else 404, {"ok": deleted})
        return True
    handler._send_json(404, {"error": f"Unknown shield DELETE endpoint: {path}"})
    return True
