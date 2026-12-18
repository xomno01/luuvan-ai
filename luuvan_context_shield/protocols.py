# -*- coding: utf-8 -*-
"""Multi-protocol extract/rebuild adapters, overflow detection, and SSE usage tap."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from .anchor_extractor import content_as_text
from .vault import _SESSION_ID_RE


_OVERFLOW_KEYWORDS = (
    "exceed_context_size",
    "exceeds the available context size",
    "context_length_exceeded",
    "maximum context length",
    "context window exceeded",
    "prompt is too long",
)


def detect_protocol(path: str) -> str:
    clean = str(path or "").split("?", 1)[0].rstrip("/")
    if clean in ("/v1/chat/completions", "/v1/completions"):
        return "openai_chat"
    if clean == "/v1/responses":
        return "openai_responses"
    if clean == "/v1/messages":
        return "anthropic_messages"
    return "passthrough"


def _normalize_headers_lower(headers: Dict[str, str]) -> Dict[str, str]:
    return {str(k).lower(): str(v) for k, v in (headers or {}).items()}


def resolve_session_id(
    headers: Dict[str, str],
    body: Dict[str, Any],
    messages: List[Dict[str, Any]],
    protocol: str,
) -> str:
    """Resolve stable safe session_id from headers, metadata, or conversation prefix hash."""
    low = _normalize_headers_lower(headers)
    candidates: List[str] = [
        low.get("x-shield-session-id", ""),
        low.get("x-opencode-session-id", ""),
        low.get("x-session-id", ""),
        low.get("x-conversation-id", ""),
    ]
    meta = body.get("metadata") if isinstance(body.get("metadata"), dict) else {}
    if meta.get("session_id"):
        candidates.append(str(meta["session_id"]))
    if body.get("user"):
        candidates.append(str(body["user"]))

    for cand in candidates:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(cand).strip())[:90]
        if safe and _SESSION_ID_RE.match(safe):
            return safe

    sys_txt = ""
    first_user = ""
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "").lower()
        txt = content_as_text(m.get("content")).strip()
        if role == "system" and not sys_txt:
            sys_txt = txt[:256]
        elif role == "user" and not first_user and txt:
            first_user = txt[:512]
        if sys_txt and first_user:
            break
    digest = hashlib.sha256(f"{protocol}\n{sys_txt}\n{first_user}".encode("utf-8", errors="replace")).hexdigest()[:16]
    return f"auto_{digest}"


def _normalize_tools(raw_tools: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw_tools, list):
        return []
    return [copy.deepcopy(t) for t in raw_tools if isinstance(t, dict)]


def _extract_openai_chat(body: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw_msgs = body.get("messages")
    if not isinstance(raw_msgs, list):
        prompt = body.get("prompt")
        return [{"role": "user", "content": str(prompt)}] if prompt else []
    out: List[Dict[str, Any]] = []
    for m in raw_msgs:
        if isinstance(m, dict):
            item = copy.deepcopy(m)
            if str(item.get("role") or "").lower() == "developer":
                item["role"] = "system"
            out.append(item)
    return out


def _extract_openai_responses(body: Dict[str, Any]) -> List[Dict[str, Any]]:
    msgs: List[Dict[str, Any]] = []
    instr = str(body.get("instructions") or "").strip()
    if instr:
        msgs.append({"role": "system", "content": instr})
    raw_in = body.get("input")
    if isinstance(raw_in, str):
        msgs.append({"role": "user", "content": raw_in})
        return msgs
    if not isinstance(raw_in, list):
        return msgs

    pending_tcs: List[Dict[str, Any]] = []

    def _flush() -> None:
        nonlocal pending_tcs
        if pending_tcs:
            msgs.append({"role": "assistant", "content": "", "tool_calls": list(pending_tcs)})
            pending_tcs = []

    for item in raw_in:
        if isinstance(item, str):
            _flush()
            msgs.append({"role": "user", "content": item})
            continue
        if not isinstance(item, dict):
            continue
        itype = str(item.get("type") or "")
        if itype == "function_call":
            pending_tcs.append({
                "id": str(item.get("call_id") or item.get("id") or "call_0"),
                "type": "function",
                "function": {"name": str(item.get("name") or ""), "arguments": str(item.get("arguments") or "{}")},
            })
            continue
        if itype == "function_call_output":
            _flush()
            out_val = item.get("output")
            out_str = out_val if isinstance(out_val, str) else json.dumps(out_val, ensure_ascii=False)
            msgs.append({"role": "tool", "tool_call_id": str(item.get("call_id") or ""), "content": out_str})
            continue
        _flush()
        msgs.append({"role": str(item.get("role") or "user"), "content": copy.deepcopy(item.get("content") or "")})

    _flush()
    return msgs


def _extract_anthropic(body: Dict[str, Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    sys_val = body.get("system")
    if isinstance(sys_val, str) and sys_val.strip():
        out.append({"role": "system", "content": sys_val.strip()})
    elif isinstance(sys_val, list):
        parts = [str(b.get("text") or "") for b in sys_val if isinstance(b, dict) and b.get("text")]
        if parts:
            out.append({"role": "system", "content": "\n".join(parts).strip()})

    for m in body.get("messages") or []:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "user").lower()
        content = m.get("content")
        if isinstance(content, str) or not isinstance(content, list):
            out.append({"role": role, "content": copy.deepcopy(content if content is not None else "")})
            continue

        txt_parts: List[Dict[str, Any]] = []
        tcalls: List[Dict[str, Any]] = []
        tresults: List[Dict[str, Any]] = []
        for blk in content:
            if not isinstance(blk, dict):
                continue
            btype = str(blk.get("type") or "")
            if btype == "tool_use":
                tcalls.append({
                    "id": str(blk.get("id") or ""),
                    "type": "function",
                    "function": {"name": str(blk.get("name") or ""), "arguments": json.dumps(blk.get("input") or {}, ensure_ascii=False)},
                })
            elif btype == "tool_result":
                tresults.append({
                    "role": "tool",
                    "tool_call_id": str(blk.get("tool_use_id") or ""),
                    "content": copy.deepcopy(blk.get("content") or ""),
                })
            else:
                txt_parts.append(copy.deepcopy(blk))

        if role == "assistant":
            entry: Dict[str, Any] = {"role": "assistant", "content": txt_parts if txt_parts else ""}
            if tcalls:
                entry["tool_calls"] = tcalls
            out.append(entry)
        else:
            out.extend(tresults)
            if txt_parts or not tresults:
                out.append({"role": role, "content": txt_parts if txt_parts else ""})
    return out


def extract_internal_request(protocol: str, body: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], str]:
    """Normalize incoming protocol JSON into (internal_messages, tools, requested_model)."""
    tools = _normalize_tools(body.get("tools"))
    model_id = str(body.get("model") or "").strip()
    if protocol == "openai_responses":
        return _extract_openai_responses(body), tools, model_id
    if protocol == "anthropic_messages":
        return _extract_anthropic(body), tools, model_id
    return _extract_openai_chat(body), tools, model_id


def rebuild_protocol_body(
    protocol: str,
    original_body: Dict[str, Any],
    packed_messages: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Convert compacted internal messages back into the exact target API payload."""
    out = copy.deepcopy(original_body)

    if protocol == "openai_chat":
        if "messages" in out or "prompt" not in out:
            out["messages"] = copy.deepcopy(packed_messages)
        else:
            out["prompt"] = "\n\n".join(content_as_text(m.get("content")) for m in packed_messages if content_as_text(m.get("content")))
        return out

    if protocol == "openai_responses":
        sys_parts = [content_as_text(m.get("content")) for m in packed_messages if m.get("role") == "system" and content_as_text(m.get("content"))]
        if sys_parts:
            out["instructions"] = "\n\n".join(sys_parts)
        new_input: List[Dict[str, Any]] = []
        for m in packed_messages:
            role = str(m.get("role") or "user")
            if role == "system":
                continue
            if role == "tool":
                new_input.append({
                    "type": "function_call_output",
                    "call_id": str(m.get("tool_call_id") or ""),
                    "output": content_as_text(m.get("content")),
                })
                continue
            txt = content_as_text(m.get("content"))
            if txt:
                new_input.append({"type": "message", "role": role, "content": txt})
            for tc in m.get("tool_calls") or []:
                if isinstance(tc, dict) and isinstance(tc.get("function"), dict):
                    new_input.append({
                        "type": "function_call",
                        "call_id": str(tc.get("id") or ""),
                        "name": str(tc["function"].get("name") or ""),
                        "arguments": str(tc["function"].get("arguments") or "{}"),
                    })
        out["input"] = new_input
        return out

    if protocol == "anthropic_messages":
        sys_parts = [content_as_text(m.get("content")) for m in packed_messages if m.get("role") == "system" and content_as_text(m.get("content"))]
        if sys_parts:
            out["system"] = "\n\n".join(sys_parts)
        anthro_msgs: List[Dict[str, Any]] = []
        for m in packed_messages:
            role = str(m.get("role") or "user")
            if role == "system":
                continue
            if role == "tool":
                blk = {"type": "tool_result", "tool_use_id": str(m.get("tool_call_id") or ""), "content": content_as_text(m.get("content"))}
                if anthro_msgs and anthro_msgs[-1]["role"] == "user" and isinstance(anthro_msgs[-1]["content"], list):
                    anthro_msgs[-1]["content"].append(blk)
                else:
                    anthro_msgs.append({"role": "user", "content": [blk]})
                continue
            blocks: List[Dict[str, Any]] = []
            raw_c = m.get("content")
            if isinstance(raw_c, list):
                blocks.extend(copy.deepcopy(raw_c))
            elif isinstance(raw_c, str) and raw_c:
                blocks.append({"type": "text", "text": raw_c})
            for tc in m.get("tool_calls") or []:
                if isinstance(tc, dict) and isinstance(tc.get("function"), dict):
                    try:
                        parsed_in = json.loads(str(tc["function"].get("arguments") or "{}"))
                    except Exception:
                        parsed_in = {}
                    blocks.append({
                        "type": "tool_use",
                        "id": str(tc.get("id") or ""),
                        "name": str(tc["function"].get("name") or ""),
                        "input": parsed_in if isinstance(parsed_in, dict) else {},
                    })
            if not blocks:
                blocks.append({"type": "text", "text": ""})
            if anthro_msgs and anthro_msgs[-1]["role"] == role and isinstance(anthro_msgs[-1]["content"], list):
                anthro_msgs[-1]["content"].extend(blocks)
            else:
                anthro_msgs.append({"role": role, "content": blocks})
        out["messages"] = anthro_msgs
        return out

    return out


