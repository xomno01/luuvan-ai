"""Multi-file Workspace IDE, Live Canvas Bundler & Sandboxed Runner for Luu Van AI."""

from __future__ import annotations

import csv
import difflib
import fnmatch
import hashlib
from html.parser import HTMLParser
import io
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import xml.etree.ElementTree as ET
import zipfile

WS_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,48}$")
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_EXTRACT_BYTES = 50 * 1024 * 1024
MAX_EXTRACT_FILES = 500
MAX_ARCHIVE_FILES = 1000
MAX_SEARCH_HITS = 100
MAX_CMD_OUTPUT_CHARS = 12_000
MAX_RUN_TIMEOUT_SEC = 45
HISTORY_DIRNAME = ".luuvan_history"
_IGNORED_DIRS = frozenset({
    HISTORY_DIRNAME,
    "__pycache__",
    ".cache",
    ".pytest_cache",
    ".mypy_cache",
    ".git",
    "node_modules",
})
MAX_REVISIONS_PER_FILE = 15
ARTIFACT_EXTS = frozenset({".png", ".jpg", ".jpeg", ".svg", ".webp", ".html", ".csv"})

_LANG_BY_EXT = {
    ".html": "html", ".htm": "html", ".svg": "xml", ".css": "css",
    ".js": "javascript", ".mjs": "javascript", ".ts": "typescript",
    ".json": "json", ".py": "python", ".sh": "bash", ".md": "markdown",
    ".txt": "text", ".sql": "sql", ".csv": "csv", ".yaml": "yaml", ".yml": "yaml",
    ".xml": "xml", ".log": "text",
}

_STARTER_FILES = {
    "index.html": """<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Lưu Vân Studio Canvas</title>
  <link rel="stylesheet" href="./styles.css">
</head>
<body>
  <main class="stage">
    <div class="badge">Live Sandbox · GPU A100 IDE</div>
    <h1>Lưu Vân AI Canvas</h1>
    <p>Yêu cầu AI viết web app, game 2D, biểu đồ dữ liệu hoặc sửa mã trực tiếp bên đây và bấm Chạy ngay.</p>
    <div class="counter-row">
      <button id="btnTap" type="button">Thử tương tác (+1)</button>
      <span id="tapCount" class="count">0</span>
    </div>
  </main>
  <script src="./app.js"></script>
</body>
</html>
""",
    "styles.css": """* { box-sizing: border-box; }
body {
  margin: 0;
  min-height: 100vh;
  display: grid;
  place-items: center;
  font-family: system-ui, -apple-system, sans-serif;
  background: radial-gradient(circle at 50% 20%, #1c1926, #0a0a0f 70%);
  color: #f4f2ee;
}
.stage {
  width: min(460px, 90vw);
  padding: 28px;
  border-radius: 16px;
  background: rgba(255, 255, 255, 0.04);
  border: 1px solid rgba(235, 184, 102, 0.28);
  text-align: center;
}
.badge {
  display: inline-block;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12px;
  color: #f3c87d;
  background: rgba(235, 184, 102, 0.12);
  margin-bottom: 12px;
}
h1 { margin: 0 0 10px; font-size: 24px; }
p { margin: 0 0 20px; color: #b5b7c2; font-size: 14px; line-height: 1.5; }
.counter-row { display: flex; justify-content: center; align-items: center; gap: 14px; }
button {
  padding: 10px 18px;
  border: 0;
  border-radius: 10px;
  background: #ebb866;
  color: #14110b;
  font-weight: 600;
  cursor: pointer;
  transition: transform 120ms ease-out;
}
button:active { transform: scale(0.96); }
.count { font-size: 20px; font-weight: 700; color: #34d399; font-variant-numeric: tabular-nums; }
""",
    "app.js": """const btn = document.getElementById("btnTap");
const out = document.getElementById("tapCount");
let count = 0;
btn?.addEventListener("click", () => {
  count += 1;
  out.textContent = String(count);
  console.log("Tương tác Canvas thành công, lượt:", count);
});
""",
}

_CONSOLE_BRIDGE = """<script>
(function(){
  if (window.__luuvanBridge) return;
  window.__luuvanBridge = true;
  function send(level, parts) {
    try {
      var text = Array.prototype.slice.call(parts).map(function(v) {
        if (v instanceof Error) return v.stack || v.message;
        if (typeof v === "object") { try { return JSON.stringify(v); } catch(e) { return String(v); } }
        return String(v);
      }).join(" ");
      window.parent.postMessage({ type: "luuvan-sandbox-console", level: level, text: text.slice(0, 2000) }, "*");
    } catch (_) {}
  }
  ["log", "info", "warn", "error"].forEach(function(lv) {
    var orig = console[lv];
    console[lv] = function() {
      send(lv, arguments);
      if (orig) return orig.apply(console, arguments);
    };
  });
  window.addEventListener("error", function(ev) {
    send("error", [ev.message || "RuntimeError", ev.lineno ? "(dòng " + ev.lineno + ")" : ""]);
  });
  window.addEventListener("unhandledrejection", function(ev) {
    send("error", ["UnhandledPromiseRejection:", ev.reason]);
  });
})();
</script>"""


def get_workspaces_base() -> Path:
    custom = (os.environ.get("LUUVAN_WORKSPACES_DIR") or "").strip()
    if custom:
        return Path(custom)
    if Path("/content").is_dir():
        return Path("/content/luuvan_workspaces")
    return Path(__file__).resolve().parent / "_local_workspaces"


def validate_ws_id(ws_id: str | None) -> str:
    clean = str(ws_id or "default").strip() or "default"
    if not WS_ID_RE.match(clean):
        raise ValueError("Mã workspace chỉ gồm a-z, 0-9, _ hoặc - (1-48 ký tự).")
    return clean


def _ws_root(ws_id: str, seed_default: bool = True) -> Path:
    safe_id = validate_ws_id(ws_id)
    base = get_workspaces_base().resolve()
    base.mkdir(parents=True, exist_ok=True)
    root = (base / safe_id).resolve()
    if not root.is_relative_to(base):
        raise ValueError("Đường dẫn workspace không hợp lệ.")
    existed = root.is_dir()
    root.mkdir(parents=True, exist_ok=True)
    if seed_default and safe_id == "default" and not existed:
        for rel, text in _STARTER_FILES.items():
            (root / rel).write_text(text, encoding="utf-8")
    return root


def _jail_path(ws_root: Path, rel_path: str) -> tuple[Path, str]:
    raw = str(rel_path or "").replace("\\", "/").strip()
    if not raw or "\x00" in raw or len(raw) > 200:
        raise ValueError("Đường dẫn tệp không hợp lệ.")
    clean = raw.lstrip("/")
    if re.match(r"^[A-Za-z]:", clean):
        raise ValueError("Không cho phép đường dẫn ổ đĩa tuyệt đối.")
    if clean.startswith("../") or "/../" in clean or clean == "..":
        raise ValueError("Không cho phép truy cập ngoài thư mục workspace.")
    parts = [p for p in clean.split("/") if p and p != "."]
    if not parts or any(p == HISTORY_DIRNAME or p.startswith("..") for p in parts):
        raise ValueError("Không cho phép thao tác trên thư mục nội bộ hoặc cha.")
    norm_rel = "/".join(parts)
    root_res = ws_root.resolve()
    target = (root_res / norm_rel).resolve()
    if not target.is_relative_to(root_res):
        raise ValueError("Từ chối đường dẫn vượt khỏi phạm vi workspace.")
    return target, norm_rel


