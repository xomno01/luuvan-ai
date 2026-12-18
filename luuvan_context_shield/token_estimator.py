# -*- coding: utf-8 -*-
"""Code/Vietnamese-aware token estimation and self-calibrating model ratio learner."""

from __future__ import annotations

import json
import re
import threading
from typing import Any, Dict, List, Optional, Tuple


_CODE_PUNCT_RE = re.compile(r"[{}\[\]().,;:=<>+\-*/&|^~!@#$%\\`'\"/?]")
_OVERFLOW_PATTERNS: Tuple[re.Pattern, ...] = (
    re.compile(r"request\s*\(?\s*(\d+)\s*tokens?\s*\)?\s*exceeds?\s*(?:the\s*)?(?:available\s*)?context\s*size\s*\(?\s*(\d+)\s*tokens?\s*\)?", re.IGNORECASE),
    re.compile(r"maximum\s*context\s*length\s*(?:is|of)\s*(\d+)\s*tokens?.*?(?:requested|received|has)\s*(\d+)\s*tokens?", re.IGNORECASE),
    re.compile(r"context\s*length\s*exceeded.*?(\d+)\s*/\s*(\d+)", re.IGNORECASE),
)

_MIN_SCALE = 0.75
_MAX_SCALE = 1.85
_EMA_ALPHA = 0.35


def estimate_text_tokens(text: str, scale: float = 1.0) -> int:
    """Estimate token count for mixed English, Vietnamese, and source code text."""
    if not text:
        return 0
    non_ascii = 0
    ascii_cnt = 0
    for ch in text:
        if ord(ch) > 127:
            non_ascii += 1
        else:
            ascii_cnt += 1

    punct_cnt = len(_CODE_PUNCT_RE.findall(text))
    plain_ascii = max(0, ascii_cnt - punct_cnt)

    # Code punctuation tokenizes densely (~2.2 chars/token), UTF-8 Vietnamese (~1.85), plain ASCII (~3.8)
    raw_tokens = (plain_ascii / 3.8) + (punct_cnt / 2.2) + (non_ascii / 1.85)
    scaled = raw_tokens * max(_MIN_SCALE, min(_MAX_SCALE, float(scale)))
    return max(1, int(round(scaled)))


def _content_to_token_estimate(content: Any, scale: float) -> int:
    if isinstance(content, str):
        return estimate_text_tokens(content, scale=scale)
    if isinstance(content, list):
        total = 0
        for part in content:
            if not isinstance(part, dict):
                total += estimate_text_tokens(str(part or ""), scale=scale)
                continue
            ptype = str(part.get("type") or "").lower()
            if ptype in ("text", "input_text", "output_text", "thinking"):
                txt = part.get("text") if "text" in part else part.get("thinking", "")
                total += estimate_text_tokens(str(txt or ""), scale=scale)
            elif ptype in ("image_url", "input_image", "image"):
                total += 256
            elif ptype == "tool_use":
                total += estimate_text_tokens(str(part.get("name") or ""), scale=scale)
                try:
                    inp_s = json.dumps(part.get("input") or {}, ensure_ascii=False)
                except TypeError:
                    inp_s = str(part.get("input") or "")
                total += estimate_text_tokens(inp_s, scale=scale) + 6
            elif ptype == "tool_result":
                total += _content_to_token_estimate(part.get("content", ""), scale=scale) + 6
            else:
                total += estimate_text_tokens(str(part), scale=scale)
        return total
    if content is None:
        return 0
    return estimate_text_tokens(str(content), scale=scale)


def estimate_message_tokens(msg: Any, scale: float = 1.0) -> int:
    """Estimate token count for a single chat message including framing & tool_calls."""
    if not isinstance(msg, dict):
        return 6 + estimate_text_tokens(str(msg or ""), scale=scale)

    total = 6
    total += _content_to_token_estimate(msg.get("content"), scale=scale)

    if msg.get("reasoning_content"):
        total += estimate_text_tokens(str(msg.get("reasoning_content")), scale=scale)
    if msg.get("name"):
        total += estimate_text_tokens(str(msg.get("name")), scale=scale) + 2
    if msg.get("tool_name"):
        total += estimate_text_tokens(str(msg.get("tool_name")), scale=scale) + 2
    if msg.get("tool_call_id"):
        total += 4

    tcalls = msg.get("tool_calls")
    if isinstance(tcalls, list) and tcalls:
        try:
            tc_str = json.dumps(tcalls, ensure_ascii=False)
        except TypeError:
            tc_str = str(tcalls)
        total += estimate_text_tokens(tc_str, scale=scale) + (4 * len(tcalls))

    imgs = msg.get("images")
    if isinstance(imgs, list) and imgs:
        total += 256 * len(imgs)

    return total


def estimate_messages_tokens(messages: Any, scale: float = 1.0) -> int:
    """Estimate total tokens across a sequence of chat messages."""
    if isinstance(messages, str):
        return estimate_text_tokens(messages, scale=scale)
    if not isinstance(messages, list):
        return 0
    return sum(estimate_message_tokens(m, scale=scale) for m in messages)


