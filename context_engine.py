"""3-Tier Lossless Long-Context Memory & Session Ledger for Roloc AI."""

from __future__ import annotations

from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import re
import threading

import dot_engine

SID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
AUTO_COMPACT_TOKEN_THRESHOLD = 36_000
MAX_PINNED_FACTS = 50
MAX_DECISIONS = 40
MAX_TOUCHED_FILES = 40
BLOATED_TOOL_BYTES = 4096
BLOATED_TOOL_AGE_MSGS = 6
OLLAMA_COMPACT_TIMEOUT_SEC = 25
_COMPACT_PREFIX = "[Tóm tắt ngữ cảnh đã nén"
_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/]|[./])?[A-Za-z0-9_.-]+(?:[\\/][A-Za-z0-9_.-]+)*"
    r"\.(?:py|js|mjs|ts|tsx|jsx|html|css|json|md|txt|sql|yml|yaml|sh|csv|pdf|docx|xlsx)\b"
)
_STORE_LOCK = threading.Lock()


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def validate_session_id(sid: str | None) -> str:
    """Validate and normalize session ID (alphanumeric, _ or -, max 64 chars)."""
    clean = str(sid if sid is not None else "default").strip() or "default"
    if not SID_RE.match(clean):
        raise ValueError("Mã phiên (session_id) chỉ gồm a-z, A-Z, 0-9, _ hoặc - (1-64 ký tự).")
    return clean


def _sessions_dir() -> Path:
    d = dot_engine.get_data_dir() / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _session_path(safe_sid: str) -> Path:
    sdir = _sessions_dir().resolve()
    target = (sdir / f"{safe_sid}.json").resolve()
    if not target.is_relative_to(sdir):
        raise ValueError("Đường dẫn phiên không hợp lệ.")
    return target


def _empty_ledger(safe_sid: str) -> dict:
    return {
        "session_id": safe_sid,
        "pinned_facts": [],
        "decisions": [],
        "touched_files": [],
        "active_goal": "",
        "active_plan": [],
        "compacted_summary": "",
        "compacted_turn_count": 0,
        "updated_at": "",
    }


def _normalize_ledger(safe_sid: str, raw: object) -> dict:
    base = _empty_ledger(safe_sid)
    if not isinstance(raw, dict):
        return base
    if isinstance(raw.get("pinned_facts"), list):
        facts: list[dict] = []
        for item in raw["pinned_facts"][:MAX_PINNED_FACTS]:
            if isinstance(item, dict) and str(item.get("text") or "").strip():
                facts.append({
                    "text": str(item["text"]).strip()[:1000],
                    "category": str(item.get("category") or "constraint").strip().lower()[:40] or "constraint",
                    "ts": str(item.get("ts") or ""),
                })
        base["pinned_facts"] = facts
    if isinstance(raw.get("decisions"), list):
        decs: list[dict] = []
        for item in raw["decisions"][:MAX_DECISIONS]:
            if isinstance(item, dict) and str(item.get("text") or "").strip():
                decs.append({"text": str(item["text"]).strip()[:1000], "ts": str(item.get("ts") or "")})
            elif isinstance(item, str) and item.strip():
                decs.append({"text": item.strip()[:1000], "ts": ""})
        base["decisions"] = decs
    if isinstance(raw.get("touched_files"), list):
        seen_f: set[str] = set()
        tfiles: list[str] = []
        for p in raw["touched_files"]:
            ps = str(p or "").strip()[:240]
            if ps and ps not in seen_f:
                seen_f.add(ps)
                tfiles.append(ps)
        base["touched_files"] = tfiles[-MAX_TOUCHED_FILES:]
    base["active_goal"] = str(raw.get("active_goal") or "").strip()[:240]
    if isinstance(raw.get("active_plan"), list):
        plan: list[dict] = []
        for st in raw["active_plan"][:12]:
            if isinstance(st, dict) and str(st.get("title") or "").strip():
                status = st.get("status") if st.get("status") in ("pending", "in_progress", "done", "failed") else "pending"
                plan.append({"title": str(st["title"]).strip()[:160], "status": status})
        base["active_plan"] = plan
    base["compacted_summary"] = str(raw.get("compacted_summary") or "").strip()[:8000]
    try:
        base["compacted_turn_count"] = max(0, int(raw.get("compacted_turn_count") or 0))
    except (TypeError, ValueError):
        base["compacted_turn_count"] = 0
    base["updated_at"] = str(raw.get("updated_at") or "")
    return base


