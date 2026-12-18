# -*- coding: utf-8 -*-
"""Lossless SQLite WAL + FTS5 storage repository for Roloc Context Shield."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import threading
from typing import Any, Dict, List, Optional, Union

from .vault_schema import (
    _SESSION_ID_RE,
    format_handoff_markdown,
    init_vault_schema,
    sanitize_fts_query,
    sha256_hex,
    utc_now_iso,
    validate_artifact_id,
    validate_session_id,
)

__all__ = [
    "ContextVault",
    "_SESSION_ID_RE",
    "sanitize_fts_query",
    "validate_artifact_id",
    "validate_session_id",
]


class ContextVault:
    """Thread-safe lossless SQLite WAL + FTS5 storage for sessions, artifacts, and anchors."""

    def __init__(self, db_path: Union[str, Path]) -> None:
        self._lock = threading.RLock()
        self._db_str = str(db_path)
        if self._db_str != ":memory:":
            Path(self._db_str).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._db_str, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            init_vault_schema(self._conn, is_memory=(self._db_str == ":memory:"))

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def upsert_session(self, sid: str, model_id: str = "", n_ctx: int = 24576) -> None:
        safe_sid = validate_session_id(sid)
        with self._lock:
            cur = self._conn.cursor()
            try:
                cur.execute(
                    """
                    INSERT INTO sessions (session_id, model_id, n_ctx, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        model_id = CASE WHEN excluded.model_id != '' THEN excluded.model_id ELSE sessions.model_id END,
                        n_ctx = CASE WHEN excluded.n_ctx >= 4096 THEN excluded.n_ctx ELSE sessions.n_ctx END,
                        updated_at = excluded.updated_at
                    """,
                    (safe_sid, str(model_id or ""), int(n_ctx), utc_now_iso()),
                )
                self._conn.commit()
            finally:
                cur.close()

    def increment_session_stats(
        self,
        sid: str,
        compacted: int = 0,
        overflow_saves: int = 0,
        tokens_saved: int = 0,
        model_id: Optional[str] = None,
        n_ctx: Optional[int] = None,
    ) -> None:
        safe_sid = validate_session_id(sid)
        self.upsert_session(safe_sid, model_id or "", int(n_ctx or 24576))
        with self._lock:
            cur = self._conn.cursor()
            try:
                cur.execute(
                    """
                    UPDATE sessions SET
                        compactions = compactions + ?,
                        overflow_saves = overflow_saves + ?,
                        tokens_saved = tokens_saved + ?,
                        model_id = COALESCE(NULLIF(?, ''), model_id),
                        n_ctx = COALESCE(?, n_ctx),
                        updated_at = ?
                    WHERE session_id = ?
                    """,
                    (
                        max(0, int(compacted)),
                        max(0, int(overflow_saves)),
                        max(0, int(tokens_saved)),
                        str(model_id or ""),
                        int(n_ctx) if (n_ctx is not None and n_ctx >= 4096) else None,
                        utc_now_iso(),
                        safe_sid,
                    ),
                )
                self._conn.commit()
            finally:
                cur.close()

    def record_turn_if_new(self, sid: str, role: str, content: str, est_tokens: int = 0) -> bool:
        safe_sid = validate_session_id(sid)
        txt = str(content or "").strip()
        if not txt:
            return False
        chash = sha256_hex(f"{role}\n{txt}")
        with self._lock:
            cur = self._conn.cursor()
            try:
                row = cur.execute("SELECT id FROM turns WHERE session_id = ? AND content_hash = ?", (safe_sid, chash)).fetchone()
                if row is not None:
                    return False
                cur.execute(
                    "INSERT INTO turns (session_id, role, content, content_hash, est_tokens, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (safe_sid, str(role or "user"), txt, chash, int(est_tokens), utc_now_iso()),
                )
                cur.execute(
                    "INSERT INTO vault_fts (session_id, ref_id, kind, title, body) VALUES (?, ?, 'turn', ?, ?)",
                    (safe_sid, f"turn_{cur.lastrowid}", str(role or "user"), txt[:20000]),
                )
                self._conn.commit()
                return True
            finally:
                cur.close()

    def store_artifact(self, sid: str, label: str, content: str, est_tokens: int = 0) -> str:
        safe_sid = validate_session_id(sid)
        raw = str(content or "")
        clean_label = str(label or "tool_output")[:180]
        chash = sha256_hex(f"{clean_label}\n{raw}")
        with self._lock:
            cur = self._conn.cursor()
            try:
                existing = cur.execute(
                    "SELECT artifact_id FROM artifacts WHERE session_id = ? AND content_hash = ?", (safe_sid, chash)
                ).fetchone()
                if existing is not None:
                    return str(existing["artifact_id"])
                aid = f"ctx_art_{sha256_hex(f'{safe_sid}:{chash}')[:16]}"
                blen = len(raw.encode("utf-8", errors="replace"))
                cur.execute(
                    "INSERT INTO artifacts (artifact_id, session_id, label, content, byte_len, est_tokens, content_hash, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (aid, safe_sid, clean_label, raw, blen, int(est_tokens), chash, utc_now_iso()),
                )
                cur.execute(
                    "INSERT INTO vault_fts (session_id, ref_id, kind, title, body) VALUES (?, ?, 'artifact', ?, ?)",
                    (safe_sid, aid, clean_label, raw[:40000]),
                )
                self._conn.commit()
                return aid
            finally:
                cur.close()

    def get_artifact(self, aid: str) -> Optional[Dict[str, Any]]:
        safe_aid = validate_artifact_id(aid)
        with self._lock:
            cur = self._conn.cursor()
            try:
                row = cur.execute("SELECT * FROM artifacts WHERE artifact_id = ?", (safe_aid,)).fetchone()
                return dict(row) if row is not None else None
            finally:
                cur.close()

    def list_artifacts(self, sid: str, limit: int = 100) -> List[Dict[str, Any]]:
        safe_sid = validate_session_id(sid)
        with self._lock:
            cur = self._conn.cursor()
            try:
                rows = cur.execute(
                    "SELECT artifact_id, session_id, label, byte_len, est_tokens, created_at, substr(content, 1, 220) AS preview FROM artifacts WHERE session_id = ? ORDER BY created_at DESC, artifact_id DESC LIMIT ?",
                    (safe_sid, max(1, int(limit))),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                cur.close()

    def upsert_anchors(self, sid: str, items: List[Dict[str, str]], pinned: bool = False) -> int:
        safe_sid = validate_session_id(sid)
        if not items:
            return 0
        now = utc_now_iso()
        added = 0
        with self._lock:
            cur = self._conn.cursor()
            try:
                for it in items:
                    cat = str(it.get("category") or "fact").strip().lower()[:32]
                    txt = str(it.get("text") or "").strip()[:500]
                    src = str(it.get("source") or "auto").strip()[:64]
                    if not txt:
                        continue
                    chash = sha256_hex(txt.lower())
                    row = cur.execute(
                        "SELECT id, pinned FROM anchors WHERE session_id = ? AND category = ? AND content_hash = ?",
                        (safe_sid, cat, chash),
                    ).fetchone()
                    if row is None:
                        cur.execute(
                            "INSERT INTO anchors (session_id, category, text, source, content_hash, pinned, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (safe_sid, cat, txt, src, chash, 1 if pinned else 0, now),
                        )
                        added += 1
                    elif pinned and not row["pinned"]:
                        cur.execute("UPDATE anchors SET pinned = 1, updated_at = ? WHERE id = ?", (now, row["id"]))
                self._conn.commit()
                return added
            finally:
                cur.close()

    def pin_anchor(self, sid: str, text: str, category: str = "constraint") -> Dict[str, Any]:
        safe_sid = validate_session_id(sid)
        clean_txt = str(text or "").strip()[:500]
        if not clean_txt:
            raise ValueError("Anchor text cannot be empty")
        self.upsert_session(safe_sid)
        clean_cat = str(category or "constraint").strip().lower()[:32] or "constraint"
        self.upsert_anchors(safe_sid, [{"category": clean_cat, "text": clean_txt, "source": "user_pin"}], pinned=True)
        anchors = self.list_anchors(safe_sid, limit=80)
        return next((a for a in anchors if a["text"] == clean_txt and a["category"] == clean_cat), anchors[0])

    def remove_anchor(self, sid: str, anchor_id: int) -> bool:
        safe_sid = validate_session_id(sid)
        with self._lock:
            cur = self._conn.cursor()
            try:
                cur.execute("DELETE FROM anchors WHERE session_id = ? AND id = ?", (safe_sid, int(anchor_id)))
                self._conn.commit()
                return cur.rowcount > 0
            finally:
                cur.close()

    def list_anchors(self, sid: str, limit: int = 60) -> List[Dict[str, Any]]:
        safe_sid = validate_session_id(sid)
        with self._lock:
            cur = self._conn.cursor()
            try:
                rows = cur.execute(
                    "SELECT id, session_id, category, text, source, pinned, updated_at FROM anchors WHERE session_id = ? ORDER BY pinned DESC, id DESC LIMIT ?",
                    (safe_sid, max(1, int(limit))),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                cur.close()

    def record_checkpoint(self, sid: str, summary: str, turns_compacted: int, before_tokens: int, after_tokens: int) -> None:
        safe_sid = validate_session_id(sid)
        with self._lock:
            cur = self._conn.cursor()
            try:
                cur.execute(
                    "INSERT INTO checkpoints (session_id, summary, turns_compacted, before_tokens, after_tokens, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (safe_sid, str(summary or ""), int(turns_compacted), int(before_tokens), int(after_tokens), utc_now_iso()),
                )
                self._conn.commit()
            finally:
                cur.close()

    def latest_checkpoint(self, sid: str) -> Optional[Dict[str, Any]]:
        safe_sid = validate_session_id(sid)
        with self._lock:
            cur = self._conn.cursor()
            try:
                row = cur.execute("SELECT * FROM checkpoints WHERE session_id = ? ORDER BY id DESC LIMIT 1", (safe_sid,)).fetchone()
                return dict(row) if row is not None else None
            finally:
                cur.close()

    def search_fts(self, sid: str, query: str, limit: int = 4) -> List[Dict[str, Any]]:
        safe_sid = validate_session_id(sid)
        fts_expr = sanitize_fts_query(query)
        if not fts_expr:
            return []
        with self._lock:
            cur = self._conn.cursor()
            try:
                rows = cur.execute(
                    "SELECT ref_id, kind, title, snippet(vault_fts, 4, '[', ']', '...', 28) AS match_snippet, body FROM vault_fts WHERE session_id = ? AND vault_fts MATCH ? ORDER BY bm25(vault_fts) LIMIT ?",
                    (safe_sid, fts_expr, max(1, int(limit))),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                cur.close()

    def list_sessions(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            cur = self._conn.cursor()
            try:
                rows = cur.execute(
                    "SELECT s.*, (SELECT COUNT(*) FROM turns t WHERE t.session_id = s.session_id) AS turn_count, (SELECT COUNT(*) FROM artifacts a WHERE a.session_id = s.session_id) AS artifact_count, (SELECT COUNT(*) FROM anchors an WHERE an.session_id = s.session_id) AS anchor_count FROM sessions s ORDER BY s.updated_at DESC LIMIT ?",
                    (max(1, int(limit)),),
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                cur.close()

    def get_session_detail(self, sid: str) -> Optional[Dict[str, Any]]:
        safe_sid = validate_session_id(sid)
        with self._lock:
            cur = self._conn.cursor()
            try:
                srow = cur.execute("SELECT * FROM sessions WHERE session_id = ?", (safe_sid,)).fetchone()
                if srow is None:
                    return None
                cps = cur.execute("SELECT * FROM checkpoints WHERE session_id = ? ORDER BY id DESC LIMIT 8", (safe_sid,)).fetchall()
                turns = cur.execute("SELECT id, role, est_tokens, created_at, substr(content, 1, 220) AS preview FROM turns WHERE session_id = ? ORDER BY id DESC LIMIT 20", (safe_sid,)).fetchall()
            finally:
                cur.close()
        return {
            "session": dict(srow),
            "anchors": self.list_anchors(safe_sid, limit=80),
            "artifacts": self.list_artifacts(safe_sid, limit=80),
            "checkpoints": [dict(r) for r in cps],
            "recent_turns": [dict(r) for r in turns],
        }

    def export_session_markdown(self, sid: str) -> Optional[str]:
        detail = self.get_session_detail(sid)
        return format_handoff_markdown(detail) if detail is not None else None

    def save_calibration(self, model_id: str, scale_factor: float, known_n_ctx: Optional[int], samples: int) -> None:
        with self._lock:
            cur = self._conn.cursor()
            try:
                cur.execute(
                    """
                    INSERT INTO model_calibration (model_id, scale_factor, known_n_ctx, samples, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(model_id) DO UPDATE SET
                        scale_factor = excluded.scale_factor,
                        known_n_ctx = COALESCE(excluded.known_n_ctx, model_calibration.known_n_ctx),
                        samples = excluded.samples,
                        updated_at = excluded.updated_at
                    """,
                    (str(model_id), float(scale_factor), known_n_ctx, int(samples), utc_now_iso()),
                )
                self._conn.commit()
            finally:
                cur.close()

    def get_calibration(self, model_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            cur = self._conn.cursor()
            try:
                row = cur.execute("SELECT * FROM model_calibration WHERE model_id = ?", (str(model_id),)).fetchone()
                return dict(row) if row is not None else None
            finally:
                cur.close()

    def list_calibrations(self) -> List[Dict[str, Any]]:
        with self._lock:
            cur = self._conn.cursor()
            try:
                rows = cur.execute("SELECT * FROM model_calibration ORDER BY updated_at DESC").fetchall()
                return [dict(r) for r in rows]
            finally:
                cur.close()

    def get_aggregate_stats(self) -> Dict[str, int]:
        with self._lock:
            cur = self._conn.cursor()
            try:
                row = cur.execute("SELECT COUNT(*) AS sessions, COALESCE(SUM(compactions), 0) AS compactions, COALESCE(SUM(overflow_saves), 0) AS overflow_saves, COALESCE(SUM(tokens_saved), 0) AS tokens_saved FROM sessions").fetchone()
                art_cnt = cur.execute("SELECT COUNT(*) AS c FROM artifacts").fetchone()["c"]
                return {
                    "sessions": int(row["sessions"]),
                    "compactions": int(row["compactions"]),
                    "overflow_saves": int(row["overflow_saves"]),
                    "tokens_saved": int(row["tokens_saved"]),
                    "artifacts": int(art_cnt),
                }
            finally:
                cur.close()
