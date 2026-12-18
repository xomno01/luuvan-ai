# -*- coding: utf-8 -*-
"""Deterministic pure extractors for anchors, file targets, tool folding, and recall terms."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Tuple


_FILE_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\[^\s\"'`<>|*?]+|(?<![\w/])(?:/[\w.-]+)+|[\w./\\-]+\.(?:py|js|ts|tsx|jsx|json|jsonc|yaml|yml|toml|md|html|css|sql|sh|bat|rs|go|cpp|c|h|cs|java))\b"
)
_SYMBOL_RE = re.compile(
    r"(?:^|\n)\s*(?:async\s+def|def|class|function|export\s+(?:async\s+)?function|const|struct|interface)\s+([A-Za-z_][A-Za-z0-9_]{2,64})"
)
_BACKTICK_ID_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_().:-]{2,64})`")
_ART_REF_RE = re.compile(r"\b(ctx_art_[a-f0-9]{12,32})\b")

_ERROR_LINE_RE = re.compile(
    r"(?:traceback|error:|exception:|failed|exit\s+code\s+[1-9]\d*|http\s+[45]\d\d|exceed_context_size|context_length_exceeded)",
    re.IGNORECASE,
)
_CONSTRAINT_RE = re.compile(
    r"(?:không\s+được|tuyệt\s+đối|bắt\s+buộc|đừng\s+xóa|chỉ\s+dùng|giữ\s+nguyên|must\s+not|never\s+|always\s+use|do\s+not\s+)",
    re.IGNORECASE,
)
_DECISION_RE = re.compile(
    r"(?:^|\b)(?:chốt\s+|quyết\s+định\s+|decided\s+to\s+|we\s+will\s+use\s+|switched\s+to\s+)",
    re.IGNORECASE,
)


def content_as_text(content: Any) -> str:
    """Flatten string or multimodal block list into plain searchable text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, dict):
                txt = item.get("text") or item.get("thinking") or item.get("content")
                if isinstance(txt, str) and txt:
                    parts.append(txt)
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    if content is None:
        return ""
    return str(content)


def normalize_target_path(raw: str) -> str:
    return str(raw or "").strip().strip("\"'").replace("\\", "/").lower()


def map_tool_call_targets(messages: List[Dict[str, Any]]) -> Dict[str, Tuple[str, str]]:
    """Map tool_call_id -> (tool_name, normalized_target_or_cmd) cleanly without mutation."""
    mapping: Dict[str, Tuple[str, str]] = {}
    for msg in messages:
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        for tc in msg.get("tool_calls") or []:
            if not isinstance(tc, dict):
                continue
            cid = str(tc.get("id") or "").strip()
            fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
            tname = str(fn.get("name") or tc.get("name") or "tool").strip()
            raw_args = fn.get("arguments")
            parsed_args: Dict[str, Any] = {}
            if isinstance(raw_args, dict):
                parsed_args = raw_args
            elif isinstance(raw_args, str) and raw_args.strip().startswith("{"):
                try:
                    obj = json.loads(raw_args)
                    if isinstance(obj, dict):
                        parsed_args = obj
                except Exception:
                    pass
            target = ""
            for key in ("filePath", "file_path", "path", "Path", "filename", "target", "command", "cmd"):
                val = parsed_args.get(key)
                if isinstance(val, str) and val.strip():
                    target = normalize_target_path(val) if key.lower() != "command" and key.lower() != "cmd" else val.strip()[:140]
                    break
            if cid:
                mapping[cid] = (tname, target)
    return mapping


def is_read_tool_with_path(tool_name: str, target: str) -> bool:
    if not target:
        return False
    low = str(tool_name or "").lower()
    if any(tok in low for tok in ("read", "view", "cat", "open_file", "inspect")):
        return "/" in target or "." in target
    return False