def _lang_for(rel_path: str) -> str:
    return _LANG_BY_EXT.get(Path(rel_path).suffix.lower(), "text")


def _record_history(ws_root: Path, norm_rel: str, prev_text: str) -> int:
    hdir = ws_root / HISTORY_DIRNAME
    hdir.mkdir(parents=True, exist_ok=True)
    hfile = hdir / f"{hashlib.sha256(norm_rel.encode('utf-8')).hexdigest()[:16]}.json"
    entries: list[dict] = []
    if hfile.is_file():
        try:
            entries = json.loads(hfile.read_text(encoding="utf-8"))
        except Exception:
            entries = []
    if not isinstance(entries, list):
        entries = []
    if not entries or entries[-1].get("content") != prev_text:
        entries.append({"ts": int(time.time()), "path": norm_rel, "content": prev_text})
    entries = entries[-MAX_REVISIONS_PER_FILE:]
    hfile.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    return len(entries)


def list_workspaces() -> list[dict]:
    base = get_workspaces_base()
    _ws_root("default", seed_default=True)
    items: list[dict] = []
    for d in sorted(base.iterdir(), key=lambda p: p.name.lower()):
        if not d.is_dir() or not WS_ID_RE.match(d.name):
            continue
        cnt = sum(
            1
            for p in d.rglob("*")
            if p.is_file() and not any(part in _IGNORED_DIRS for part in p.relative_to(d).parts)
        )
        items.append({"id": d.name, "file_count": cnt})
    return items


def create_workspace(name: str) -> dict:
    safe_id = validate_ws_id(name)
    root = _ws_root(safe_id, seed_default=False)
    for rel, text in _STARTER_FILES.items():
        if not (root / rel).exists():
            (root / rel).write_text(text, encoding="utf-8")
    return {"ok": True, "id": safe_id, "files": list_files(safe_id)}


def list_files(ws_id: str) -> list[dict]:
    root = _ws_root(ws_id)
    out: list[dict] = []
    for p in sorted(root.rglob("*"), key=lambda x: str(x.relative_to(root)).lower()):
        if p.is_symlink() or not p.is_file():
            continue
        rel_parts = p.relative_to(root).parts
        if any(part in _IGNORED_DIRS for part in rel_parts):
            continue
        rel = p.relative_to(root).as_posix()
        st = p.stat()
        out.append({
            "path": rel,
            "size": st.st_size,
            "mtime": int(st.st_mtime),
            "language": _lang_for(rel),
            "is_artifact": p.suffix.lower() in ARTIFACT_EXTS,
        })
    return out


def list_dirs(ws_id: str) -> list[str]:
    root = _ws_root(ws_id)
    out: list[str] = []
    for p in sorted(root.rglob("*"), key=lambda x: str(x.relative_to(root)).lower()):
        if p.is_symlink() or not p.is_dir():
            continue
        rel_parts = p.relative_to(root).parts
        if any(part in _IGNORED_DIRS for part in rel_parts):
            continue
        out.append(p.relative_to(root).as_posix())
    return out


def read_file(ws_id: str, rel_path: str) -> dict:
    root = _ws_root(ws_id)
    target, norm_rel = _jail_path(root, rel_path)
    if not target.is_file():
        return {"ok": False, "path": norm_rel, "error": f"Không tìm thấy tệp {norm_rel}."}
    raw = target.read_bytes()
    if len(raw) > MAX_FILE_BYTES:
        return {"ok": False, "path": norm_rel, "error": "Tệp vượt quá giới hạn 2 MB."}
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return {"ok": False, "path": norm_rel, "error": "Tệp nhị phân, không thể đọc dạng văn bản.", "is_binary": True}
    return {"ok": True, "path": norm_rel, "content": text, "size": len(raw), "language": _lang_for(norm_rel)}