def is_overflow_response(status: int, body_bytes: bytes) -> Tuple[bool, str]:
    """Detect upstream HTTP 400 context-overflow errors across OpenAI/Anthropic/llama.cpp."""
    text = body_bytes.decode("utf-8", errors="replace")
    if status != 400:
        return False, text
    low = text.lower()
    return any(tok in low for tok in _OVERFLOW_KEYWORDS), text


def extract_usage_from_json(protocol: str, data: Dict[str, Any]) -> Tuple[int, int]:
    """Extract (prompt_tokens, cached_tokens) from parsed OpenAI/Anthropic JSON."""
    if not isinstance(data, dict):
        return 0, 0
    usage = data.get("usage")
    if not isinstance(usage, dict):
        resp_obj = data.get("response")
        usage = resp_obj.get("usage") if isinstance(resp_obj, dict) else None
    if not isinstance(usage, dict):
        msg_obj = data.get("message")
        usage = msg_obj.get("usage") if isinstance(msg_obj, dict) else None
    if not isinstance(usage, dict):
        return 0, 0

    pt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
    details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
    cached = int(details.get("cached_tokens") or 0) if isinstance(details, dict) else 0
    return pt, cached


class SseUsageTap:
    """Zero-copy incremental SSE frame observer extracting prompt_tokens without blocking stream."""

    def __init__(self, protocol: str) -> None:
        self.protocol = protocol
        self._buf = ""
        self.prompt_tokens = 0
        self.cached_tokens = 0

    def feed(self, chunk: bytes) -> None:
        self._buf += chunk.decode("utf-8", errors="ignore")
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            line = line.strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                obj = json.loads(payload)
            except Exception:
                continue
            pt, cached = extract_usage_from_json(self.protocol, obj)
            if pt > 0:
                self.prompt_tokens = pt
            if cached > 0:
                self.cached_tokens = cached