def _read_ledger_locked(safe_sid: str) -> dict:
    p = _session_path(safe_sid)
    if not p.is_file():
        return _empty_ledger(safe_sid)
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        raw = {}
    return _normalize_ledger(safe_sid, raw)


def _write_ledger_atomic_locked(safe_sid: str, state: dict) -> dict:
    p = _session_path(safe_sid)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    clean = _normalize_ledger(safe_sid, state)
    tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)
    return clean


def get_session_state(sid: str) -> dict:
    """Return full session ledger JSON dict for validated sid."""
    safe_sid = validate_session_id(sid)
    with _STORE_LOCK:
        state = _read_ledger_locked(safe_sid)
    out = dict(state)
    out["ok"] = True
    return out


def pin_fact(sid: str, fact: str, category: str = "constraint") -> dict:
    """Pin an immutable fact/constraint/decision to the session ledger."""
    safe_sid = validate_session_id(sid)
    clean_fact = str(fact or "").strip()[:1000]
    clean_cat = str(category or "constraint").strip().lower()[:40] or "constraint"
    if not clean_fact:
        return {"ok": False, "error": "Nội dung cần ghim (fact) không được trống."}

    now = _utc_iso()
    with _STORE_LOCK:
        state = _read_ledger_locked(safe_sid)
        facts = state["pinned_facts"]
        hit = next((f for f in facts if f["text"].lower() == clean_fact.lower()), None)
        if hit is not None:
            hit["text"] = clean_fact
            hit["category"] = clean_cat
            hit["ts"] = now
            entry = dict(hit)
        else:
            entry = {"text": clean_fact, "category": clean_cat, "ts": now}
            facts.append(entry)
            state["pinned_facts"] = facts[-MAX_PINNED_FACTS:]

        if clean_cat == "decision":
            decs = state["decisions"]
            if not any(d["text"].lower() == clean_fact.lower() for d in decs):
                decs.append({"text": clean_fact, "ts": now})
                state["decisions"] = decs[-MAX_DECISIONS:]

        state["updated_at"] = now
        saved = _write_ledger_atomic_locked(safe_sid, state)

    saved_resp = dict(saved)
    saved_resp["ok"] = True
    return {
        "ok": True,
        "session_id": safe_sid,
        "fact": entry,
        "pinned_facts": saved["pinned_facts"],
        "state": saved_resp,
    }


def unpin_fact(sid: str, idx: int) -> dict:
    """Remove a pinned fact by 0-based index from the session ledger."""
    safe_sid = validate_session_id(sid)
    try:
        index = int(idx)
    except (TypeError, ValueError):
        return {"ok": False, "error": "Chỉ số mục ghim không hợp lệ."}

    with _STORE_LOCK:
        state = _read_ledger_locked(safe_sid)
        facts = state["pinned_facts"]
        if index < 0 or index >= len(facts):
            return {"ok": False, "error": f"Không tìm thấy mục ghim tại vị trí {index}."}
        removed = facts.pop(index)
        state["updated_at"] = _utc_iso()
        saved = _write_ledger_atomic_locked(safe_sid, state)

    saved_resp = dict(saved)
    saved_resp["ok"] = True
    return {
        "ok": True,
        "session_id": safe_sid,
        "removed": removed,
        "pinned_facts": saved["pinned_facts"],
        "state": saved_resp,
    }


def record_touched_file(sid: str, path: str) -> dict:
    """Track a file created or edited in the session ledger (deduplicated MRU)."""
    safe_sid = validate_session_id(sid)
    clean_path = str(path or "").replace("\\", "/").strip()[:240]
    if not clean_path:
        return get_session_state(safe_sid)

    with _STORE_LOCK:
        state = _read_ledger_locked(safe_sid)
        files = [f for f in state["touched_files"] if f != clean_path]
        files.append(clean_path)
        state["touched_files"] = files[-MAX_TOUCHED_FILES:]
        state["updated_at"] = _utc_iso()
        saved = _write_ledger_atomic_locked(safe_sid, state)
    out = dict(saved)
    out["ok"] = True
    return out