def write_file(ws_id: str, rel_path: str, content: str) -> dict:
    root = _ws_root(ws_id)
    target, norm_rel = _jail_path(root, rel_path)
    raw = str(content or "").encode("utf-8", errors="replace")
    if len(raw) > MAX_FILE_BYTES:
        return {"ok": False, "path": norm_rel, "error": "Nội dung vượt quá giới hạn 2 MB."}
    rev = 0
    if target.is_file():
        try:
            rev = _record_history(root, norm_rel, target.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            pass
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
    return {"ok": True, "path": norm_rel, "size": len(raw), "language": _lang_for(norm_rel), "revision": rev}


def edit_file(ws_id: str, rel_path: str, target_str: str, replacement: str) -> dict:
    cur = read_file(ws_id, rel_path)
    if not cur.get("ok"):
        return cur
    text = cur["content"]
    t = str(target_str or "")
    if not t:
        return {"ok": False, "path": cur["path"], "error": "Đoạn mã cần thay thế (target) không được rỗng."}
    cnt = text.count(t)
    if cnt == 0:
        return {"ok": False, "path": cur["path"], "error": "Không tìm thấy đoạn mã khớp chính xác trong tệp."}
    updated = text.replace(t, str(replacement or ""))
    res = write_file(ws_id, cur["path"], updated)
    res["replacements"] = cnt
    return res


def multi_edit_file(ws_id: str, rel_path: str, edits: list[dict]) -> dict:
    """Atomically apply multiple non-overlapping search/replace hunks to one workspace file."""
    cur = read_file(ws_id, rel_path)
    if not cur.get("ok"):
        return cur
    if not isinstance(edits, list) or not edits:
        return {"ok": False, "path": cur["path"], "error": "Danh sách edits không được rỗng."}

    text = cur["content"]
    spans: list[tuple[int, int, str]] = []
    for idx, item in enumerate(edits, 1):
        if not isinstance(item, dict):
            return {"ok": False, "path": cur["path"], "error": f"Hunk #{idx} phải là object."}
        t = str(item.get("target") or "")
        rep = str(item.get("replacement") if item.get("replacement") is not None else "")
        if not t:
            return {"ok": False, "path": cur["path"], "error": f"Hunk #{idx} có target rỗng."}
        cnt = text.count(t)
        if cnt == 0:
            return {"ok": False, "path": cur["path"], "error": f"Hunk #{idx} không tìm thấy đoạn mã khớp trong `{cur['path']}`."}
        if cnt > 1:
            return {"ok": False, "path": cur["path"], "error": f"Hunk #{idx} xuất hiện {cnt} lần — hãy thêm ngữ cảnh xung quanh để duy nhất."}
        start = text.index(t)
        end = start + len(t)
        for s0, e0, _ in spans:
            if not (end <= s0 or start >= e0):
                return {"ok": False, "path": cur["path"], "error": f"Hunk #{idx} bị chồng lấn với một hunk khác."}
        spans.append((start, end, rep))

    spans.sort(key=lambda sp: sp[0], reverse=True)
    updated = text
    for start, end, rep in spans:
        updated = updated[:start] + rep + updated[end:]

    res = write_file(ws_id, cur["path"], updated)
    res["edits_applied"] = len(spans)
    return res


def delete_file(ws_id: str, rel_path: str) -> dict:
    root = _ws_root(ws_id)
    target, norm_rel = _jail_path(root, rel_path)
    if not target.is_file():
        return {"ok": False, "path": norm_rel, "error": f"Không tìm thấy tệp {norm_rel}."}
    try:
        _record_history(root, norm_rel, target.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        pass
    target.unlink()
    return {"ok": True, "path": norm_rel}


def get_file_history(ws_id: str, rel_path: str) -> list[dict]:
    root = _ws_root(ws_id)
    _, norm_rel = _jail_path(root, rel_path)
    hfile = root / HISTORY_DIRNAME / f"{hashlib.sha256(norm_rel.encode('utf-8')).hexdigest()[:16]}.json"
    if not hfile.is_file():
        return []
    try:
        data = json.loads(hfile.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _resolve_rev_index(history: list[dict], rev_index: int | str | None) -> int | None:
    if not history:
        return None
    if rev_index is None or (isinstance(rev_index, str) and not rev_index.strip()):
        idx = -1
    else:
        try:
            idx = int(rev_index)
        except (TypeError, ValueError):
            return None
    if idx < 0:
        idx = len(history) + idx
    if 0 <= idx < len(history):
        return idx
    return None


def get_file_diff(ws_id: str, rel_path: str, rev_index: int | str | None = -1) -> dict:
    root = _ws_root(ws_id)
    target, norm_rel = _jail_path(root, rel_path)
    history = get_file_history(ws_id, norm_rel)
    if not history:
        return {"ok": False, "path": norm_rel, "error": f"Tệp {norm_rel} chưa có lịch sử phiên bản."}
    resolved = _resolve_rev_index(history, rev_index)
    if resolved is None:
        return {"ok": False, "path": norm_rel, "error": f"Phiên bản #{rev_index} không hợp lệ."}
    old_text = str(history[resolved].get("content") or "")
    cur_text = ""
    if target.is_file():
        raw = target.read_bytes()
        if len(raw) > MAX_FILE_BYTES:
            return {"ok": False, "path": norm_rel, "error": "Tệp vượt quá giới hạn 2 MB."}
        cur_text = raw.decode("utf-8", errors="replace")
    diff_lines = list(difflib.unified_diff(
        old_text.splitlines(keepends=True),
        cur_text.splitlines(keepends=True),
        fromfile=f"a/{norm_rel} (rev {resolved})",
        tofile=f"b/{norm_rel} (hiện tại)",
        n=3,
    ))
    return {
        "ok": True,
        "path": norm_rel,
        "rev_index": resolved,
        "ts": history[resolved].get("ts"),
        "has_changes": bool(diff_lines),
        "diff": "".join(diff_lines),
    }


def restore_revision(ws_id: str, rel_path: str, rev_index: int | str) -> dict:
    root = _ws_root(ws_id)
    _, norm_rel = _jail_path(root, rel_path)
    history = get_file_history(ws_id, norm_rel)
    if not history:
        return {"ok": False, "path": norm_rel, "error": f"Tệp {norm_rel} chưa có lịch sử để khôi phục."}
    resolved = _resolve_rev_index(history, rev_index)
    if resolved is None:
        return {"ok": False, "path": norm_rel, "error": f"Phiên bản #{rev_index} không hợp lệ."}
    entry = history[resolved]
    wr = write_file(ws_id, norm_rel, str(entry.get("content") or ""))
    if not wr.get("ok"):
        return wr
    wr["rev_index"] = resolved
    wr["restored_ts"] = entry.get("ts")
    wr["files"] = list_files(ws_id)
    wr["dirs"] = list_dirs(ws_id)
    return wr


def mkdir_path(ws_id: str, rel_path: str) -> dict:
    root = _ws_root(ws_id)
    target, norm_rel = _jail_path(root, rel_path)
    if target.exists() and not target.is_dir():
        return {"ok": False, "path": norm_rel, "error": f"Đã tồn tại tệp trùng tên {norm_rel}."}
    target.mkdir(parents=True, exist_ok=True)
    return {"ok": True, "path": norm_rel, "files": list_files(ws_id), "dirs": list_dirs(ws_id)}


def rename_path(ws_id: str, old_path: str, new_path: str) -> dict:
    root = _ws_root(ws_id)
    old_target, old_rel = _jail_path(root, old_path)
    new_target, new_rel = _jail_path(root, new_path)
    if not old_target.exists():
        return {"ok": False, "old_path": old_rel, "new_path": new_rel, "error": f"Không tìm thấy {old_rel}."}
    if old_rel == new_rel:
        return {"ok": True, "old_path": old_rel, "new_path": new_rel, "is_dir": old_target.is_dir(), "files": list_files(ws_id), "dirs": list_dirs(ws_id)}
    same_case_nt = os.name == "nt" and old_rel.lower() == new_rel.lower()
    if new_target.exists() and not same_case_nt:
        return {"ok": False, "old_path": old_rel, "new_path": new_rel, "error": f"Đích đến {new_rel} đã tồn tại."}
    if old_target.is_dir() and new_target.resolve().is_relative_to(old_target.resolve()):
        return {"ok": False, "old_path": old_rel, "new_path": new_rel, "error": "Không thể di chuyển thư mục vào chính thư mục con của nó."}
    was_file = old_target.is_file()
    new_target.parent.mkdir(parents=True, exist_ok=True)
    if same_case_nt:
        tmp = old_target.with_name(f".__ren_{int(time.time() * 1000)}_{old_target.name}")
        old_target.rename(tmp)
        tmp.rename(new_target)
    else:
        shutil.move(str(old_target), str(new_target))
    if was_file:
        old_hist = root / HISTORY_DIRNAME / f"{hashlib.sha256(old_rel.encode('utf-8')).hexdigest()[:16]}.json"
        new_hist = root / HISTORY_DIRNAME / f"{hashlib.sha256(new_rel.encode('utf-8')).hexdigest()[:16]}.json"
        if old_hist.is_file() and not new_hist.exists():
            try:
                old_hist.rename(new_hist)
            except OSError:
                pass
    return {
        "ok": True,
        "old_path": old_rel,
        "new_path": new_rel,
        "is_dir": new_target.is_dir(),
        "files": list_files(ws_id),
        "dirs": list_dirs(ws_id),
    }


def upload_bytes(ws_id: str, rel_path: str, raw_bytes: bytes) -> dict:
    root = _ws_root(ws_id)
    target, norm_rel = _jail_path(root, rel_path)
    if not isinstance(raw_bytes, (bytes, bytearray)):
        return {"ok": False, "path": norm_rel, "error": "Dữ liệu tải lên phải là bytes."}
    data = bytes(raw_bytes)
    if len(data) > MAX_UPLOAD_BYTES:
        return {"ok": False, "path": norm_rel, "error": "Tệp tải lên vượt quá giới hạn 15 MB."}
    if target.is_dir():
        return {"ok": False, "path": norm_rel, "error": f"{norm_rel} là một thư mục."}
    if target.is_file() and target.stat().st_size <= MAX_FILE_BYTES:
        try:
            old_raw = target.read_bytes()
            if b"\x00" not in old_raw[:4096]:
                _record_history(root, norm_rel, old_raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError):
            pass
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    mime, _ = mimetypes.guess_type(str(target))
    if target.suffix.lower() == ".svg":
        mime = "image/svg+xml"
    return {
        "ok": True,
        "path": norm_rel,
        "size": len(data),
        "mime": mime or "application/octet-stream",
        "language": _lang_for(norm_rel),
        "is_artifact": target.suffix.lower() in ARTIFACT_EXTS,
        "files": list_files(ws_id),
        "dirs": list_dirs(ws_id),
    }


def search_workspace(ws_id: str, query: str, glob_pat: str = "", regex: bool = False) -> dict:
    q = str(query or "")
    if not q.strip():
        return {"ok": False, "error": "Từ khóa tìm kiếm không được rỗng.", "matches": [], "count": 0, "truncated": False}
    root = _ws_root(ws_id)
    flags = re.IGNORECASE
    try:
        pattern = re.compile(q if regex else re.escape(q), flags)
    except re.error as exc:
        return {"ok": False, "error": f"Biểu thức regex không hợp lệ: {exc}", "matches": [], "count": 0, "truncated": False}
    glob_clean = str(glob_pat or "").strip().replace("\\", "/")
    matches: list[dict] = []
    truncated = False
    for finfo in list_files(ws_id):
        rel = finfo["path"]
        if glob_clean:
            ok_glob = fnmatch.fnmatch(rel, glob_clean)
            if not ok_glob and glob_clean.startswith("**/"):
                ok_glob = fnmatch.fnmatch(rel, glob_clean[3:])
            if not ok_glob:
                continue
        if finfo["size"] > MAX_FILE_BYTES:
            continue
        fpath = root / rel
        try:
            raw = fpath.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw[:8192]:
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        for line_no, line in enumerate(text.splitlines(), 1):
            m = pattern.search(line)
            if not m:
                continue
            stripped = line.strip()
            if len(stripped) > 220:
                pos = max(0, m.start() - 60)
                preview = line[pos:pos + 220].strip()
            else:
                preview = stripped
            matches.append({"path": rel, "line": line_no, "preview": preview})
            if len(matches) >= MAX_SEARCH_HITS:
                truncated = True
                break
        if truncated:
            break
    return {"ok": True, "query": q, "matches": matches, "count": len(matches), "truncated": truncated}


def compress_paths(ws_id: str, paths: list[str] | tuple[str, ...], output_path: str, fmt: str = "zip") -> dict:
    root = _ws_root(ws_id)
    out_target, out_rel = _jail_path(root, output_path)
    fmt_clean = str(fmt or "zip").strip().lower()
    if fmt_clean == "tgz":
        fmt_clean = "tar.gz"
    if fmt_clean not in ("zip", "tar.gz"):
        return {"ok": False, "error": f"Định dạng nén không hỗ trợ: {fmt_clean}. Chỉ hỗ trợ zip hoặc tar.gz."}
    if not isinstance(paths, (list, tuple)) or not paths:
        return {"ok": False, "error": "Cần chọn ít nhất một tệp hoặc thư mục để nén."}

    root_res = root.resolve()
    out_res = out_target.resolve()
    seen_files: dict[str, Path] = {}
    seen_dirs: set[str] = set()

    def _collect(item_path: Path, rel_str: str) -> None:
        if item_path.is_symlink():
            return
        if item_path.resolve() == out_res:
            return
        rel_parts = item_path.relative_to(root_res).parts if item_path.resolve() != root_res else ()
        if any(part in _IGNORED_DIRS for part in rel_parts):
            return
        if item_path.is_file():
            seen_files[rel_str] = item_path
        elif item_path.is_dir():
            if rel_str and rel_str != ".":
                seen_dirs.add(rel_str)
            for child in sorted(item_path.rglob("*"), key=lambda x: str(x.relative_to(root_res)).lower()):
                if child.is_symlink() or child.resolve() == out_res:
                    continue
                c_parts = child.relative_to(root_res).parts
                if any(part in _IGNORED_DIRS for part in c_parts):
                    continue
                c_rel = child.relative_to(root_res).as_posix()
                if child.is_file():
                    seen_files[c_rel] = child
                elif child.is_dir():
                    seen_dirs.add(c_rel)

    for raw_p in paths:
        p_str = str(raw_p or "").strip().replace("\\", "/")
        if p_str in (".", "./", "/"):
            _collect(root_res, ".")
        else:
            src_target, src_rel = _jail_path(root, p_str)
            if not src_target.exists():
                return {"ok": False, "error": f"Không tìm thấy đường dẫn cần nén: {src_rel}."}
            _collect(src_target, src_rel)

    if not seen_files and not seen_dirs:
        return {"ok": False, "error": "Không có tệp hợp lệ để nén."}
    if len(seen_files) > MAX_ARCHIVE_FILES:
        return {"ok": False, "error": f"Vượt quá giới hạn {MAX_ARCHIVE_FILES} tệp khi nén."}

    out_target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_target.with_name(f".__arc_{int(time.time() * 1000)}_{out_target.name}")
    try:
        if fmt_clean == "zip":
            with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for d_rel in sorted(seen_dirs):
                    if not any(f.startswith(d_rel + "/") for f in seen_files):
                        zf.writestr(d_rel.rstrip("/") + "/", b"")
                for f_rel in sorted(seen_files):
                    zf.write(seen_files[f_rel], arcname=f_rel)
        else:
            with tarfile.open(tmp_path, "w:gz") as tf:
                for d_rel in sorted(seen_dirs):
                    if not any(f.startswith(d_rel + "/") for f in seen_files):
                        ti = tarfile.TarInfo(d_rel.rstrip("/"))
                        ti.type = tarfile.DIRTYPE
                        ti.mode = 0o755
                        tf.addfile(ti)
                for f_rel in sorted(seen_files):
                    tf.add(seen_files[f_rel], arcname=f_rel, recursive=False)
        os.replace(tmp_path, out_target)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    return {
        "ok": True,
        "path": out_rel,
        "format": fmt_clean,
        "file_count": len(seen_files),
        "size": out_target.stat().st_size,
        "files": list_files(ws_id),
        "dirs": list_dirs(ws_id),
    }


def _safe_member_rel(raw_name: str) -> str | None:
    raw = str(raw_name or "").replace("\\", "/")
    if not raw or "\x00" in raw:
        raise ValueError("Tên mục nén không hợp lệ.")
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        raise ValueError(f"Từ chối đường dẫn tuyệt đối trong tệp nén: {raw_name}")
    trimmed = raw.rstrip("/")
    if not trimmed or trimmed == ".":
        return None
    parts = [p for p in trimmed.split("/") if p and p != "."]
    if not parts:
        return None
    for part in parts:
        if part == ".." or part == HISTORY_DIRNAME:
            raise ValueError(f"Từ chối đường dẫn thoát thư mục (Zip/Tar-Slip): {raw_name}")
    return "/".join(parts)


def _assert_no_symlink_components(base_dir: Path, target_path: Path) -> None:
    cur = base_dir
    rel_parts = target_path.relative_to(base_dir).parts
    for part in rel_parts:
        cur = cur / part
        if cur.is_symlink():
            raise ValueError(f"Từ chối ghi đè qua symlink: {cur.name}")


def extract_archive(ws_id: str, archive_path: str, dest_dir: str = "") -> dict:
    root = _ws_root(ws_id)
    root_res = root.resolve()
    arc_target, arc_rel = _jail_path(root, archive_path)
    if not arc_target.is_file():
        return {"ok": False, "archive": arc_rel, "error": f"Không tìm thấy tệp nén {arc_rel}."}

    dest_clean = str(dest_dir or "").strip().replace("\\", "/")
    if dest_clean in ("", ".", "./", "/"):
        dest_root = root_res
        dest_rel = ""
    else:
        dest_root, dest_rel = _jail_path(root, dest_clean)
        if dest_root.exists() and not dest_root.is_dir():
            return {"ok": False, "archive": arc_rel, "error": f"Đích giải nén {dest_rel} không phải là thư mục."}
        dest_root = dest_root.resolve()

    low = arc_rel.lower()
    extracted_files: list[str] = []
    total_bytes = 0

    try:
        if low.endswith(".zip") or zipfile.is_zipfile(arc_target):
            with zipfile.ZipFile(arc_target, "r") as zf:
                infos = zf.infolist()
                plan: list[tuple[zipfile.ZipInfo, str, Path, bool]] = []
                file_cnt = 0
                declared_bytes = 0
                for info in infos:
                    mode = (info.external_attr >> 16) & 0o170000
                    if mode == stat.S_IFLNK:
                        raise ValueError(f"Từ chối symlink trong tệp ZIP: {info.filename}")
                    if mode not in (0, stat.S_IFREG, stat.S_IFDIR):
                        raise ValueError(f"Từ chối loại tệp đặc biệt trong ZIP: {info.filename}")
                    rel = _safe_member_rel(info.filename)
                    if rel is None:
                        continue
                    is_dir = info.is_dir() or mode == stat.S_IFDIR
                    target = (dest_root / rel).resolve()
                    if not target.is_relative_to(dest_root) or not target.is_relative_to(root_res):
                        raise ValueError(f"Từ chối đường dẫn vượt phạm vi (Zip-Slip): {info.filename}")
                    if not is_dir:
                        file_cnt += 1
                        declared_bytes += max(0, info.file_size)
                        if file_cnt > MAX_EXTRACT_FILES:
                            raise ValueError(f"Tệp nén vượt quá giới hạn {MAX_EXTRACT_FILES} tệp.")
                        if declared_bytes > MAX_EXTRACT_BYTES:
                            raise ValueError("Tổng dung lượng giải nén vượt quá giới hạn 50 MB.")
                    plan.append((info, rel, target, is_dir))

                dest_root.mkdir(parents=True, exist_ok=True)
                for info, rel, target, is_dir in plan:
                    _assert_no_symlink_components(dest_root, target)
                    if is_dir:
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info, "r") as src, open(target, "wb") as dst:
                        while True:
                            chunk = src.read(65536)
                            if not chunk:
                                break
                            total_bytes += len(chunk)
                            if total_bytes > MAX_EXTRACT_BYTES:
                                dst.close()
                                try:
                                    target.unlink()
                                except OSError:
                                    pass
                                raise ValueError("Dung lượng giải nén thực tế vượt quá giới hạn 50 MB.")
                            dst.write(chunk)
                    extracted_files.append(f"{dest_rel}/{rel}" if dest_rel else rel)

        elif low.endswith((".tar.gz", ".tgz", ".tar")) or tarfile.is_tarfile(arc_target):
            with tarfile.open(arc_target, "r:*") as tf:
                members = tf.getmembers()
                t_plan: list[tuple[tarfile.TarInfo, str, Path]] = []
                file_cnt = 0
                declared_bytes = 0
                for m in members:
                    if m.issym() or m.islnk():
                        raise ValueError(f"Từ chối symlink/hardlink trong tệp TAR: {m.name}")
                    if not (m.isreg() or m.isdir()):
                        raise ValueError(f"Từ chối mục đặc biệt trong TAR: {m.name}")
                    rel = _safe_member_rel(m.name)
                    if rel is None:
                        continue
                    target = (dest_root / rel).resolve()
                    if not target.is_relative_to(dest_root) or not target.is_relative_to(root_res):
                        raise ValueError(f"Từ chối đường dẫn vượt phạm vi (Tar-Slip): {m.name}")
                    if m.isreg():
                        file_cnt += 1
                        declared_bytes += max(0, m.size)
                        if file_cnt > MAX_EXTRACT_FILES:
                            raise ValueError(f"Tệp nén vượt quá giới hạn {MAX_EXTRACT_FILES} tệp.")
                        if declared_bytes > MAX_EXTRACT_BYTES:
                            raise ValueError("Tổng dung lượng giải nén vượt quá giới hạn 50 MB.")
                    t_plan.append((m, rel, target))

                dest_root.mkdir(parents=True, exist_ok=True)
                for m, rel, target in t_plan:
                    _assert_no_symlink_components(dest_root, target)
                    if m.isdir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    src = tf.extractfile(m)
                    if src is None:
                        continue
                    with src, open(target, "wb") as dst:
                        while True:
                            chunk = src.read(65536)
                            if not chunk:
                                break
                            total_bytes += len(chunk)
                            if total_bytes > MAX_EXTRACT_BYTES:
                                dst.close()
                                try:
                                    target.unlink()
                                except OSError:
                                    pass
                                raise ValueError("Dung lượng giải nén thực tế vượt quá giới hạn 50 MB.")
                            dst.write(chunk)
                    extracted_files.append(f"{dest_rel}/{rel}" if dest_rel else rel)
        else:
            return {"ok": False, "archive": arc_rel, "error": "Chỉ hỗ trợ giải nén định dạng .zip, .tar.gz, .tgz hoặc .tar."}
    except (ValueError, zipfile.BadZipFile, tarfile.TarError, EOFError, OSError) as exc:
        return {"ok": False, "archive": arc_rel, "error": str(exc)}

    return {
        "ok": True,
        "archive": arc_rel,
        "dest_dir": dest_rel,
        "extracted_files": extracted_files,
        "count": len(extracted_files),
        "total_bytes": total_bytes,
        "files": list_files(ws_id),
        "dirs": list_dirs(ws_id),
    }


class _SimpleHTMLStrip(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg"):
            self._skip += 1
        elif not self._skip and t in ("h1", "h2", "h3", "h4", "p", "div", "li", "tr", "br"):
            self.parts.append("\n" + ("# " if t == "h1" else "## " if t == "h2" else "### " if t == "h3" else ""))

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg") and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def _csv_to_markdown(raw_text: str, max_rows: int = 400) -> str:
    rows = list(csv.reader(io.StringIO(raw_text)))
    if not rows:
        return "(Tệp CSV trống)"
    width = max(len(r) for r in rows[:max_rows])
    norm = [r + [""] * (width - len(r)) for r in rows[:max_rows]]
    esc_cell = lambda v: str(v).replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()
    lines = [
        "| " + " | ".join(esc_cell(c) for c in norm[0]) + " |",
        "| " + " | ".join(["---"] * width) + " |",
    ]
    for r in norm[1:]:
        lines.append("| " + " | ".join(esc_cell(c) for c in r) + " |")
    if len(rows) > max_rows:
        lines.append(f"\n*...còn {len(rows) - max_rows} dòng nữa.*")
    return "\n".join(lines)


def _docx_xml_fallback(target: Path) -> str:
    with zipfile.ZipFile(target, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            return ""
        root = ET.fromstring(zf.read("word/document.xml"))
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paras: list[str] = []
    for p in root.iter(f"{ns}p"):
        texts = [t.text for t in p.iter(f"{ns}t") if t.text]
        joined = "".join(texts).strip()
        if joined:
            paras.append(joined)
    return "\n\n".join(paras)


def convert_file_to_markdown(ws_id: str, rel_path: str, max_chars: int = 30_000) -> dict:
    root = _ws_root(ws_id)
    target, norm_rel = _jail_path(root, rel_path)
    if not target.is_file():
        return {"ok": False, "path": norm_rel, "error": f"Không tìm thấy tệp {norm_rel}."}
    if target.stat().st_size > MAX_UPLOAD_BYTES:
        return {"ok": False, "path": norm_rel, "error": "Tệp vượt quá giới hạn 15 MB để chuyển đổi."}

    ext = target.suffix.lower()
    cap = max(500, min(int(max_chars or 30_000), 100_000))
    md_text = ""
    engine = "text"

    plain_exts = {".md", ".txt", ".py", ".js", ".mjs", ".ts", ".css", ".sh", ".sql", ".yaml", ".yml", ".xml", ".log", ".svg"}
    if ext in plain_exts:
        try:
            raw_txt = target.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return {"ok": False, "path": norm_rel, "error": "Không thể giải mã tệp văn bản UTF-8."}
        if ext in (".md", ".txt", ".log"):
            md_text = raw_txt
        else:
            md_text = f"```{_lang_for(norm_rel)}\n{raw_txt}\n```"
    elif ext == ".json":
        raw_txt = target.read_text(encoding="utf-8", errors="replace")
        try:
            pretty = json.dumps(json.loads(raw_txt), ensure_ascii=False, indent=2)
        except json.JSONDecodeError:
            pretty = raw_txt
        md_text = f"```json\n{pretty}\n```"
        engine = "json"
    elif ext == ".csv":
        raw_txt = target.read_text(encoding="utf-8-sig", errors="replace")
        md_text = _csv_to_markdown(raw_txt)
        engine = "csv"
    else:
        try:
            from markitdown import MarkItDown  # type: ignore[import-not-found]
            conv = MarkItDown().convert(str(target))
            md_text = str(getattr(conv, "text_content", "") or getattr(conv, "markdown", "") or "").strip()
            if md_text:
                engine = "markitdown"
        except Exception:
            md_text = ""

        if not md_text and ext == ".pdf":
            try:
                from pypdf import PdfReader  # type: ignore[import-not-found]
                reader = PdfReader(str(target))
                pages = []
                for idx, page in enumerate(reader.pages[:150], 1):
                    txt = (page.extract_text() or "").strip()
                    if txt:
                        pages.append(f"## Trang {idx}\n\n{txt}")
                md_text = "\n\n".join(pages) or "(Tệp PDF không chứa văn bản trích xuất được.)"
                engine = "pypdf"
            except ImportError:
                return {"ok": False, "path": norm_rel, "error": "Thiếu thư viện pypdf/markitdown để đọc tệp PDF."}
            except Exception as exc:
                return {"ok": False, "path": norm_rel, "error": f"Lỗi đọc PDF: {exc}"}

        elif not md_text and ext == ".docx":
            try:
                import docx  # type: ignore[import-not-found]
                doc = docx.Document(str(target))
                chunks: list[str] = []
                for para in doc.paragraphs:
                    txt = para.text.strip()
                    if not txt:
                        continue
                    sname = (para.style.name or "").lower() if para.style else ""
                    if sname.startswith("heading 1"):
                        chunks.append(f"# {txt}")
                    elif sname.startswith("heading 2"):
                        chunks.append(f"## {txt}")
                    elif sname.startswith("heading"):
                        chunks.append(f"### {txt}")
                    else:
                        chunks.append(txt)
                for tbl in doc.tables[:40]:
                    rows = [[c.text.replace("|", "\\|").replace("\n", " ").strip() for c in r.cells] for r in tbl.rows[:200]]
                    if rows:
                        w = max(len(r) for r in rows)
                        rows = [r + [""] * (w - len(r)) for r in rows]
                        chunks.append("\n".join([
                            "| " + " | ".join(rows[0]) + " |",
                            "| " + " | ".join(["---"] * w) + " |",
                            *("| " + " | ".join(r) + " |" for r in rows[1:]),
                        ]))
                md_text = "\n\n".join(chunks)
                engine = "python-docx"
            except ImportError:
                try:
                    md_text = _docx_xml_fallback(target)
                    engine = "docx-xml"
                except Exception as exc:
                    return {"ok": False, "path": norm_rel, "error": f"Lỗi đọc DOCX: {exc}"}
            except Exception as exc:
                try:
                    md_text = _docx_xml_fallback(target)
                    engine = "docx-xml"
                except Exception:
                    return {"ok": False, "path": norm_rel, "error": f"Lỗi đọc DOCX: {exc}"}

        elif not md_text and ext in (".xlsx", ".xlsm"):
            try:
                import openpyxl  # type: ignore[import-not-found]
                wb = openpyxl.load_workbook(str(target), read_only=True, data_only=True)
                sheets_md: list[str] = []
                try:
                    for name in wb.sheetnames[:20]:
                        ws = wb[name]
                        rows = []
                        for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                            if r_idx >= 300:
                                break
                            rows.append(["" if v is None else str(v) for v in row])
                        if not rows:
                            continue
                        w = max(len(r) for r in rows)
                        if w == 0:
                            continue
                        norm = [r + [""] * (w - len(r)) for r in rows]
                        esc_c = lambda v: v.replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()
                        tbl_lines = [
                            f"## Sheet: {name}",
                            "",
                            "| " + " | ".join(esc_c(c) for c in norm[0]) + " |",
                            "| " + " | ".join(["---"] * w) + " |",
                            *("| " + " | ".join(esc_c(c) for c in r) + " |" for r in norm[1:]),
                        ]
                        sheets_md.append("\n".join(tbl_lines))
                finally:
                    wb.close()
                md_text = "\n\n".join(sheets_md) or "(Workbook trống)"
                engine = "openpyxl"
            except ImportError:
                return {"ok": False, "path": norm_rel, "error": "Thiếu thư viện openpyxl/markitdown để đọc tệp Excel."}
            except Exception as exc:
                return {"ok": False, "path": norm_rel, "error": f"Lỗi đọc XLSX: {exc}"}

        elif not md_text and ext in (".html", ".htm"):
            raw_html = target.read_text(encoding="utf-8", errors="replace")
            p = _SimpleHTMLStrip()
            p.feed(raw_html)
            p.close()
            md_text = re.sub(r"\n{3,}", "\n\n", "".join(p.parts)).strip()
            engine = "html"

        elif not md_text:
            raw = target.read_bytes()
            if b"\x00" in raw[:4096]:
                return {"ok": False, "path": norm_rel, "error": f"Không hỗ trợ chuyển đổi định dạng nhị phân {ext or '(không có đuôi)'}."}
            md_text = raw.decode("utf-8", errors="replace")
            engine = "text-fallback"

    truncated = False
    if len(md_text) > cap:
        md_text = md_text[:cap] + "\n\n...[đã cắt bớt]"
        truncated = True
    return {
        "ok": True,
        "path": norm_rel,
        "format": ext.lstrip(".") or "txt",
        "engine": engine,
        "markdown": md_text,
        "chars": len(md_text),
        "truncated": truncated,
    }


def read_artifact(ws_id: str, rel_path: str) -> tuple[bytes, str] | None:
    root = _ws_root(ws_id)
    target, _ = _jail_path(root, rel_path)
    if target.is_symlink() or not target.is_file():
        return None
    ctype, _ = mimetypes.guess_type(str(target))
    if target.suffix.lower() == ".svg":
        ctype = "image/svg+xml"
    return target.read_bytes(), ctype or "application/octet-stream"


def build_canvas_preview(ws_id: str, entry: str = "index.html") -> dict:
    root = _ws_root(ws_id)
    entry_req = (entry or "index.html").strip()
    if entry_req.lower().endswith(".svg"):
        res = read_file(ws_id, entry_req)
        if not res.get("ok"):
            return res
        html = f"<!DOCTYPE html><html><head><meta charset='utf-8'>{_CONSOLE_BRIDGE}<style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#0b0c12;}}svg{{max-width:95vw;max-height:95vh;}}</style></head><body>{res['content']}</body></html>"
        return {"ok": True, "entry": res["path"], "html": html}

    res = read_file(ws_id, entry_req)
    if not res.get("ok"):
        htmls = [f["path"] for f in list_files(ws_id) if f["path"].endswith((".html", ".htm"))]
        if not htmls:
            return {"ok": False, "entry": entry_req, "error": "Chưa có tệp .html hoặc .svg trong workspace để xem Canvas."}
        res = read_file(ws_id, htmls[0])
        if not res.get("ok"):
            return res

    base_dir = (root / res["path"]).parent
    html = res["content"]

    def _inline_css(m: re.Match) -> str:
        href = m.group(1).strip()
        if re.match(r"^(https?:|data:|//)", href, re.I):
            return m.group(0)
        try:
            cand = (base_dir / href).resolve()
            if cand.is_relative_to(root.resolve()) and cand.is_file():
                return f"<style>/* {href} */\n{cand.read_text(encoding='utf-8', errors='replace')}\n</style>"
        except Exception:
            pass
        return m.group(0)

    def _inline_js(m: re.Match) -> str:
        src = m.group(1).strip()
        if re.match(r"^(https?:|data:|//)", src, re.I):
            return m.group(0)
        try:
            cand = (base_dir / src).resolve()
            if cand.is_relative_to(root.resolve()) and cand.is_file():
                safe_js = cand.read_text(encoding="utf-8", errors="replace").replace("</script>", "<\\/script>")
                return f"<script>/* {src} */\n{safe_js}\n</script>"
        except Exception:
            pass
        return m.group(0)

    html = re.sub(r'<link[^>]+rel=["\']stylesheet["\'][^>]+href=["\']([^"\']+)["\'][^>]*>', _inline_css, html, flags=re.I)
    html = re.sub(r'<link[^>]+href=["\']([^"\']+)["\'][^>]+rel=["\']stylesheet["\'][^>]*>', _inline_css, html, flags=re.I)
    html = re.sub(r'<script[^>]+src=["\']([^"\']+)["\'][^>]*>\s*</script>', _inline_js, html, flags=re.I)
    if re.search(r"<head[^>]*>", html, re.I):
        html = re.sub(r"(<head[^>]*>)", r"\1\n" + _CONSOLE_BRIDGE, html, count=1, flags=re.I)
    else:
        html = _CONSOLE_BRIDGE + "\n" + html
    return {"ok": True, "entry": res["path"], "html": html}


def _clean_runner_env(ws_root: Path) -> dict[str, str]:
    """Allowlisted env ONLY — never leaks LUUVAN_API_KEY/ADMIN_TOKEN/COOKIE_SECRET."""
    if os.name == "nt":
        mpl_dir = os.path.join(tempfile.gettempdir(), "luuvan_mpl")
        os.makedirs(mpl_dir, exist_ok=True)
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
            "MPLBACKEND": "Agg",
            "MPLCONFIGDIR": mpl_dir,
            "TMP": str(ws_root),
            "TEMP": str(ws_root),
        }
        if os.environ.get("SYSTEMROOT"):
            env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
        return env
    os.makedirs("/tmp/luuvan_mpl", exist_ok=True)
    os.makedirs("/tmp/luuvan_xdg_cache", exist_ok=True)
    return {
        "PATH": "/tools/node/bin:/usr/local/bin:/usr/bin:/bin",
        "HOME": str(ws_root),
        "TMPDIR": str(ws_root),
        "LANG": "C.UTF-8",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "MPLBACKEND": "Agg",
        "MPLCONFIGDIR": "/tmp/luuvan_mpl",
        "XDG_CACHE_HOME": "/tmp/luuvan_xdg_cache",
    }


def _posix_ide_limits() -> None:
    import resource  # type: ignore[import-not-found]
    for rid, cap in ((resource.RLIMIT_CPU, 25), (resource.RLIMIT_AS, 1536 * 1024 * 1024), (resource.RLIMIT_FSIZE, 25 * 1024 * 1024)):
        try:
            _, hard = resource.getrlimit(rid)
            eff = cap if hard == resource.RLIM_INFINITY else min(cap, hard)
            resource.setrlimit(rid, (eff, eff))
        except (ValueError, OSError):
            pass


def run_workspace_command(ws_id: str, command: str = "", language: str = "auto", entry: str = "", timeout_sec: int = 20) -> dict:
    root = _ws_root(ws_id)
    cap_t = max(2, min(int(timeout_sec or 20), MAX_RUN_TIMEOUT_SEC))
    lang = str(language or "auto").strip().lower()
    entry_str = str(entry or "").strip()
    cmd_str = str(command or "").strip()

    if entry_str and lang == "auto":
        ext = Path(entry_str).suffix.lower()
        lang = "python" if ext == ".py" else ("node" if ext in (".js", ".mjs", ".ts") else ("bash" if ext == ".sh" else "auto"))

    argv: list[str] = []
    if cmd_str and lang in ("auto", "bash", "shell"):
        argv = ["cmd", "/c", cmd_str] if os.name == "nt" else ["bash", "-lc", cmd_str]
    elif lang == "python" and entry_str:
        target, norm = _jail_path(root, entry_str)
        if not target.is_file():
            return {"ok": False, "exit_code": 1, "output": f"Không tìm thấy tệp {norm}.", "artifacts": []}
        argv = [sys.executable, "-I", str(target)]
    elif lang == "node" and entry_str:
        target, norm = _jail_path(root, entry_str)
        if not target.is_file():
            return {"ok": False, "exit_code": 1, "output": f"Không tìm thấy tệp {norm}.", "artifacts": []}
        node_bin = shutil.which("node") or ("/tools/node/bin/node" if Path("/tools/node/bin/node").is_file() else "node")
        argv = [node_bin, "--experimental-strip-types", str(target)] if target.suffix.lower() == ".ts" else [node_bin, str(target)]
    elif cmd_str:
        argv = ["cmd", "/c", cmd_str] if os.name == "nt" else ["bash", "-lc", cmd_str]
    else:
        return {"ok": False, "exit_code": 1, "output": "Thiếu lệnh hoặc tệp thực thi.", "artifacts": []}

    before = {f["path"]: f["mtime"] for f in list_files(ws_id)}
    kw: dict = {
        "cwd": str(root),
        "env": _clean_runner_env(root),
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": cap_t,
        "stdin": subprocess.DEVNULL,
    }
    if os.name == "posix":
        kw["preexec_fn"] = _posix_ide_limits

    t0 = time.monotonic()
    try:
        proc = subprocess.run(argv, **kw)
        out = ((proc.stdout or "") + (f"\n[stderr]\n{proc.stderr}" if proc.stderr else "")).strip()
        code = proc.returncode
    except subprocess.TimeoutExpired:
        out, code = f"TimeoutError: Quá giới hạn {cap_t} giây.", 124
    except Exception as exc:
        out, code = f"Lỗi khởi chạy: {exc}", 1
    dur = int((time.monotonic() - t0) * 1000)
    if len(out) > MAX_CMD_OUTPUT_CHARS:
        out = out[:MAX_CMD_OUTPUT_CHARS] + "\n...[đã cắt bớt]"

    after_files = list_files(ws_id)
    artifacts = [
        f for f in after_files
        if f["is_artifact"] and (f["path"] not in before or f["mtime"] >= before[f["path"]])
    ]
    return {
        "ok": code == 0,
        "exit_code": code,
        "duration_ms": dur,
        "output": out or f"(Thoát mã {code}, không có stdout.)",
        "artifacts": artifacts,
        "files": after_files,
    }


def export_workspace_zip(ws_id: str) -> bytes:
    root = _ws_root(ws_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in list_files(ws_id):
            zf.write(root / f["path"], arcname=f["path"])
    return buf.getvalue()


def find_files(ws_id: str, pattern: str = "*", max_results: int = 200) -> dict:
    """Recursively find workspace files matching a glob or substring pattern, with line counts."""
    root = _ws_root(ws_id)
    pat = str(pattern or "*").strip() or "*"
    cap = max(1, min(int(max_results or 200), 500))
    all_files = list_files(ws_id)
    matches: list[dict] = []
    pat_low = pat.lower()

    for f in all_files:
        rel = str(f.get("path") or "")
        name = Path(rel).name
        if pat == "*" or fnmatch.fnmatch(rel.lower(), pat_low) or fnmatch.fnmatch(name.lower(), pat_low) or (pat_low in rel.lower()):
            line_cnt: int | None = None
            fpath = root / rel
            if fpath.is_file() and f.get("size", 0) <= MAX_FILE_BYTES:
                try:
                    raw = fpath.read_bytes()
                    if b"\x00" not in raw[:2048]:
                        line_cnt = raw.count(b"\n") + (1 if raw else 0)
                except OSError:
                    pass
            matches.append({"path": rel, "size": f.get("size", 0), "lines": line_cnt})
            if len(matches) >= cap:
                break

    return {"ok": True, "pattern": pat, "count": len(matches), "matches": matches}


_ALLOWED_GIT_OPS = frozenset({"status", "diff", "log", "init", "add", "commit", "branch", "checkout", "stash"})
_BLOCKED_GIT_FLAGS = ("--exec", "--upload-pack", "--receive-pack", "--git-dir", "--work-tree", "--config", "-c")


def git_command(ws_id: str, op: str, args: list[str] | str | None = None) -> dict:
    """Execute allowlisted offline Git operations strictly inside the workspace root."""
    root = _ws_root(ws_id)
    git_bin = shutil.which("git")
    if not git_bin:
        return {"ok": False, "exit_code": 1, "output": "Máy chủ chưa cài đặt `git`."}

    clean_op = str(op or "").strip().lower()
    if clean_op not in _ALLOWED_GIT_OPS:
        return {
            "ok": False,
            "exit_code": 1,
            "output": f"Lệnh git `{op}` không được phép. Chỉ hỗ trợ: {', '.join(sorted(_ALLOWED_GIT_OPS))}.",
        }

    if isinstance(args, str):
        import shlex
        try:
            extra = shlex.split(args, posix=(os.name != "nt"))
        except ValueError as exc:
            return {"ok": False, "exit_code": 1, "output": f"Tham số git không hợp lệ: {exc}"}
    elif isinstance(args, list):
        extra = [str(x) for x in args if str(x)]
    else:
        extra = []

    for tok in extra:
        low = tok.lower()
        if any(low == bf or low.startswith(bf + "=") for bf in _BLOCKED_GIT_FLAGS):
            return {"ok": False, "exit_code": 1, "output": f"Từ chối cờ git không an toàn: {tok}"}
        if ".." in tok.replace("\\", "/").split("/") or tok.startswith("/") or re.match(r"^[A-Za-z]:", tok):
            return {"ok": False, "exit_code": 1, "output": f"Từ chối đường dẫn ngoài workspace: {tok}"}

    if clean_op == "log" and not any(a.startswith("-") for a in extra):
        extra = ["-n", "12", "--oneline"] + extra
    if clean_op == "status" and not extra:
        extra = ["--short", "--branch"]

    env = _clean_runner_env(root)
    env.update({
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_AUTHOR_NAME": "Luu Van AI",
        "GIT_AUTHOR_EMAIL": "ai@luuvan.local",
        "GIT_COMMITTER_NAME": "Luu Van AI",
        "GIT_COMMITTER_EMAIL": "ai@luuvan.local",
    })
    if os.name == "posix":
        # Preserve /usr/bin in PATH (already in _clean_runner_env)
        pass

    argv = [git_bin, clean_op, *extra]
    try:
        proc = subprocess.run(
            argv,
            cwd=str(root),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            stdin=subprocess.DEVNULL,
        )
        out = ((proc.stdout or "") + (f"\n[stderr]\n{proc.stderr}" if proc.stderr else "")).strip()
        if len(out) > MAX_CMD_OUTPUT_CHARS:
            out = out[:MAX_CMD_OUTPUT_CHARS] + "\n...[đã cắt bớt]"
        return {
            "ok": proc.returncode == 0,
            "op": clean_op,
            "exit_code": proc.returncode,
            "output": out or f"(git {clean_op} thoát mã {proc.returncode}, không có output.)",
        }
    except Exception as exc:
        return {"ok": False, "op": clean_op, "exit_code": 1, "output": f"Lỗi chạy git {clean_op}: {exc}"}
