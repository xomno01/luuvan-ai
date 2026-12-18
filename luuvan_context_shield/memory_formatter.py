# -*- coding: utf-8 -*-
"""Pure deterministic builders for atomic turn groups, digests, and working memory blocks."""

from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from .anchor_extractor import content_as_text
from .token_estimator import estimate_message_tokens


SHIELD_MEMORY_HEADER = "[ROLOC CONTEXT SHIELD — LOSSLESS MEMORY]"


def is_shield_memory_msg(msg: Dict[str, Any]) -> bool:
    return (
        msg.get("role") == "system"
        and content_as_text(msg.get("content")).lstrip().startswith(SHIELD_MEMORY_HEADER)
    )


def group_atomic_turns(conv: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Group assistant tool_calls together with their tool responses so pairs never orphan."""
    groups: List[List[Dict[str, Any]]] = []
    i = 0
    n = len(conv)
    while i < n:
        msg = conv[i]
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            grp = [msg]
            j = i + 1
            while j < n and conv[j].get("role") == "tool":
                grp.append(conv[j])
                j += 1
            groups.append(grp)
            i = j
            continue
        groups.append([msg])
        i += 1
    return groups


def group_tokens(group: List[Dict[str, Any]], scale: float) -> int:
    return sum(estimate_message_tokens(m, scale=scale) for m in group)


def build_digest(
    middle_groups: List[List[Dict[str, Any]]],
    prior_summary: str,
    max_chars: int = 2400,
) -> str:
    """Build deterministic high-density digest of compacted middle turns."""
    lines: List[str] = []
    if prior_summary.strip():
        lines.append("Prior summary: " + prior_summary.strip()[:900])

    user_asks: List[str] = []
    decisions: List[str] = []
    tools_used: List[str] = []
    seen_tools: set = set()

    for grp in middle_groups:
        for msg in grp:
            role = str(msg.get("role") or "").lower()
            txt = content_as_text(msg.get("content")).strip()
            if role == "user" and txt:
                head = " ".join(txt.splitlines()[:2]).strip()[:180]
                user_asks.append(f"- User: {head}")
            elif role == "assistant":
                if txt:
                    head = " ".join(txt.splitlines()[:2]).strip()[:180]
                    decisions.append(f"- Assistant: {head}")
                for tc in msg.get("tool_calls") or []:
                    if isinstance(tc, dict) and isinstance(tc.get("function"), dict):
                        fn = str(tc["function"].get("name") or "")
                        if fn and fn not in seen_tools:
                            seen_tools.add(fn)
                            tools_used.append(fn)
            elif role == "tool":
                tname = str(msg.get("tool_name") or "tool")
                first_ln = next((ln.strip() for ln in txt.splitlines() if ln.strip()), "")[:110]
                tag = f"{tname}({first_ln})" if first_ln else tname
                if tag not in seen_tools:
                    seen_tools.add(tag)
                    tools_used.append(tag)

    if user_asks:
        lines.append("Middle requests:\n" + "\n".join(user_asks[-6:]))
    if decisions:
        lines.append("Progress & outputs:\n" + "\n".join(decisions[-6:]))
    if tools_used:
        lines.append("Tools run: " + ", ".join(tools_used[-10:]))

    digest = "\n".join(lines).strip()
    return digest[:max_chars] if digest else "Earlier conversation turns archived in vault."


def format_memory_block(
    anchors: List[Dict[str, Any]],
    summary_text: str,
    recalls: List[Dict[str, Any]],
    max_summary_chars: int = 2400,
    include_recalls: bool = True,
) -> str:
    """Render deterministic KV-stable Working Memory block without volatile timestamps."""
    lines: List[str] = [SHIELD_MEMORY_HEADER]

    pinned = [a for a in anchors if a.get("pinned")]
    goals = [a for a in anchors if not a.get("pinned") and a.get("category") == "goal"]
    decisions = [a for a in anchors if not a.get("pinned") and a.get("category") in ("decision", "constraint")]
    files = [a for a in anchors if not a.get("pinned") and a.get("category") == "file"]
    symbols = [a for a in anchors if not a.get("pinned") and a.get("category") == "symbol"]
    errors = [a for a in anchors if not a.get("pinned") and a.get("category") == "error"]

    if pinned:
        lines.append("Pinned invariants:")
        for item in pinned[:12]:
            lines.append(f"- [{item.get('category', 'constraint')}] {item.get('text', '')}")
    if goals:
        lines.append("Active goal: " + goals[-1].get("text", ""))
    if decisions:
        lines.append("Constraints & decisions:")
        for d in decisions[:8]:
            lines.append(f"- {d.get('text', '')}")
    if files:
        lines.append("Touched files: " + ", ".join(f.get("text", "") for f in files[:12]))
    if symbols:
        lines.append("Key symbols: " + ", ".join(s.get("text", "") for s in symbols[:10]))
    if errors:
        lines.append("Observed errors:")
        for e in errors[:5]:
            lines.append(f"- {e.get('text', '')}")

    if summary_text.strip() and max_summary_chars > 0:
        lines.append("Compacted middle checkpoint:\n" + summary_text.strip()[:max_summary_chars])

    if include_recalls and recalls:
        lines.append("Recalled verbatim snippets:")
        for rec in recalls[:3]:
            ref = rec.get("ref_id", "vault")
            snippet = str(rec.get("excerpt") or "").strip()[:750]
            if snippet:
                lines.append(f"[Vault Recall: {ref} | {rec.get('title', '')}]\n{snippet}")

    return "" if len(lines) == 1 else "\n".join(lines)


def assemble_messages(
    leading_system: List[Dict[str, Any]],
    memory_text: str,
    first_user_msg: Optional[Dict[str, Any]],
    recent_groups: List[List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = [copy.deepcopy(m) for m in leading_system]
    if memory_text:
        out.append({"role": "system", "content": memory_text})
    if first_user_msg is not None:
        out.append(copy.deepcopy(first_user_msg))
    for grp in recent_groups:
        for m in grp:
            out.append(copy.deepcopy(m))
    return out