def extract_anchors(messages: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Deterministically extract critical files, symbols, errors, constraints, decisions, and goal."""
    out: List[Dict[str, str]] = []
    seen_keys: set = set()

    def _add(cat: str, text: str, source: str) -> None:
        clean = " ".join(str(text or "").split()).strip()
        if not clean or len(clean) < 3:
            return
        clipped = clean[:320]
        key = (cat, clipped.lower())
        if key not in seen_keys:
            seen_keys.add(key)
            out.append({"category": cat, "text": clipped, "source": source})

    tool_targets = map_tool_call_targets(messages)
    goal_captured = False

    for msg in messages:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "user").lower()
        txt = content_as_text(msg.get("content"))

        if role == "user" and not goal_captured and txt.strip():
            first_goal = " ".join(txt.strip().splitlines()[:2]).strip()[:240]
            _add("goal", first_goal, "user_turn_1")
            goal_captured = True

        if role == "system":
            continue

        if role == "tool":
            cid = str(msg.get("tool_call_id") or "")
            tname, tgt = tool_targets.get(cid, (str(msg.get("tool_name") or "tool"), ""))
            if tgt and is_read_tool_with_path(tname, tgt):
                _add("file", tgt, f"tool:{tname}")

        for pmatch in _FILE_PATH_RE.findall(txt[:16000]):
            if not pmatch.startswith("http"):
                _add("file", pmatch, role)

        for smatch in _SYMBOL_RE.findall(txt[:16000]):
            _add("symbol", smatch, role)

        for bmatch in _BACKTICK_ID_RE.findall(txt[:8000])[:10]:
            if "_" in bmatch or "." in bmatch or "(" in bmatch:
                _add("symbol", bmatch, role)

        for line in txt[:16000].splitlines()[:140]:
            stripped = line.strip()
            if not stripped:
                continue
            if _ERROR_LINE_RE.search(stripped):
                _add("error", stripped[:240], role)
            elif role == "user" and _CONSTRAINT_RE.search(stripped):
                _add("constraint", stripped[:260], "user")
            elif role in ("user", "assistant") and _DECISION_RE.search(stripped):
                _add("decision", stripped[:240], role)

    return out[:60]


def fold_tool_output(raw_text: str, artifact_id: str, label: str, max_chars: int = 1200) -> str:
    """Fold bloated tool output while preserving head lines, error lines, tail lines, and exact Vault ID."""
    txt = str(raw_text or "")
    blen = len(txt.encode("utf-8", errors="replace"))
    marker = f"[Vault: {artifact_id} | {label} | full {blen}B archived]"
    if len(txt) <= max_chars:
        return f"{txt}\n{marker}"

    lines = txt.splitlines()
    if len(lines) <= 12:
        head_budget = max(120, int(max_chars * 0.55))
        tail_budget = max(80, max_chars - head_budget - len(marker) - 32)
        return f"{txt[:head_budget]}\n...[middle folded]...\n{txt[-tail_budget:]}\n{marker}"

    head_lines = lines[:6]
    tail_lines = lines[-6:]
    err_lines: List[str] = []
    seen: set = set(ln.strip() for ln in head_lines + tail_lines)
    for ln in lines[6:-6]:
        st = ln.strip()
        if st and st not in seen and _ERROR_LINE_RE.search(st):
            seen.add(st)
            err_lines.append(ln[:220])
            if len(err_lines) >= 6:
                break

    parts: List[str] = ["\n".join(head_lines)]
    if err_lines:
        parts.append("...[error/key lines]...\n" + "\n".join(err_lines))
    else:
        parts.append(f"...[{len(lines) - 12} middle lines folded]...")
    parts.append("\n".join(tail_lines))
    body = "\n".join(parts)
    if len(body) > max_chars:
        body = body[: max_chars - 24] + "\n...[truncated]..."
    return f"{body}\n{marker}"


def extract_recall_terms(messages: List[Dict[str, Any]]) -> Tuple[List[str], str]:
    """Extract explicit ctx_art_* IDs and high-signal query terms from the latest user/error turn."""
    explicit_ids: List[str] = []
    chunks: List[str] = []

    for msg in reversed(messages):
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "").lower()
        txt = content_as_text(msg.get("content"))
        if role == "user":
            explicit_ids.extend(_ART_REF_RE.findall(txt))
            chunks.append(txt[:1000])
            break
        if role == "tool" and not chunks and _ERROR_LINE_RE.search(txt[:2000]):
            chunks.append(txt[:500])

    joined = "\n".join(chunks)
    tokens: List[str] = []
    for p in _FILE_PATH_RE.findall(joined):
        tokens.append(p.replace("\\", "/").rsplit("/", 1)[-1])
    for b in _BACKTICK_ID_RE.findall(joined):
        tokens.append(b)
    for ln in joined.splitlines():
        if _ERROR_LINE_RE.search(ln):
            tokens.append(ln[:160])

    if not tokens:
        tokens.append(joined[:280])

    dedup_ids = list(dict.fromkeys(explicit_ids))
    return dedup_ids, " ".join(tokens)[:400]