def update_plan_state(sid: str, goal: str, steps: list) -> dict:
    """Persist active goal & Cowork checklist steps in the session ledger."""
    safe_sid = validate_session_id(sid)
    clean_goal = str(goal or "").strip()[:240]
    raw_steps = steps if isinstance(steps, list) else []
    clean_steps: list[dict] = []
    for st in raw_steps[:12]:
        if isinstance(st, dict) and str(st.get("title") or "").strip():
            status = st.get("status") if st.get("status") in ("pending", "in_progress", "done", "failed") else "pending"
            clean_steps.append({"title": str(st["title"]).strip()[:160], "status": status})

    with _STORE_LOCK:
        state = _read_ledger_locked(safe_sid)
        if clean_goal:
            state["active_goal"] = clean_goal
        state["active_plan"] = clean_steps
        state["updated_at"] = _utc_iso()
        saved = _write_ledger_atomic_locked(safe_sid, state)
    out = dict(saved)
    out["ok"] = True
    return out


def clear_plan_state(sid: str) -> dict:
    """Clear active_plan and active_goal from the session ledger after a turn completes."""
    safe_sid = validate_session_id(sid)
    with _STORE_LOCK:
        if not _session_path(safe_sid).is_file():
            return {"ok": True, "cleared": False}
        state = _read_ledger_locked(safe_sid)
        if not (state.get("active_plan") or state.get("active_goal")):
            return {"ok": True, "cleared": False}
        state["active_plan"] = []
        state["active_goal"] = ""
        state["updated_at"] = _utc_iso()
        _write_ledger_atomic_locked(safe_sid, state)
    return {"ok": True, "cleared": True}


def delete_session(sid: str) -> dict:
    """Delete a persisted session ledger file."""
    safe_sid = validate_session_id(sid)
    with _STORE_LOCK:
        p = _session_path(safe_sid)
        existed = p.is_file()
        if existed:
            p.unlink()
    return {"ok": True, "session_id": safe_sid, "deleted": existed}


def _estimate_text_tokens(text: str) -> float:
    if not text:
        return 0.0
    total_len = len(text)
    ascii_cnt = sum(1 for ch in text if ord(ch) <= 127)
    non_ascii_cnt = total_len - ascii_cnt
    return (ascii_cnt / 3.7) + (non_ascii_cnt / 2.1)


def estimate_tokens(messages: object) -> int:
    """Estimate BPE token count for a message list (or string) accurately for EN/VI."""
    if isinstance(messages, str):
        return max(1, int(round(_estimate_text_tokens(messages)))) if messages else 0
    if not isinstance(messages, list):
        return 0
    total = 0.0
    for msg in messages:
        total += 6.0
        if not isinstance(msg, dict):
            total += _estimate_text_tokens(str(msg or ""))
            continue
        content = str(msg.get("content") or "")
        total += _estimate_text_tokens(content)
        if msg.get("tool_name"):
            total += _estimate_text_tokens(str(msg["tool_name"])) + 2.0
        tcalls = msg.get("tool_calls")
        if isinstance(tcalls, list) and tcalls:
            try:
                tc_str = json.dumps(tcalls, ensure_ascii=False)
            except TypeError:
                tc_str = str(tcalls)
            total += _estimate_text_tokens(tc_str) + 4.0
        imgs = msg.get("images")
        if isinstance(imgs, list) and imgs:
            total += 256.0 * len(imgs)
    return int(round(total))


def format_ledger_block(sid: str) -> str:
    """Format the session's pinned facts, decisions, files, plan & summary for system prompt."""
    state = get_session_state(sid)
    facts = state.get("pinned_facts") or []
    decs = state.get("decisions") or []
    files = state.get("touched_files") or []
    plan = state.get("active_plan") or []
    goal = state.get("active_goal") or ""
    summary = state.get("compacted_summary") or ""

    if not (facts or decs or files or plan or goal or summary):
        return ""

    lines: list[str] = ["[SỔ TAY PHIÊN BẤT BIẾN — LUÔN TUÂN THỦ & BẢO TOÀN]"]
    if facts:
        lines.append("Ràng buộc & sự thật đã ghim:")
        for i, f in enumerate(facts):
            lines.append(f"- #{i + 1} [{f.get('category', 'constraint')}] {f.get('text', '')}")

    pinned_texts = {f.get("text", "").lower() for f in facts}
    extra_decs = [d for d in decs if d.get("text", "").lower() not in pinned_texts]
    if extra_decs:
        lines.append("Quyết định kỹ thuật:")
        for d in extra_decs[-10:]:
            lines.append(f"- {d.get('text', '')}")

    if files:
        lines.append("Tệp đã chạm gần đây: " + ", ".join(files[-15:]))

    if goal or plan:
        lines.append(f"Kế hoạch hiện tại{': ' + goal if goal else ''}:")
        for st in plan[:12]:
            lines.append(f"  * [{st.get('status', 'pending')}] {st.get('title', '')}")

    if summary:
        turns = int(state.get("compacted_turn_count") or 0)
        lines.append(f"Tóm tắt các lượt trước đã nén ({turns} lượt):\n{summary}")

    return "\n".join(lines)


