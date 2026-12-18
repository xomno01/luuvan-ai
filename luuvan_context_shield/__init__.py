# -*- coding: utf-8 -*-
"""Embedded Roloc Context Shield core for server-side execution."""

from __future__ import annotations

__version__ = "1.0.0"

from .compactor import PackResult, pack_context
from .config import EngineProfile, ShieldConfig, load_config, profile_for_model
from .protocols import is_overflow_response, resolve_session_id
from .token_estimator import TokenizerCalibrator
from .vault import ContextVault, validate_artifact_id, validate_session_id

__all__ = [
    "__version__",
    "EngineProfile",
    "ShieldConfig",
    "load_config",
    "profile_for_model",
    "TokenizerCalibrator",
    "ContextVault",
    "validate_artifact_id",
    "validate_session_id",
    "PackResult",
    "pack_context",
    "is_overflow_response",
    "resolve_session_id",
]
