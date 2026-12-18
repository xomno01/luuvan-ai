# -*- coding: utf-8 -*-
"""SQLite WAL/FTS5 schema setup and ID/query validation helpers for ContextVault."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import re
import sqlite3
from typing import Dict, List


_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,96}$")
_ARTIFACT_ID_RE = re.compile(r"^ctx_art_[a-f0-9]{12,32}$")
_FTS_TOKEN_RE = re.compile(r"[A-Za-z0-9_./:-]{2,}")
_FTS_RESERVED = frozenset({"AND", "OR", "NOT", "NEAR"})

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    model_id TEXT NOT NULL DEFAULT '',
    n_ctx INTEGER NOT NULL DEFAULT 24576,
    compactions INTEGER NOT NULL DEFAULT 0,
    overflow_saves INTEGER NOT NULL DEFAULT 0,
    tokens_saved INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    est_tokens INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    UNIQUE(session_id, content_hash)
);
CREATE TABLE IF NOT EXISTS artifacts (
    artifact_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    label TEXT NOT NULL,
    content TEXT NOT NULL,
    byte_len INTEGER NOT NULL,
    est_tokens INTEGER NOT NULL,
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(session_id, content_hash)
);
CREATE TABLE IF NOT EXISTS anchors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    category TEXT NOT NULL,
    text TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'auto',
    content_hash TEXT NOT NULL,
    pinned INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    UNIQUE(session_id, category, content_hash)
);
CREATE TABLE IF NOT EXISTS checkpoints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    turns_compacted INTEGER NOT NULL,
    before_tokens INTEGER NOT NULL,
    after_tokens INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS model_calibration (
    model_id TEXT PRIMARY KEY,
    scale_factor REAL NOT NULL,
    known_n_ctx INTEGER,
    samples INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS vault_fts USING fts5(
    session_id UNINDEXED,
    ref_id UNINDEXED,
    kind UNINDEXED,
    title,
    body,
    tokenize='unicode61'
);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def validate_session_id(sid: str) -> str:
    clean = str(sid or "").strip()
    if clean in (".", "..") or ".." in clean or not _SESSION_ID_RE.match(clean):
        raise ValueError("Invalid session_id: must match ^[A-Za-z0-9._-]{1,96}$ without path segments")
    return clean


def validate_artifact_id(aid: str) -> str:
    clean = str(aid or "").strip()
    if not _ARTIFACT_ID_RE.match(clean):
        raise ValueError("Invalid artifact_id: must match ^ctx_art_[a-f0-9]{12,32}$")
    return clean


def sanitize_fts_query(query: str, max_terms: int = 12) -> str:
    """Convert raw user/code query into safe quoted FTS5 OR expression."""
    raw_tokens = _FTS_TOKEN_RE.findall(str(query or ""))
    seen: set = set()
    quoted: List[str] = []
    for tok in raw_tokens:
        norm = tok.strip("./:-")
        if len(norm) < 2 or norm.upper() in _FTS_RESERVED:
            continue
        low = norm.lower()
        if low in seen:
            continue
        seen.add(low)
        quoted.append(f'"{norm.replace(chr(34), chr(34) * 2)}"')
        if len(quoted) >= max_terms:
            break
    return " OR ".join(quoted)


def init_vault_schema(conn: sqlite3.Connection, is_memory: bool) -> None:
    cur = conn.cursor()
    try:
        if not is_memory:
            cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        cur.close()


def format_handoff_markdown(detail: Dict) -> str:
    """Render concise lossless session handoff Markdown from vault session detail."""
    sess = detail["session"]
    lines = [
        f"# Roloc Context Shield Handoff: `{sess['session_id']}`",
        f"- Model: `{sess.get('model_id') or 'auto'}` | Context Window: `{sess.get('n_ctx')}`",
        f"- Compactions: `{sess.get('compactions')}` | Overflow Saves: `{sess.get('overflow_saves')}` | Tokens Saved: `{sess.get('tokens_saved')}`",
        "",
        "## Pinned Constraints, Goals & Key Anchors",
    ]
    for a in detail["anchors"]:
        tag = "[PINNED] " if a.get("pinned") else ""
        lines.append(f"- {tag}[{a['category']}] {a['text']}")
    if not detail["anchors"]:
        lines.append("- (None recorded)")
    lines.extend(["", "## Latest Compaction Checkpoint"])
    lines.append(detail["checkpoints"][0]["summary"] if detail["checkpoints"] else "(No compaction checkpoint yet)")
    lines.extend(["", "## Archived Vault Artifacts"])
    for art in detail["artifacts"]:
        lines.append(f"- `{art['artifact_id']}` ({art['label']}, {art['byte_len']} bytes)")
    return "\n".join(lines) + "\n"