def _shrink_tool_message(msg: dict) -> tuple[dict, bool]:
    copy = dict(msg)
    if copy.get("role") != "tool":
        return copy, False
    raw = str(copy.get("content") or "")
    if len(raw.encode("utf-8", errors="ignore")) <= BLOATED_TOOL_BYTES:
        return copy, False
    first_line = next((ln.strip() for ln in raw.splitlines() if ln.strip()), "")[:160]
    tname = str(copy.get("tool_name") or "tool")
    copy["content"] = f"[{tname} — đã rút gọn kết quả cũ ({len(raw)} ký tự): {first_line}]"
    return copy, True


def _build_middle_transcript(middle: list[dict]) -> str:
    blocks: list[str] = []
    for idx, msg in enumerate(middle, 1):
        role = str(msg.get("role") or "unknown")
        content = str(msg.get("content") or "").strip()
        if role == "tool":
            tname = msg.get("tool_name") or "tool"
            if len(content) > 700:
                content = content[:500] + "\n...[cắt bớt]...\n" + content[-160:]
            blocks.append(f"[{idx}] TOOL({tname}): {content}")
        elif role == "assistant" and msg.get("tool_calls"):
            tc_names = []
            for tc in msg.get("tool_calls") or []:
                if isinstance(tc, dict) and isinstance(tc.get("function"), dict):
                    tc_names.append(str(tc["function"].get("name") or ""))
            blocks.append(f"[{idx}] ASSISTANT(calls={','.join(tc_names)}): {content[:700]}")
        else:
            if len(content) > 1000:
                content = content[:800] + "...[cắt]"
            blocks.append(f"[{idx}] {role.upper()}: {content}")
    joined = "\n".join(blocks)
    if len(joined) > 24_000:
        joined = joined[:12_000] + "\n...[giữa đã lược]...\n" + joined[-11_500:]
    return joined


def _deterministic_extractive_digest(middle: list[dict], prior_summary: str, state: dict) -> str:
    parts: list[str] = []
    if prior_summary.strip():
        parts.append("Ngữ cảnh nén trước đó:\n" + prior_summary.strip()[:1400])

    user_asks: list[str] = []
    assistant_notes: list[str] = []
    tool_actions: list[str] = []
    detected_paths: list[str] = []
    seen_paths: set[str] = set()

    for m in middle:
        role = m.get("role")
        txt = str(m.get("content") or "").strip()
        for match in _PATH_RE.findall(txt):
            if match not in seen_paths:
                seen_paths.add(match)
                detected_paths.append(match)
        if role == "user" and txt:
            first_ln = " ".join(txt.splitlines()[:2]).strip()[:220]
            user_asks.append(f"- Yêu cầu: {first_ln}")
        elif role == "assistant":
            if txt:
                snippet = " ".join(txt.splitlines()[:3]).strip()[:240]
                assistant_notes.append(f"- Phản hồi/Quyết định: {snippet}")
            for tc in m.get("tool_calls") or []:
                if isinstance(tc, dict) and isinstance(tc.get("function"), dict):
                    fn = tc["function"].get("name")
                    if fn:
                        tool_actions.append(str(fn))
        elif role == "tool" and txt:
            tname = str(m.get("tool_name") or "tool")
            first_ln = next((ln.strip() for ln in txt.splitlines() if ln.strip()), "")[:140]
            tool_actions.append(f"{tname}({first_ln})")

    if user_asks:
        parts.append("Các yêu cầu trung gian:\n" + "\n".join(user_asks[-8:]))
    if assistant_notes:
        parts.append("Kết quả & quyết định:\n" + "\n".join(assistant_notes[-8:]))
    if tool_actions:
        parts.append("Công cụ đã chạy: " + ", ".join(tool_actions[-12:]))
    all_files = list(dict.fromkeys((state.get("touched_files") or []) + detected_paths))
    if all_files:
        parts.append("Tệp liên quan: " + ", ".join(all_files[-15:]))

    facts = state.get("pinned_facts") or []
    if facts:
        parts.append("Sự thật ghim bảo toàn: " + "; ".join(f["text"] for f in facts[-10:]))

    digest = "\n".join(parts).strip()
    return digest[:3600] or "Đã nén các lượt hội thoại trước."


