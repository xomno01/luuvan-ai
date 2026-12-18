# -*- coding: utf-8 -*-
"""Immutable configuration and engine context profile resolution."""

from __future__ import annotations

from dataclasses import dataclass, replace
import os
from pathlib import Path
from typing import Any, Mapping, Optional, Tuple
from urllib.parse import urlparse


_PACKAGE_DIR = Path(__file__).resolve().parent
_PROJECT_DIR = _PACKAGE_DIR.parent
_DEFAULT_DB_PATH = _PROJECT_DIR / "data" / "vault.sqlite3"


@dataclass(frozen=True)
class EngineProfile:
    """Immutable context-window budget rules for a model family."""

    pattern: str
    context_window: int
    reserve_output: int
    safety_margin: int
    soft_trigger_ratio: float
    hard_budget_ratio: float


DEFAULT_PROFILES: Tuple[EngineProfile, ...] = (
    EngineProfile(
        pattern="deepseek",
        context_window=24576,
        reserve_output=3072,
        safety_margin=1024,
        soft_trigger_ratio=0.70,
        hard_budget_ratio=0.84,
    ),
    EngineProfile(
        pattern="qwen",
        context_window=65536,
        reserve_output=6144,
        safety_margin=2048,
        soft_trigger_ratio=0.72,
        hard_budget_ratio=0.86,
    ),
    EngineProfile(
        pattern="*",
        context_window=24576,
        reserve_output=3072,
        safety_margin=1024,
        soft_trigger_ratio=0.68,
        hard_budget_ratio=0.82,
    ),
)


@dataclass(frozen=True)
class ShieldConfig:
    """Top-level immutable configuration for Roloc Context Shield."""

    upstream_url: str
    host: str
    port: int
    db_path: Path
    user_agent: str
    allow_lan: bool
    llm_compact: bool
    max_overflow_retries: int
    model_cache_ttl_sec: float
    upstream_timeout_sec: float
    profiles: Tuple[EngineProfile, ...]


def _parse_bool(raw: Any, default: bool = False) -> bool:
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return default
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


def _validate_upstream_url(url: str) -> str:
    clean = str(url or "").strip().rstrip("/")
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid SHIELD_UPSTREAM_URL '{url}': must use http:// or https:// with host")
    return clean


def _is_loopback_host(host: str) -> bool:
    low = str(host or "").strip().lower()
    return low in ("127.0.0.1", "localhost", "::1")


def load_config(overrides: Optional[Mapping[str, Any]] = None) -> ShieldConfig:
    """Load, validate, and freeze ShieldConfig from env vars and optional overrides."""
    ov = dict(overrides or {})

    raw_upstream = ov.get("upstream_url", os.environ.get("SHIELD_UPSTREAM_URL", "http://127.0.0.1:8790"))
    upstream_url = _validate_upstream_url(str(raw_upstream))

    host = str(ov.get("host", os.environ.get("SHIELD_HOST", "127.0.0.1")) or "127.0.0.1").strip()
    allow_lan = _parse_bool(ov.get("allow_lan", os.environ.get("SHIELD_ALLOW_LAN")), default=False)
    if not allow_lan and not _is_loopback_host(host):
        raise ValueError(f"Refusing non-loopback host '{host}' without allow_lan=True (SHIELD_ALLOW_LAN=1)")

    raw_port = ov.get("port", os.environ.get("SHIELD_PORT", "8799"))
    try:
        port = int(raw_port)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid SHIELD_PORT '{raw_port}': expected integer 0..65535") from exc
    if port < 0 or port > 65535:
        raise ValueError(f"Invalid SHIELD_PORT {port}: expected 0..65535")

    raw_db = ov.get("db_path", os.environ.get("SHIELD_DB_PATH", str(_DEFAULT_DB_PATH)))
    db_path = Path(str(raw_db))

    user_agent = str(
        ov.get("user_agent", os.environ.get("SHIELD_USER_AGENT", "Roloc-Context-Shield/1.0"))
        or "Roloc-Context-Shield/1.0"
    ).strip()

    llm_compact = _parse_bool(ov.get("llm_compact", os.environ.get("SHIELD_LLM_COMPACT")), default=False)

    raw_retries = ov.get("max_overflow_retries", os.environ.get("SHIELD_MAX_RETRIES", "2"))
    max_overflow_retries = max(0, min(4, int(raw_retries)))

    raw_ttl = ov.get("model_cache_ttl_sec", os.environ.get("SHIELD_MODEL_CACHE_TTL", "30"))
    model_cache_ttl_sec = max(1.0, float(raw_ttl))

    raw_timeout = ov.get("upstream_timeout_sec", os.environ.get("SHIELD_UPSTREAM_TIMEOUT", "300"))
    upstream_timeout_sec = max(5.0, float(raw_timeout))

    profiles = ov.get("profiles", DEFAULT_PROFILES)
    if not isinstance(profiles, tuple):
        profiles = tuple(profiles)

    return ShieldConfig(
        upstream_url=upstream_url,
        host=host,
        port=port,
        db_path=db_path,
        user_agent=user_agent,
        allow_lan=allow_lan,
        llm_compact=llm_compact,
        max_overflow_retries=max_overflow_retries,
        model_cache_ttl_sec=model_cache_ttl_sec,
        upstream_timeout_sec=upstream_timeout_sec,
        profiles=profiles,
    )


def profile_for_model(
    config: ShieldConfig,
    model_id: str,
    live_n_ctx: Optional[int] = None,
) -> EngineProfile:
    """Resolve the active EngineProfile for a model, clamping output reservation safely."""
    low = str(model_id or "").strip().lower()
    matched: Optional[EngineProfile] = None
    fallback: Optional[EngineProfile] = None

    for prof in config.profiles:
        pat = prof.pattern.strip().lower()
        if pat == "*":
            fallback = prof
        elif pat and pat in low:
            matched = prof
            break

    chosen = matched or fallback or DEFAULT_PROFILES[-1]
    ctx = chosen.context_window
    if live_n_ctx is not None:
        try:
            parsed_ctx = int(live_n_ctx)
            if parsed_ctx >= 4096:
                ctx = parsed_ctx
        except (TypeError, ValueError):
            pass

    max_reserve = max(512, ctx // 4)
    reserve_output = min(chosen.reserve_output, max_reserve)
    safety_margin = min(chosen.safety_margin, max(256, ctx // 12))

    return replace(
        chosen,
        context_window=ctx,
        reserve_output=reserve_output,
        safety_margin=safety_margin,
    )