def estimate_tools_tokens(tools: Any, scale: float = 1.0) -> int:
    """Estimate prompt budget consumed by OpenAI/Anthropic/Responses tool JSON schemas."""
    if not isinstance(tools, list) or not tools:
        return 0
    try:
        serialized = json.dumps(tools, ensure_ascii=False)
    except TypeError:
        serialized = str(tools)
    return estimate_text_tokens(serialized, scale=scale) + (8 * len(tools))


def parse_overflow_metrics(error_text: str) -> Tuple[Optional[int], Optional[int]]:
    """Extract (request_tokens, available_ctx) from upstream overflow errors."""
    txt = str(error_text or "")
    for idx, pat in enumerate(_OVERFLOW_PATTERNS):
        m = pat.search(txt)
        if not m:
            continue
        first_num = int(m.group(1))
        second_num = int(m.group(2))
        # Pattern 1 reads: "maximum context length is <ctx> ... requested <req>"
        if idx == 1:
            return second_num, first_num
        return first_num, second_num
    return None, None


class TokenizerCalibrator:
    """Thread-safe self-calibrating per-model scale learner backed optionally by ContextVault."""

    def __init__(self, vault: Any = None) -> None:
        self._lock = threading.RLock()
        self._vault = vault
        self._cache: Dict[str, Tuple[float, Optional[int], int]] = {}
        if vault is not None:
            try:
                for row in vault.list_calibrations():
                    mid = str(row.get("model_id") or "")
                    if mid:
                        self._cache[mid] = (
                            float(row.get("scale_factor") or 1.0),
                            row.get("known_n_ctx"),
                            int(row.get("samples") or 0),
                        )
            except Exception:
                pass

    def _canonical_model(self, model_id: str) -> str:
        clean = str(model_id or "default").strip().lower()
        return clean or "default"

    def get_scale(self, model_id: str) -> float:
        key = self._canonical_model(model_id)
        with self._lock:
            entry = self._cache.get(key)
            return entry[0] if entry is not None else 1.0

    def get_known_n_ctx(self, model_id: str) -> Optional[int]:
        key = self._canonical_model(model_id)
        with self._lock:
            entry = self._cache.get(key)
            return entry[1] if entry is not None else None

    def snapshot(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return {
                mid: {"scale_factor": round(val[0], 4), "known_n_ctx": val[1], "samples": val[2]}
                for mid, val in self._cache.items()
            }

    def observe_usage(self, model_id: str, est_tokens: int, real_prompt_tokens: int) -> float:
        """Update model scale via bounded EMA when real prompt_tokens from upstream arrives."""
        key = self._canonical_model(model_id)
        if est_tokens < 100 or real_prompt_tokens < 100:
            return self.get_scale(key)
        with self._lock:
            cur_scale, known_ctx, samples = self._cache.get(key, (1.0, None, 0))
            base_est = max(1.0, float(est_tokens) / max(_MIN_SCALE, cur_scale))
            observed_ratio = max(_MIN_SCALE, min(_MAX_SCALE, float(real_prompt_tokens) / base_est))
            new_scale = observed_ratio if samples == 0 else ((1.0 - _EMA_ALPHA) * cur_scale) + (_EMA_ALPHA * observed_ratio)
            new_scale = round(max(_MIN_SCALE, min(_MAX_SCALE, new_scale)), 4)
            new_samples = samples + 1
            self._cache[key] = (new_scale, known_ctx, new_samples)
            self._persist_locked(key, new_scale, known_ctx, new_samples)
            return new_scale

    def observe_overflow(self, model_id: str, est_tokens: int, error_text: str) -> Tuple[float, Optional[int]]:
        """Immediately scale up estimator and record exact upstream n_ctx on HTTP 400 overflow."""
        key = self._canonical_model(model_id)
        req_toks, avail_ctx = parse_overflow_metrics(error_text)
        with self._lock:
            cur_scale, known_ctx, samples = self._cache.get(key, (1.0, None, 0))
            new_ctx = avail_ctx if (avail_ctx is not None and avail_ctx >= 4096) else known_ctx
            if req_toks is not None and req_toks > 0:
                base_est = max(1.0, float(est_tokens) / max(_MIN_SCALE, cur_scale))
                target_scale = (float(req_toks) / base_est) * 1.05
                new_scale = max(cur_scale, target_scale)
            else:
                new_scale = cur_scale * 1.15
            new_scale = round(max(_MIN_SCALE, min(_MAX_SCALE, new_scale)), 4)
            new_samples = samples + 1
            self._cache[key] = (new_scale, new_ctx, new_samples)
            self._persist_locked(key, new_scale, new_ctx, new_samples)
            return new_scale, new_ctx

    def _persist_locked(self, model_id: str, scale: float, known_n_ctx: Optional[int], samples: int) -> None:
        if self._vault is None:
            return
        try:
            self._vault.save_calibration(model_id, scale, known_n_ctx, samples)
        except Exception:
            pass