def _summarize_with_ollama(
    middle: list[dict],
    prior_summary: str,
    state: dict,
    ollama_host: str,
    ollama_port: int,
    model: str,
) -> str:
    if not ollama_host or not model:
        return ""
    transcript = _build_middle_transcript(middle)
    facts_txt = "\n".join(f"- [{f.get('category', 'constraint')}] {f.get('text', '')}" for f in (state.get("pinned_facts") or []))
    prompt = (
        "Hãy nén đoạn hội thoại sau thành bản tóm tắt mật độ thông tin cao (tiếng Việt, ngắn gọn <= 450 từ) "
        "theo chuẩn Lossless Context Compaction.\n"
        "BẮT BUỘC giữ chính xác tuyệt đối:\n"
        "1. Mọi đường dẫn tệp, tên hàm/biến/endpoint, lệnh và con số cụ thể.\n"
        "2. Mọi ràng buộc kỹ thuật, yêu cầu người dùng và quyết định kiến trúc.\n"
        "3. Việc đã hoàn tất vs lỗi/việc còn dang dở cần làm tiếp.\n"
        "Không bịa thêm chi tiết không có trong đoạn hội thoại.\n\n"
    )
    if facts_txt:
        prompt += f"Sự thật đã ghim (tham chiếu để giữ nhất quán):\n{facts_txt}\n\n"
    if prior_summary.strip():
        prompt += f"Bản nén trước đó (cần hợp nhất không làm mất):\n{prior_summary.strip()[:1500]}\n\n"
    prompt += f"Các lượt hội thoại cần nén:\n{transcript}"

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Bạn là bộ nén ngữ cảnh chính xác tuyệt đối, không mất dữ liệu kỹ thuật."},
            {"role": "user", "content": prompt},
        ],
        "stream": False,
        "think": False,
        "options": {"temperature": 0.1, "num_predict": 1024},
    }
    conn: http.client.HTTPConnection | None = None
    try:
        conn = http.client.HTTPConnection(str(ollama_host), int(ollama_port), timeout=OLLAMA_COMPACT_TIMEOUT_SEC)
        conn.request(
            "POST",
            "/api/chat",
            body=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        if resp.status >= 400:
            return ""
        data = json.loads(raw)
        msg = data.get("message") if isinstance(data.get("message"), dict) else {}
        return str(msg.get("content") or "").strip()[:4000]
    except Exception:
        return ""
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def compact_messages(
    sid: str,
    messages: list[dict],
    ollama_host: str = "127.0.0.1",
    ollama_port: int = 11434,
    model: str = "",
    keep_recent: int = 10,
) -> dict:
    """Compact middle conversation turns while preserving First User Message + Last keep_recent verbatim."""
    safe_sid = validate_session_id(sid)
    raw_msgs = [dict(m) for m in (messages if isinstance(messages, list) else []) if isinstance(m, dict)]
    before_tokens = estimate_tokens(raw_msgs)
    keep_n = max(1, int(keep_recent or 10))

    with _STORE_LOCK:
        state = _read_ledger_locked(safe_sid)

    leading_system: list[dict] = []
    conv: list[dict] = []
    for m in raw_msgs:
        if m.get("role") == "system":
            leading_system.append(m)
        elif str(m.get("content") or "").startswith(_COMPACT_PREFIX):
            continue
        else:
            conv.append(m)

    first_user_idx = next((i for i, m in enumerate(conv) if m.get("role") == "user"), None)
    first_user_msg: dict | None = None
    middle: list[dict] = []
    recent: list[dict] = []

    if first_user_idx is not None:
        first_user_msg = dict(conv[first_user_idx])
        after_first = conv[first_user_idx + 1 :]
        if len(after_first) > keep_n:
            split_at = len(after_first) - keep_n
            while split_at > 0 and after_first[split_at].get("role") == "tool":
                split_at -= 1
            middle = after_first[:split_at]
            recent = after_first[split_at:]
        else:
            recent = after_first
    else:
        if len(conv) > keep_n:
            split_at = len(conv) - keep_n
            while split_at > 0 and conv[split_at].get("role") == "tool":
                split_at -= 1
            middle = conv[:split_at]
            recent = conv[split_at:]
        else:
            recent = conv

    # Shrink bloated old tool messages (> 4 KB and > 6 messages from end of recent)
    shrunk_recent: list[dict] = []
    shrunk_any = False
    cutoff_idx = max(0, len(recent) - BLOATED_TOOL_AGE_MSGS)
    for i, m in enumerate(recent):
        if i < cutoff_idx and m.get("role") == "tool":
            shrunk_m, did_shrink = _shrink_tool_message(m)
            if did_shrink:
                shrunk_any = True
            shrunk_recent.append(shrunk_m)
        else:
            shrunk_recent.append(dict(m))

    used_llm = False
    new_summary = state.get("compacted_summary", "")
    did_compact = shrunk_any

    if middle:
        did_compact = True
        llm_sum = _summarize_with_ollama(
            middle,
            prior_summary=new_summary,
            state=state,
            ollama_host=ollama_host,
            ollama_port=ollama_port,
            model=model,
        )
        if llm_sum:
            used_llm = True
            new_summary = llm_sum
        else:
            new_summary = _deterministic_extractive_digest(middle, new_summary, state)

        with _STORE_LOCK:
            fresh = _read_ledger_locked(safe_sid)
            fresh["compacted_summary"] = new_summary
            fresh["compacted_turn_count"] = int(fresh.get("compacted_turn_count") or 0) + len(middle)
            fresh["updated_at"] = _utc_iso()
            state = _write_ledger_atomic_locked(safe_sid, fresh)

    prepared: list[dict] = list(leading_system)
    summary_text = ""
    if new_summary and (middle or state.get("compacted_turn_count", 0) > 0):
        summary_text = f"{_COMPACT_PREFIX} — {state.get('compacted_turn_count', 0)} lượt trước]\n{new_summary}"

    if first_user_msg is not None:
        prepared.append(first_user_msg)
        if summary_text:
            if shrunk_recent and shrunk_recent[0].get("role") in ("assistant", "tool"):
                # Keep role alternation valid when recent tail starts with assistant
                if prepared and prepared[0].get("role") == "system":
                    prepared[0] = {**prepared[0], "content": f"{prepared[0].get('content', '')}\n\n{summary_text}".strip()}
                else:
                    prepared.insert(0, {"role": "system", "content": summary_text})
            else:
                prepared.append({"role": "assistant", "content": summary_text})
    elif summary_text:
        prepared.append({"role": "system", "content": summary_text})

    prepared.extend(shrunk_recent)
    after_tokens = estimate_tokens(prepared)
    state_resp = dict(state)
    state_resp["ok"] = True

    return {
        "ok": True,
        "session_id": safe_sid,
        "messages": prepared,
        "compacted": did_compact,
        "compacted_summary": new_summary,
        "compacted_turns": int(state.get("compacted_turn_count") or 0),
        "before_tokens": before_tokens,
        "after_tokens": after_tokens,
        "used_llm": used_llm,
        "state": state_resp,
    }


def prepare_context(
    sid: str,
    messages: list[dict],
    max_ctx: int = 65536,
    ollama_host: str = "127.0.0.1",
    ollama_port: int = 11434,
    model: str = "",
    force_compact: bool = False,
) -> dict:
    """Auto-compact long history when tokens exceed threshold and return context HUD metadata."""
    safe_sid = validate_session_id(sid)
    try:
        ctx_limit = max(2048, int(max_ctx or 65536))
    except (TypeError, ValueError):
        ctx_limit = 65536

    raw_msgs = [dict(m) for m in (messages if isinstance(messages, list) else []) if isinstance(m, dict)]
    est_before = estimate_tokens(raw_msgs)
    threshold = AUTO_COMPACT_TOKEN_THRESHOLD if ctx_limit >= 48_000 else int(ctx_limit * 0.75)

    did_compact = False
    prepared = raw_msgs
    if force_compact or est_before > threshold:
        res = compact_messages(
            safe_sid,
            raw_msgs,
            ollama_host=ollama_host,
            ollama_port=ollama_port,
            model=model,
        )
        prepared = res["messages"]
        did_compact = bool(res.get("compacted"))

    state = get_session_state(safe_sid)
    est_final = estimate_tokens(prepared)
    usage_pct = round(min(100.0, (est_final / max(1, ctx_limit)) * 100.0), 1)

    return {
        "messages": prepared,
        "meta": {
            "session_id": safe_sid,
            "est_tokens": est_final,
            "max_ctx": ctx_limit,
            "usage_pct": usage_pct,
            "compacted": did_compact,
            "pinned_count": len(state.get("pinned_facts") or []),
            "compacted_turns": int(state.get("compacted_turn_count") or 0),
            "ledger": state,
        },
    }
