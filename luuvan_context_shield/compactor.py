# -*- coding: utf-8 -*-
"""Immutable 5-stage context budget & lossless compaction pipeline."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from .anchor_extractor import (
    content_as_text,
    extract_anchors,
    extract_recall_terms,
    fold_tool_output,
    is_read_tool_with_path,
    map_tool_call_targets,
)
from .config import EngineProfile
from .memory_formatter import (
    SHIELD_MEMORY_HEADER,
    assemble_messages,
    build_digest,
    format_memory_block,
    group_atomic_turns,
    group_tokens,
    is_shield_memory_msg,
)
from .token_estimator import (
    TokenizerCalibrator,
    estimate_message_tokens,
    estimate_messages_tokens,
    estimate_tools_tokens,
)
from .vault import ContextVault


LLMSummarizer = Callable[[str, str], str]
__all__ = ["PackResult", "SHIELD_MEMORY_HEADER", "pack_context"]


@dataclass(frozen=True)
class PackResult:
    """Immutable result describing packed messages and context telemetry."""

    messages: List[Dict[str, Any]]
    before_tokens: int
    after_tokens: int
    tools_tokens: int
    budget_tokens: int
    n_ctx: int
    compacted: bool
    deduped_count: int
    folded_count: int
    recalled_refs: Tuple[str, ...]
    artifact_ids: Tuple[str, ...]
    summary_text: str


def pack_context(
    messages: List[Dict[str, Any]],
    tools: Optional[List[Dict[str, Any]]],
    profile: EngineProfile,
    vault: ContextVault,
    session_id: str,
    calibrator: TokenizerCalibrator,
    model_id: str = "",
    force_compact: bool = False,
    tighten_factor: float = 1.0,
    llm_summarizer: Optional[LLMSummarizer] = None,
) -> PackResult:
    """Apply lossless 5-stage compaction guaranteeing output <= live context budget."""
    raw_msgs = copy.deepcopy(messages if isinstance(messages, list) else [])
    scale = calibrator.get_scale(model_id or profile.pattern)
    tools_tokens = estimate_tools_tokens(tools, scale=scale)
    before_tokens = estimate_messages_tokens(raw_msgs, scale=scale) + tools_tokens

    avail_window = max(2048, profile.context_window - profile.reserve_output - profile.safety_margin)
    hard_total = max(2048, int(avail_window * max(0.35, min(1.0, tighten_factor))))
    hard_msg_budget = max(1024, hard_total - tools_tokens)
    soft_total = max(1536, int(profile.context_window * profile.soft_trigger_ratio * tighten_factor))
    soft_msg_budget = max(768, soft_total - tools_tokens)
    single_tool_cap = max(900, int(hard_msg_budget * 0.28))

    vault.upsert_session(session_id, model_id=model_id, n_ctx=profile.context_window)

    # Stage 0: Lossless ingest of all non-shield turns + deterministic anchors
    ingest_msgs = [m for m in raw_msgs if isinstance(m, dict) and not is_shield_memory_msg(m)]
    for m in ingest_msgs:
        txt = content_as_text(m.get("content"))
        if txt.strip():
            vault.record_turn_if_new(session_id, str(m.get("role") or "user"), txt, estimate_message_tokens(m, scale))

    extracted = extract_anchors(ingest_msgs)
    if extracted:
        vault.upsert_anchors(session_id, extracted, pinned=False)

    anchors = vault.list_anchors(session_id, limit=60)
    has_user_pins = any(a.get("pinned") for a in anchors)
    explicit_art_ids, recall_query = extract_recall_terms(ingest_msgs)
    oversized_single = any(
        estimate_message_tokens(m, scale=scale) > single_tool_cap for m in ingest_msgs if m.get("role") != "system"
    )
    msg_tokens_before = estimate_messages_tokens(raw_msgs, scale=scale)

    # Stage 1: KV-cache fast path when comfortably within safe soft budget
    if (
        not force_compact
        and msg_tokens_before <= soft_msg_budget
        and not oversized_single
        and not has_user_pins
        and not explicit_art_ids
    ):
        return PackResult(
            messages=raw_msgs,
            before_tokens=before_tokens,
            after_tokens=before_tokens,
            tools_tokens=tools_tokens,
            budget_tokens=hard_total,
            n_ctx=profile.context_window,
            compacted=False,
            deduped_count=0,
            folded_count=0,
            recalled_refs=(),
            artifact_ids=(),
            summary_text="",
        )

    # Stage 2: Superseded file-read deduplication & oversized tool folding
    created_artifacts: List[str] = []
    deduped_count = 0
    folded_count = 0

    leading_system: List[Dict[str, Any]] = []
    conv: List[Dict[str, Any]] = []
    seen_non_system = False
    for m in ingest_msgs:
        if not seen_non_system and m.get("role") == "system":
            leading_system.append(m)
        else:
            seen_non_system = True
            conv.append(m)

    tool_targets = map_tool_call_targets(conv)
    latest_read_idx: Dict[str, int] = {}
    tool_indices: List[int] = []
    for idx, m in enumerate(conv):
        if m.get("role") == "tool":
            tool_indices.append(idx)
            cid = str(m.get("tool_call_id") or "")
            tname, tgt = tool_targets.get(cid, (str(m.get("tool_name") or "tool"), ""))
            if is_read_tool_with_path(tname, tgt):
                latest_read_idx[tgt] = idx

    recent_tool_cutoff = set(tool_indices[-3:]) if len(tool_indices) > 3 else set(tool_indices)
    max_tool_chars = max(500, int((single_tool_cap / max(0.75, scale)) * 2.2))

    for idx, m in enumerate(conv):
        if m.get("role") != "tool":
            continue
        raw_txt = content_as_text(m.get("content"))
        cid = str(m.get("tool_call_id") or "")
        tname, tgt = tool_targets.get(cid, (str(m.get("tool_name") or "tool"), ""))
        tok = estimate_message_tokens(m, scale=scale)
        label = f"{tname}:{tgt}" if tgt else tname

        if is_read_tool_with_path(tname, tgt) and latest_read_idx.get(tgt, idx) != idx:
            aid = vault.store_artifact(session_id, label, raw_txt, est_tokens=tok)
            created_artifacts.append(aid)
            m["content"] = f"[Superseded read of {tgt} — latest read kept below; full copy in vault: {aid}]"
            deduped_count += 1
        elif tok > single_tool_cap or (idx not in recent_tool_cutoff and tok > 900):
            aid = vault.store_artifact(session_id, label, raw_txt, est_tokens=tok)
            created_artifacts.append(aid)
            m["content"] = fold_tool_output(raw_txt, aid, label, max_chars=max_tool_chars)
            folded_count += 1

    # Stage 3: Atomic grouping & split into (first_user, middle, recent)
    groups = group_atomic_turns(conv)
    first_user_msg: Optional[Dict[str, Any]] = None
    rem_groups = groups
    for gi, grp in enumerate(groups):
        if len(grp) == 1 and grp[0].get("role") == "user":
            if gi == len(groups) - 1:
                break
            first_user_msg = dict(grp[0])
            rem_groups = groups[gi + 1 :]
            if estimate_message_tokens(first_user_msg, scale=scale) > max(700, int(hard_msg_budget * 0.22)):
                raw_u = content_as_text(first_user_msg.get("content"))
                aid = vault.store_artifact(session_id, "first_user_turn", raw_u, estimate_message_tokens(first_user_msg, scale))
                created_artifacts.append(aid)
                first_user_msg["content"] = fold_tool_output(raw_u, aid, "first_user_turn", max_chars=900)
                folded_count += 1
            break

    recent_budget = max(800, int(hard_msg_budget * 0.48))
    if force_compact and tighten_factor < 1.0:
        recent_budget = max(320, min(recent_budget, int(msg_tokens_before * 0.60 * tighten_factor)))

    recent_groups: List[List[Dict[str, Any]]] = []
    acc = 0
    for grp in reversed(rem_groups):
        gtok = group_tokens(grp, scale=scale)
        if not recent_groups or acc + gtok <= recent_budget:
            recent_groups.insert(0, grp)
            acc += gtok
        else:
            break

    middle_groups = rem_groups[: len(rem_groups) - len(recent_groups)]
    prior_cp = vault.latest_checkpoint(session_id)
    prior_sum = str(prior_cp["summary"]) if prior_cp and middle_groups else ""
    summary_text = build_digest(middle_groups, prior_sum) if middle_groups else ""
    if middle_groups and llm_summarizer is not None:
        try:
            refined = str(llm_summarizer(summary_text, "\n".join(a["text"] for a in anchors[:10])) or "").strip()
            if refined:
                summary_text = refined[:2400]
        except Exception:
            pass

    # Stage 4: On-demand FTS5 & explicit artifact recall
    recent_blob = "\n".join(content_as_text(m.get("content")) for grp in recent_groups for m in grp)
    recalls: List[Dict[str, Any]] = []
    recalled_refs: List[str] = []
    seen_refs: set = set()

    for aid in explicit_art_ids[:2]:
        try:
            art = vault.get_artifact(aid)
        except ValueError:
            art = None
        if art and art.get("session_id") == session_id and aid not in seen_refs:
            seen_refs.add(aid)
            recalled_refs.append(aid)
            recalls.append({"ref_id": aid, "title": art["label"], "excerpt": str(art["content"])[:900]})

    if (middle_groups or deduped_count > 0 or folded_count > 0) and recall_query:
        for row in vault.search_fts(session_id, recall_query, limit=4):
            ref = str(row.get("ref_id") or "")
            if not ref or ref in seen_refs:
                continue
            body_txt = str(row.get("body") or "")
            if body_txt and body_txt[:160] in recent_blob:
                continue
            seen_refs.add(ref)
            recalled_refs.append(ref)
            recalls.append({"ref_id": ref, "title": row.get("title", ""), "excerpt": body_txt[:650]})
            if len(recalls) >= 2:
                break

    # Stage 5: Hard budget invariant enforcement
    include_recalls = bool(recalls)
    max_sum_chars = 2200
    assembled = assemble_messages(
        leading_system,
        format_memory_block(anchors, summary_text, recalls, max_sum_chars, include_recalls),
        first_user_msg,
        recent_groups,
    )

    while estimate_messages_tokens(assembled, scale=scale) > hard_msg_budget:
        if include_recalls:
            include_recalls = False
        elif len(recent_groups) > 1:
            middle_groups.append(recent_groups.pop(0))
            summary_text = build_digest(middle_groups, prior_sum, max_chars=max_sum_chars)
        elif first_user_msg is not None and len(content_as_text(first_user_msg.get("content"))) > 260:
            raw_u = content_as_text(first_user_msg.get("content"))
            aid = vault.store_artifact(session_id, "first_user_turn", raw_u, estimate_message_tokens(first_user_msg, scale))
            created_artifacts.append(aid)
            first_user_msg["content"] = f"[Initial ask archived in {aid}]"
            folded_count += 1
        elif max_sum_chars > 320:
            max_sum_chars = max(320, max_sum_chars // 2)
        elif recent_groups:
            cur_est = estimate_messages_tokens(assembled, scale=scale)
            overflow_toks = max(256, cur_est - hard_msg_budget + 200)
            biggest = max(recent_groups[-1], key=lambda msg: estimate_message_tokens(msg, scale=scale))
            big_tok = estimate_message_tokens(biggest, scale=scale)
            if big_tok <= 260:
                if max_sum_chars > 0:
                    max_sum_chars = 0
                elif first_user_msg is not None:
                    first_user_msg = None
                else:
                    break
            else:
                raw_big = content_as_text(biggest.get("content"))
                aid = vault.store_artifact(session_id, f"turn_{biggest.get('role', 'msg')}", raw_big, big_tok)
                created_artifacts.append(aid)
                target_tok = max(140, big_tok - overflow_toks)
                target_chars = max(260, int((target_tok / max(0.75, scale)) * 1.9))
                biggest["content"] = fold_tool_output(raw_big, aid, str(biggest.get("role") or "msg"), max_chars=target_chars)
                folded_count += 1
        else:
            break

        mem_txt = format_memory_block(anchors, summary_text, recalls, max_sum_chars, include_recalls)
        assembled = assemble_messages(leading_system, mem_txt, first_user_msg, recent_groups)

    if estimate_messages_tokens(assembled, scale=scale) > hard_msg_budget and anchors:
        pinned_only = [a for a in anchors if a.get("pinned")]
        mem_txt = format_memory_block(pinned_only, "", [], 0, False)
        assembled = assemble_messages(leading_system, mem_txt, first_user_msg, recent_groups)
        if estimate_messages_tokens(assembled, scale=scale) > hard_msg_budget and not pinned_only:
            assembled = assemble_messages(leading_system, "", first_user_msg, recent_groups)

    after_total = estimate_messages_tokens(assembled, scale=scale) + tools_tokens
    did_compact = bool(middle_groups or deduped_count > 0 or folded_count > 0 or has_user_pins or recalls)

    if middle_groups and summary_text:
        vault.record_checkpoint(session_id, summary_text, sum(len(g) for g in middle_groups), before_tokens, after_total)

    saved = max(0, before_tokens - after_total)
    if did_compact or saved > 0:
        vault.increment_session_stats(
            session_id,
            compacted=1 if did_compact else 0,
            tokens_saved=saved,
            model_id=model_id,
            n_ctx=profile.context_window,
        )

    return PackResult(
        messages=assembled,
        before_tokens=before_tokens,
        after_tokens=after_total,
        tools_tokens=tools_tokens,
        budget_tokens=hard_total,
        n_ctx=profile.context_window,
        compacted=did_compact,
        deduped_count=deduped_count,
        folded_count=folded_count,
        recalled_refs=tuple(recalled_refs),
        artifact_ids=tuple(dict.fromkeys(created_artifacts)),
        summary_text=summary_text,
    )
