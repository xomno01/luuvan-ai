"""Extended agentic tools: Studio IDE Workspace, Browser Automation & Cowork/Dot."""

from __future__ import annotations

import json
import mimetypes
from pathlib import Path
import urllib.parse

import browser_engine
import context_engine
import dot_engine
import ide_engine
import office_engine
import skills_engine


def _schema(name: str, desc: str, props: dict, req: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {"type": "object", "properties": props, "required": req},
        },
    }


EXTENDED_TOOL_SCHEMAS: list[dict] = [
    # --- IDE Workspace & Live Sandbox Canvas ---
    _schema("ide_list_files", "List all files and directories currently in the active IDE workspace.", {}, []),
    _schema("ide_read_file", "Read a UTF-8 text file from the active IDE workspace.", {"path": {"type": "string", "description": "Relative file path (e.g. index.html, main.py)."}}, ["path"]),
    _schema("ide_write_file", "Create or overwrite a text file in the active IDE workspace so the user can view/run it immediately without copy-pasting.", {"path": {"type": "string", "description": "Relative path such as index.html, styles.css, app.js, or main.py."}, "content": {"type": "string", "description": "Complete UTF-8 file content."}}, ["path", "content"]),
    _schema("ide_edit_file", "Patch an exact substring in an existing IDE workspace file.", {"path": {"type": "string", "description": "Relative file path."}, "target": {"type": "string", "description": "Exact existing snippet to replace."}, "replacement": {"type": "string", "description": "Replacement snippet."}}, ["path", "target", "replacement"]),
    _schema("ide_multi_edit", "Atomically apply multiple search/replace hunks in one workspace file.", {"path": {"type": "string", "description": "Relative file path."}, "edits": {"type": "array", "description": "Non-overlapping [{target, replacement}] edits.", "items": {"type": "object", "properties": {"target": {"type": "string"}, "replacement": {"type": "string"}}, "required": ["target", "replacement"]}}}, ["path", "edits"]),
    _schema("ide_delete_file", "Delete a file from the active IDE workspace.", {"path": {"type": "string", "description": "Relative file path to remove."}}, ["path"]),
    _schema("ide_run_command", "Run Python, Node.js, or shell commands inside the active IDE workspace (isolated sandbox). Returns stdout/stderr and any generated charts/images.", {"command": {"type": "string", "description": "Shell command (e.g. pytest, python main.py, node app.js). Optional if entry is given."}, "language": {"type": "string", "description": "auto, python, node, or bash.", "default": "auto"}, "entry": {"type": "string", "description": "Entry file in workspace (e.g. main.py or app.js)."}}, []),
    _schema("ws_mkdir", "Create a directory (including nested folders) in the active IDE workspace.", {"path": {"type": "string", "description": "Relative directory path (e.g. src/components)."}}, ["path"]),
    _schema("ws_rename", "Rename or move a file or directory inside the active IDE workspace.", {"old_path": {"type": "string", "description": "Existing relative path."}, "new_path": {"type": "string", "description": "Target relative path."}}, ["old_path", "new_path"]),
    _schema("ws_find_files", "Find files recursively by glob or substring pattern in workspace.", {"pattern": {"type": "string", "description": "Glob or substring pattern (e.g. *.py, src/*).", "default": "*"}, "max_results": {"type": "integer", "description": "Max matches (default 200).", "default": 200}}, []),
    _schema("ws_git", "Run offline Git commands inside workspace (status, diff, log, init, add, commit, branch, checkout, stash).", {"op": {"type": "string", "enum": ["status", "diff", "log", "init", "add", "commit", "branch", "checkout", "stash"], "description": "Git subcommand."}, "args": {"type": "array", "items": {"type": "string"}, "description": "Optional arguments (e.g. ['-m', 'msg'] or ['.'])."}}, ["op"]),
    _schema("ws_search_files", "Search (grep) text or regex across files in the active IDE workspace.", {"query": {"type": "string", "description": "Text or regex pattern to search."}, "glob_pat": {"type": "string", "description": "Optional filename glob filter (e.g. *.py, src/*.js).", "default": ""}, "regex": {"type": "boolean", "description": "Treat query as regular expression.", "default": False}}, ["query"]),
    _schema("ws_compress", "Compress files or folders from the active IDE workspace into a .zip or .tar.gz archive.", {"paths": {"type": "array", "items": {"type": "string"}, "description": "Relative paths to archive (use [\".\"] for the whole workspace)."}, "output_path": {"type": "string", "description": "Output archive path (e.g. dist/bundle.zip or backup.tar.gz)."}, "fmt": {"type": "string", "enum": ["zip", "tar.gz"], "description": "Archive format: zip or tar.gz.", "default": "zip"}}, ["paths", "output_path"]),
    _schema("ws_extract", "Safely extract a .zip, .tar.gz, .tgz, or .tar archive inside the active IDE workspace.", {"archive_path": {"type": "string", "description": "Relative archive path in workspace."}, "dest_dir": {"type": "string", "description": "Optional destination subfolder (empty for workspace root).", "default": ""}}, ["archive_path"]),
    _schema("ws_read_document", "Convert and read documents (.pdf, .docx, .xlsx, .csv, .json, .html, .md, .txt) in the workspace as clean Markdown.", {"path": {"type": "string", "description": "Relative document path in workspace."}}, ["path"]),
    _schema("ws_send_file", "Send a downloadable file card in chat for a file located in the active IDE workspace.", {"path": {"type": "string", "description": "Relative file path in workspace to send to the user."}, "caption": {"type": "string", "description": "Optional short caption for the attachment card.", "default": ""}}, ["path"]),

    # --- Live Cloud Browser Automation ---
    _schema("browser_open", "Open a public http(s) webpage in live headless Chromium and return screenshot + text + Set-of-Mark [index] elements.", {"url": {"type": "string", "description": "Public https:// or http:// URL."}}, ["url"]),
    _schema("browser_click", "Click an element on the current webpage by Set-of-Mark [index], CSS/text selector, visible text, or (x,y) coordinates.", {"index": {"type": "integer", "description": "Set-of-Mark element [index] from previous browser snapshot."}, "selector": {"type": "string", "description": "CSS selector."}, "text": {"type": "string", "description": "Visible button/link text fallback."}, "x": {"type": "number", "description": "X coordinate (0-1280)."}, "y": {"type": "number", "description": "Y coordinate (0-720)."}}, []),
    _schema("browser_type", "Type text into an input/textarea by Set-of-Mark [index] or CSS selector.", {"text": {"type": "string", "description": "Text to type."}, "index": {"type": "integer", "description": "Set-of-Mark input [index]."}, "selector": {"type": "string", "description": "CSS selector."}, "press_enter": {"type": "boolean", "description": "Press Enter after typing.", "default": False}, "clear_first": {"type": "boolean", "description": "Clear existing value before typing.", "default": True}}, ["text"]),
    _schema("browser_select", "Select an option in a <select> dropdown by Set-of-Mark [index] or CSS selector.", {"index": {"type": "integer", "description": "Set-of-Mark <select> [index]."}, "selector": {"type": "string", "description": "CSS selector."}, "value": {"type": "string", "description": "Option value to select."}, "label": {"type": "string", "description": "Optional visible option label if value is omitted."}}, []),
    _schema("browser_hover", "Hover the mouse cursor over an element by Set-of-Mark [index], CSS selector, or (x,y).", {"index": {"type": "integer", "description": "Set-of-Mark element [index]."}, "selector": {"type": "string", "description": "CSS selector."}, "x": {"type": "number", "description": "X coordinate."}, "y": {"type": "number", "description": "Y coordinate."}}, []),
    _schema("browser_press_key", "Press a keyboard key or shortcut (e.g. Enter, Tab, Escape, ArrowDown, Control+a).", {"key": {"type": "string", "description": "Keyboard key name."}}, ["key"]),
    _schema("browser_scroll", "Scroll the open webpage.", {"direction": {"type": "string", "enum": ["down", "up", "top", "bottom"], "description": "down, up, top, or bottom.", "default": "down"}, "amount": {"type": "integer", "description": "Pixels to scroll (100-2500).", "default": 600}}, []),
    _schema("browser_wait", "Wait for a duration (ms <= 10000), a CSS selector to become visible, or text to appear.", {"ms": {"type": "integer", "description": "Wait duration in milliseconds (max 10000)."}, "selector": {"type": "string", "description": "CSS selector to wait for."}, "text": {"type": "string", "description": "Visible text to wait for."}}, []),
    _schema("browser_tabs", "Manage browser tabs: list, new, switch, or close.", {"op": {"type": "string", "enum": ["list", "new", "switch", "close"], "description": "Tab operation."}, "tab_index": {"type": "integer", "description": "0-based tab index for switch/close."}, "url": {"type": "string", "description": "Optional public URL for op='new'."}}, ["op"]),
    _schema("browser_back", "Navigate back in browser history.", {}, []),
    _schema("browser_forward", "Navigate forward in browser history.", {}, []),
    _schema("browser_reload", "Reload the current webpage.", {}, []),
    _schema("browser_upload_file", "Attach a file from the active IDE workspace to a file input on the page.", {"workspace_path": {"type": "string", "description": "Relative file path in the active workspace."}, "index": {"type": "integer", "description": "Set-of-Mark file input [index]."}, "selector": {"type": "string", "description": "CSS selector for <input type=file>."}}, ["workspace_path"]),
    _schema("browser_extract", "Extract structured content from the current webpage.", {"mode": {"type": "string", "enum": ["markdown", "links", "tables", "elements", "html"], "description": "Extraction mode: markdown, links, tables, elements, or html.", "default": "markdown"}}, []),
    _schema("browser_save_pdf", "Render and save the current webpage as a PDF file inside the active workspace.", {"output_path": {"type": "string", "description": "Optional relative .pdf path in workspace."}}, []),
    _schema("browser_eval_js", "Evaluate a JavaScript expression in the current page context and return JSON-safe result.", {"expression": {"type": "string", "description": "JavaScript expression to evaluate."}}, ["expression"]),
    _schema("browser_session", "Save, load, or clear persistent browser cookies/storage for a named profile.", {"op": {"type": "string", "enum": ["save", "load", "clear"], "description": "Session operation."}, "profile": {"type": "string", "description": "Profile name (e.g. default).", "default": "default"}}, ["op"]),

    # --- Office Suite & Business/Data Analytics ---
    _schema("office_create_docx", "Create a styled Word (.docx) document with headings, paragraphs, bullets, tables, and instant download card.", {"path": {"type": "string", "description": "Output .docx path (e.g. reports/ke_hoach.docx)."}, "title": {"type": "string", "description": "Document main title."}, "subtitle": {"type": "string", "description": "Optional subtitle.", "default": ""}, "author": {"type": "string", "description": "Author name.", "default": "Lưu Vân AI"}, "sections": {"type": "array", "description": "Sections with heading, paragraphs, bullets, table {headers, rows}, callout.", "items": {"type": "object"}}}, ["path", "title", "sections"]),
    _schema("office_create_xlsx", "Create a multi-sheet styled Excel (.xlsx) workbook supporting live Excel formulas (=SUM, =AVERAGE, etc.).", {"path": {"type": "string", "description": "Output .xlsx path (e.g. finance/ngan_sach.xlsx)."}, "sheets": {"type": "array", "description": "Sheets array [{name, headers, rows}]. Use =FORMULA for dynamic totals.", "items": {"type": "object"}}}, ["path", "sheets"]),
    _schema("office_create_pdf", "Create a crisp Unicode Vietnamese PDF document with headings, bullets, and formatted tables.", {"path": {"type": "string", "description": "Output .pdf path (e.g. reports/bao_cao.pdf)."}, "title": {"type": "string", "description": "PDF main title."}, "subtitle": {"type": "string", "description": "Optional subtitle.", "default": ""}, "sections": {"type": "array", "description": "Structured sections list.", "items": {"type": "object"}}}, ["path", "title", "sections"]),
    _schema("office_create_slides", "Create an interactive 16:9 presentation slide deck (.html Canvas-playable and optional .pptx).", {"path": {"type": "string", "description": "Output deck path (e.g. pitch.html or pitch.pptx)."}, "title": {"type": "string", "description": "Deck cover title."}, "subtitle": {"type": "string", "description": "Cover subtitle.", "default": ""}, "theme": {"type": "string", "enum": ["dark", "light"], "description": "Deck color theme.", "default": "dark"}, "slides": {"type": "array", "description": "List of slides [{title, bullets, stat, stat_label, note}].", "items": {"type": "object"}}, "also_pptx": {"type": "boolean", "description": "Also export native .pptx file.", "default": False}}, ["path", "title", "slides"]),
    _schema("data_analyze_file", "Profile CSV, XLSX, or JSON dataset in workspace into column statistics, nulls, and sample rows.", {"path": {"type": "string", "description": "Relative .csv, .xlsx, or .json path in workspace."}, "max_rows": {"type": "integer", "description": "Max rows to scan (default 5000).", "default": 5000}}, ["path"]),

    # --- Claude Cowork & ChatGPT Dot ---
    _schema("plan_update", "Publish or update your multi-step Cowork execution checklist for the user UI.", {"goal": {"type": "string", "description": "Short goal summary."}, "steps": {"type": "array", "description": "Ordered step list.", "items": {"type": "object", "properties": {"title": {"type": "string"}, "status": {"type": "string", "enum": ["pending", "in_progress", "done", "failed"]}}, "required": ["title", "status"]}}}, ["goal", "steps"]),
    _schema("memory_save", "Save an important user preference, coding standard, or project fact to persistent long-term Dot memory.", {"key": {"type": "string", "description": "Short memory label."}, "content": {"type": "string", "description": "Fact or preference to remember."}, "category": {"type": "string", "description": "preference, project, profile, or general.", "default": "general"}}, ["key", "content"]),
    _schema("load_skill", "Load the full actionable playbook and rules for a specialized skill by slug when you need deeper domain guidance mid-task.", {"slug": {"type": "string", "description": "Skill slug from the compact skills index (e.g. systematic-debugging, architect, hallmark-ui)."}}, ["slug"]),
    _schema("session_pin_fact", "Pin a permanent constraint, rule, decision, or user requirement to the current session's lossless memory ledger so it survives compaction.", {"fact": {"type": "string", "description": "Exact constraint, rule, decision, or requirement to preserve."}, "category": {"type": "string", "description": "constraint, decision, file, or preference.", "default": "constraint"}}, ["fact"]),
    _schema("session_get_ledger", "Read the current session's lossless memory ledger (pinned facts, decisions, touched files, active plan, compacted summary).", {}, []),
]

TOOL_GROUPS: dict[str, tuple[str, ...]] = {
    "web_search": ("web_search", "fetch_webpage", "get_current_time"),
    "run_python": ("run_python",),
    "ide_workspace": (
        "ide_list_files", "ide_read_file", "ide_write_file", "ide_edit_file", "ide_multi_edit",
        "ide_delete_file", "ide_run_command", "ws_mkdir", "ws_rename", "ws_find_files",
        "ws_search_files", "ws_git", "ws_compress", "ws_extract", "ws_read_document", "ws_send_file",
    ),
    "office_suite": (
        "office_create_docx", "office_create_xlsx", "office_create_pdf", "office_create_slides",
        "data_analyze_file", "ws_read_document", "ws_send_file",
    ),
    "browser_auto": (
        "browser_open", "browser_click", "browser_type", "browser_select", "browser_hover",
        "browser_press_key", "browser_scroll", "browser_wait", "browser_tabs",
        "browser_back", "browser_forward", "browser_reload", "browser_upload_file",
        "browser_extract", "browser_save_pdf", "browser_eval_js", "browser_session",
    ),
    "cowork_dot": ("plan_update", "memory_save", "get_current_time", "load_skill", "session_pin_fact", "session_get_ledger"),
}

EXTENDED_TOOL_META: list[dict] = [
    {"id": "ide_workspace", "name": "IDE & Canvas", "description": "Tạo/sửa nhiều vùng tệp, Git, nén/giải nén và chạy Python/Node/Bash."},
    {"id": "office_suite", "name": "Văn phòng & Báo cáo", "description": "Tạo Word (.docx), Excel (.xlsx có công thức), PDF tiếng Việt, Slide và phân tích bảng."},
    {"id": "browser_auto", "name": "Browser Auto", "description": "Điều khiển Chromium với Set-of-Mark [index], đa tab, upload/download, xuất PDF và phiên cookie."},
    {"id": "cowork_dot", "name": "Cowork & Dot", "description": "Lập kế hoạch đa bước, lưu bộ nhớ dài hạn và chạy tác vụ tự chủ."},
]

MUTATING_TOOLS = frozenset({
    "ide_run_command",
    "ide_delete_file",
    "ws_rename",
    "ws_compress",
    "ws_extract",
    "browser_click",
    "browser_type",
    "browser_select",
    "browser_press_key",
    "browser_upload_file",
    "browser_eval_js",
    "browser_session",
})
EXTENDED_TOOL_IDS = frozenset(s["function"]["name"] for s in EXTENDED_TOOL_SCHEMAS)


def expand_tool_ids(raw_items: list[str]) -> list[str]:
    valid_all = EXTENDED_TOOL_IDS | {"web_search", "fetch_webpage", "run_python", "get_current_time"}
    out: list[str] = []
    seen: set[str] = set()
    for raw in raw_items:
        item = str(raw or "").strip()
        if item in TOOL_GROUPS:
            for member in TOOL_GROUPS[item]:
                if member not in seen:
                    seen.add(member)
                    out.append(member)
        elif item in valid_all and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def build_extended_prompt_hints(enabled_ids: list[str], ws_id: str) -> list[str]:
    s = set(enabled_ids)
    lines: list[str] = []
    if "ide_workspace" in s or (s & set(TOOL_GROUPS["ide_workspace"])):
        try:
            files = [f"{f['path']} ({f['size']}B)" for f in ide_engine.list_files(ws_id)[:25]]
        except Exception:
            files = []
        flist = ", ".join(files) if files else "(trống)"
        lines.append(
            f"- IDE Workspace `{ws_id}` (tệp hiện có: {flist}): Ghi/sửa mã trực tiếp bằng `ide_write_file`, `ide_edit_file` hoặc `ide_multi_edit` (atomic nhiều đoạn), tìm file bằng `ws_find_files`/`ws_search_files`, quản lý Git bằng `ws_git` và chạy kiểm chứng qua `ide_run_command`."
        )
        lines.append(
            "- Tài liệu, đóng gói & gửi tệp (`ws_read_document`, `ws_compress`, `ws_extract`, `ws_send_file`): Đọc PDF/DOCX/XLSX/CSV qua `ws_read_document`; gửi tệp sản phẩm ngay trong chat qua `ws_send_file`."
        )
    if "office_suite" in s or (s & set(TOOL_GROUPS["office_suite"])):
        lines.append(
            "- Bộ Văn phòng & Dữ liệu (`office_create_docx`, `office_create_xlsx`, `office_create_pdf`, `office_create_slides`, `data_analyze_file`): Tạo trực tiếp file Word/Excel (dùng công thức `=SUM(...)` thật)/PDF tiếng Việt/Slide 16:9 kèm thẻ tải xuống ngay, và dùng `data_analyze_file` soi thống kê trước khi lập báo cáo."
        )
    if "browser_auto" in s or (s & set(TOOL_GROUPS["browser_auto"])):
        lines.append(
            "- Browser Automation Set-of-Mark (`browser_open`, `browser_click`, `browser_type`, `browser_select`, `browser_hover`, `browser_press_key`, `browser_scroll`, `browser_wait`, `browser_tabs`, `browser_back`/`forward`/`reload`, `browser_upload_file`, `browser_extract`, `browser_save_pdf`, `browser_eval_js`, `browser_session`): Sau `browser_open`, ưu tiên dùng chỉ số Set-of-Mark `[index]` để bấm/nhập/chọn chính xác (hoặc `selector`/`x,y`), dùng `browser_extract` theo mode `markdown`/`links`/`tables`/`elements`/`html`, `browser_tabs` cho đa tab và `browser_save_pdf` khi cần lưu PDF vào workspace."
        )
    if "cowork_dot" in s or (s & set(TOOL_GROUPS["cowork_dot"])):
        lines.append(
            "- Cowork, Dot & Session Memory (`plan_update`, `memory_save`, `load_skill`, `session_pin_fact`, `session_get_ledger`): Với tác vụ nhiều bước, cập nhật checklist bằng `plan_update`; dùng `session_pin_fact` để ghim vĩnh viễn ràng buộc/quyết định quan trọng của phiên; dùng `session_get_ledger` đọc sổ tay phiên; dùng `load_skill(slug)` khi cần nạp sâu hướng dẫn từ danh mục kỹ năng."
        )
    mem_txt = dot_engine.format_memory_prompt()
    if mem_txt:
        lines.append("\n" + mem_txt)
    cfg = dot_engine.get_config()
    if cfg.get("custom_instructions"):
        lines.append(f"\nChỉ dẫn Dot mặc định: {cfg['custom_instructions']}")
    return lines


def _compact_browser_state(res: dict) -> dict:
    # Full screenshot goes in SSE browser_frame; keep LLM text compact without base64 bloat.
    return {k: v for k, v in res.items() if k != "screenshot_b64"}


def _fmt_browser_for_llm(res: dict, action: str = "") -> str:
    if not res.get("ok"):
        return f"Lỗi trình duyệt: {res.get('error') or res.get('summary')}"
    parts = [f"URL: {res.get('url')}", f"Tiêu đề: {res.get('title')}"]
    tabs = res.get("tabs") or []
    if isinstance(tabs, list) and (len(tabs) > 1 or action == "tabs"):
        tab_lines = [
            f"{'*' if t.get('active') else ' '} [{t.get('index')}] {t.get('title') or '(untitled)'} — {t.get('url')}"
            for t in tabs[:12]
        ]
        parts.append("Các tab đang mở:\n" + "\n".join(tab_lines))
    if res.get("workspace_path"):
        parts.append(f"Đã lưu tệp vào workspace: {res['workspace_path']}")
    if res.get("session_profile"):
        parts.append(f"Hồ sơ phiên: {res['session_profile']}")
    if action == "eval_js" and "eval_result" in res:
        try:
            ev_txt = json.dumps(res["eval_result"], ensure_ascii=False, indent=2)
        except TypeError:
            ev_txt = str(res["eval_result"])
        parts.append("Kết quả JS:\n" + ev_txt[:4000])
    if action == "extract" and res.get("extracted") is not None:
        raw_ex = res["extracted"]
        ex_txt = raw_ex if isinstance(raw_ex, str) else json.dumps(raw_ex, ensure_ascii=False, indent=2)
        parts.append(f"Dữ liệu trích xuất ({res.get('extract_mode') or 'markdown'}):\n" + ex_txt[:6000])
    downloads = res.get("downloads") or []
    if downloads:
        dl_lines = [f"- {d.get('name')} -> `{d.get('workspace_path')}` ({d.get('size', 0)}B)" for d in downloads[-5:]]
        parts.append("Tệp đã tải về workspace:\n" + "\n".join(dl_lines))
    els = res.get("elements") or []
    el_lines = [
        f"[{e['index']}] <{e['tag']}{' type=' + e['type'] if e.get('type') else ''}> {e.get('text') or e.get('placeholder') or e.get('href') or e.get('role') or '(no text)'}"
        for e in els[:45]
    ]
    if el_lines:
        parts.append("Phần tử Set-of-Mark (dùng `index` trong browser_click / browser_type / browser_select / browser_hover):\n" + "\n".join(el_lines))
    net_errs = [n for n in (res.get("network_logs") or []) if not n.get("ok") or int(n.get("status") or 0) >= 400][-4:]
    if net_errs:
        parts.append("Lỗi mạng gần đây:\n" + "\n".join(f"- {n.get('status')} {n.get('method', '')} {n.get('url')}" for n in net_errs))
    txt = str(res.get("text_excerpt") or "")[:4500]
    if txt and action != "extract":
        parts.append("Nội dung hiển thị:\n" + txt)
    return "\n\n".join(parts)


def _ws_event(ws_id: str, active_file: str | None = None, preview_exts: tuple[str, ...] = (".html", ".htm", ".css", ".js", ".svg")) -> dict:
    return {
        "workspace_id": ws_id,
        "files": ide_engine.list_files(ws_id),
        "dirs": ide_engine.list_dirs(ws_id),
        "active_file": active_file,
        "preview_ready": bool(active_file and str(active_file).endswith(preview_exts)),
    }


def _build_file_event(ws_id: str, norm_path: str, caption: str = "") -> tuple[int, dict]:
    root = ide_engine._ws_root(ws_id)
    target, clean_rel = ide_engine._jail_path(root, norm_path)
    size = target.stat().st_size if target.is_file() else 0
    mime, _ = mimetypes.guess_type(str(target))
    if target.suffix.lower() == ".svg":
        mime = "image/svg+xml"
    mime = mime or "application/octet-stream"
    return size, {
        "workspace_id": ws_id,
        "path": clean_rel,
        "name": Path(clean_rel).name,
        "size": size,
        "mime": mime,
        "caption": str(caption or "").strip(),
        "download_url": f"/api/workspace/{ws_id}/download?path={urllib.parse.quote(clean_rel)}",
    }


def dispatch_extended(name: str, args: dict, ws_id: str, session_id: str = "default") -> dict | None:
    try:
        safe_sid = context_engine.validate_session_id(session_id)
    except ValueError:
        safe_sid = "default"
    if name == "ide_list_files":
        files = ide_engine.list_files(ws_id)
        dirs = ide_engine.list_dirs(ws_id)
        summary = f"Workspace `{ws_id}` có {len(files)} tệp, {len(dirs)} thư mục"
        file_lines = [f"- {f['path']} ({f['size']} bytes)" for f in files]
        dir_lines = [f"- {d}/ (thư mục)" for d in dirs]
        out = "\n".join(dir_lines + file_lines) or "(Workspace trống)"
        return {"ok": True, "summary": summary, "sources": [], "output": out}

    if name == "ide_read_file":
        res = ide_engine.read_file(ws_id, args.get("path", ""))
        return {
            "ok": bool(res.get("ok")),
            "summary": f"Đã đọc {res.get('path')}" if res.get("ok") else (res.get("error") or "Lỗi đọc tệp"),
            "sources": [],
            "output": res.get("content") if res.get("ok") else str(res.get("error") or "Lỗi đọc tệp"),
        }

    if name == "ide_write_file":
        path_arg = str(args.get("path", ""))
        res = ide_engine.write_file(ws_id, path_arg, str(args.get("content", "")))
        ok = bool(res.get("ok"))
        out_res: dict = {
            "ok": ok,
            "summary": f"Đã ghi {res.get('path')} ({res.get('size', 0)}B)" if ok else (res.get("error") or "Lỗi ghi tệp"),
            "sources": [],
            "output": f"Đã lưu tệp `{res.get('path')}` ({res.get('size', 0)} bytes) vào workspace `{ws_id}`." if ok else str(res.get("error")),
        }
        if ok:
            if res.get("path"):
                context_engine.record_touched_file(safe_sid, str(res["path"]))
            out_res["workspace_event"] = _ws_event(ws_id, active_file=res.get("path"))
        return out_res

    if name == "ide_edit_file":
        res = ide_engine.edit_file(ws_id, str(args.get("path", "")), str(args.get("target", "")), str(args.get("replacement", "")))
        ok = bool(res.get("ok"))
        out_res = {
            "ok": ok,
            "summary": f"Đã sửa {res.get('path')}" if ok else (res.get("error") or "Lỗi sửa tệp"),
            "sources": [],
            "output": f"Đã cập nhật {res.get('replacements', 1)} vị trí trong `{res.get('path')}`." if ok else str(res.get("error")),
        }
        if ok:
            if res.get("path"):
                context_engine.record_touched_file(safe_sid, str(res["path"]))
            out_res["workspace_event"] = _ws_event(ws_id, active_file=res.get("path"))
        return out_res

    if name == "ide_multi_edit":
        raw_edits = args.get("edits") if isinstance(args.get("edits"), list) else []
        res = ide_engine.multi_edit_file(ws_id, str(args.get("path", "")), raw_edits)
        ok = bool(res.get("ok"))
        out_res = {
            "ok": ok,
            "summary": f"Đã sửa {res.get('edits_applied', 0)} đoạn trong {res.get('path')}" if ok else (res.get("error") or "Lỗi sửa nhiều đoạn"),
            "sources": [],
            "output": f"Đã cập nhật nguyên tử {res.get('edits_applied', 0)} đoạn trong `{res.get('path')}`." if ok else str(res.get("error")),
        }
        if ok:
            if res.get("path"):
                context_engine.record_touched_file(safe_sid, str(res["path"]))
            out_res["workspace_event"] = _ws_event(ws_id, active_file=res.get("path"))
        return out_res

    if name == "ws_find_files":
        res = ide_engine.find_files(ws_id, str(args.get("pattern", "*")), int(args.get("max_results", 200) or 200))
        matches = res.get("matches") or []
        lines = [
            f"- `{m['path']}` ({m['size']}B" + (f", {m['lines']} dòng)" if m.get("lines") is not None else ", binary)")
            for m in matches[:150]
        ]
        return {
            "ok": True,
            "summary": f"Tìm thấy {res.get('count', 0)} tệp ({res.get('pattern')})",
            "sources": [],
            "output": "\n".join(lines) or f"Không có tệp nào khớp `{res.get('pattern')}`.",
        }

    if name == "ws_git":
        res = ide_engine.git_command(ws_id, str(args.get("op", "")), args.get("args"))
        ok = bool(res.get("ok"))
        out_res = {
            "ok": ok,
            "summary": f"git {res.get('op', args.get('op', ''))} ({'OK' if ok else 'ERR'})",
            "sources": [],
            "output": str(res.get("output") or ""),
        }
        if ok and str(res.get("op") or "") in ("init", "checkout", "stash", "commit"):
            out_res["workspace_event"] = _ws_event(ws_id, active_file=None)
        return out_res

    if name == "ide_delete_file":
        res = ide_engine.delete_file(ws_id, str(args.get("path", "")))
        ok = bool(res.get("ok"))
        out_res = {
            "ok": ok,
            "summary": f"Đã xóa {res.get('path')}" if ok else (res.get("error") or "Lỗi xóa tệp"),
            "sources": [],
            "output": f"Đã xóa `{res.get('path')}`." if ok else str(res.get("error")),
        }
        if ok:
            out_res["workspace_event"] = _ws_event(ws_id, active_file=None)
        return out_res

    if name == "ide_run_command":
        res = ide_engine.run_workspace_command(
            ws_id,
            command=str(args.get("command", "")),
            language=str(args.get("language", "auto")),
            entry=str(args.get("entry", "")),
        )
        arts = [a["path"] for a in (res.get("artifacts") or [])]
        art_note = f"\nTệp đầu ra (artifacts): {', '.join(arts)}" if arts else ""
        return {
            "ok": bool(res.get("ok")),
            "summary": f"IDE thoát mã {res.get('exit_code')} ({res.get('duration_ms', 0)}ms)",
            "sources": [],
            "output": f"{res.get('output', '')}{art_note}",
            "workspace_event": {
                "workspace_id": ws_id,
                "files": res.get("files") or ide_engine.list_files(ws_id),
                "dirs": ide_engine.list_dirs(ws_id),
                "run_result": {k: v for k, v in res.items() if k != "files"},
                "preview_ready": any(p.endswith((".html", ".svg", ".png", ".jpg")) for p in arts),
            },
        }

    if name == "ws_mkdir":
        res = ide_engine.mkdir_path(ws_id, str(args.get("path", "")))
        ok = bool(res.get("ok"))
        out_res = {
            "ok": ok,
            "summary": f"Đã tạo thư mục {res.get('path')}" if ok else (res.get("error") or "Lỗi tạo thư mục"),
            "sources": [],
            "output": f"Đã tạo thư mục `{res.get('path')}` trong workspace `{ws_id}`." if ok else str(res.get("error")),
        }
        if ok:
            out_res["workspace_event"] = _ws_event(ws_id, active_file=None)
        return out_res

    if name == "ws_rename":
        res = ide_engine.rename_path(ws_id, str(args.get("old_path", "")), str(args.get("new_path", "")))
        ok = bool(res.get("ok"))
        out_res = {
            "ok": ok,
            "summary": f"Đã đổi tên {res.get('old_path')} -> {res.get('new_path')}" if ok else (res.get("error") or "Lỗi đổi tên"),
            "sources": [],
            "output": f"Đã đổi tên `{res.get('old_path')}` thành `{res.get('new_path')}`." if ok else str(res.get("error")),
        }
        if ok:
            active = None if res.get("is_dir") else res.get("new_path")
            out_res["workspace_event"] = _ws_event(ws_id, active_file=active)
        return out_res

    if name == "ws_search_files":
        res = ide_engine.search_workspace(
            ws_id,
            str(args.get("query", "")),
            glob_pat=str(args.get("glob_pat", "") or ""),
            regex=bool(args.get("regex", False)),
        )
        ok = bool(res.get("ok"))
        matches = res.get("matches") or []
        if not ok:
            return {"ok": False, "summary": "Lỗi tìm kiếm", "sources": [], "output": str(res.get("error") or "Lỗi tìm kiếm")}
        body = "\n".join(f"{m['path']}:{m['line']}: {m['preview']}" for m in matches) or "(Không tìm thấy kết quả khớp)"
        if res.get("truncated"):
            body += "\n...[đã giới hạn ở 100 kết quả]"
        return {
            "ok": True,
            "summary": f"Tìm thấy {len(matches)} vị trí khớp",
            "sources": [],
            "output": body,
        }

    if name == "ws_compress":
        raw_paths = args.get("paths")
        paths = [str(p) for p in raw_paths] if isinstance(raw_paths, list) else ([str(raw_paths)] if raw_paths else [])
        res = ide_engine.compress_paths(
            ws_id,
            paths,
            str(args.get("output_path", "")),
            fmt=str(args.get("fmt", "zip") or "zip"),
        )
        ok = bool(res.get("ok"))
        out_res = {
            "ok": ok,
            "summary": f"Đã nén {res.get('file_count', 0)} tệp -> {res.get('path')}" if ok else (res.get("error") or "Lỗi nén tệp"),
            "sources": [],
            "output": f"Đã tạo tệp nén `{res.get('path')}` ({res.get('file_count', 0)} tệp, {res.get('size', 0)} bytes)." if ok else str(res.get("error")),
        }
        if ok:
            out_res["workspace_event"] = _ws_event(ws_id, active_file=None)
        return out_res

    if name == "ws_extract":
        res = ide_engine.extract_archive(
            ws_id,
            str(args.get("archive_path", "")),
            dest_dir=str(args.get("dest_dir", "") or ""),
        )
        ok = bool(res.get("ok"))
        out_res = {
            "ok": ok,
            "summary": f"Đã giải nén {res.get('count', 0)} tệp" if ok else (res.get("error") or "Lỗi giải nén"),
            "sources": [],
            "output": f"Đã giải nén {res.get('count', 0)} tệp từ `{res.get('archive')}` ({res.get('total_bytes', 0)} bytes)." if ok else str(res.get("error")),
        }
        if ok:
            out_res["workspace_event"] = _ws_event(ws_id, active_file=None)
        return out_res

    if name == "ws_read_document":
        res = ide_engine.convert_file_to_markdown(ws_id, str(args.get("path", "")))
        ok = bool(res.get("ok"))
        return {
            "ok": ok,
            "summary": f"Đã đọc tài liệu {res.get('path')} ({res.get('engine')})" if ok else (res.get("error") or "Lỗi đọc tài liệu"),
            "sources": [],
            "output": str(res.get("markdown") or "") if ok else str(res.get("error") or "Lỗi đọc tài liệu"),
        }

    if name == "ws_send_file":
        root = ide_engine._ws_root(ws_id)
        target, norm_path = ide_engine._jail_path(root, str(args.get("path", "")))
        if target.is_symlink() or not target.is_file():
            return {
                "ok": False,
                "summary": f"Không tìm thấy {norm_path}",
                "sources": [],
                "output": f"Lỗi: không tìm thấy tệp `{norm_path}` trong workspace `{ws_id}`.",
            }
        caption = str(args.get("caption") or "").strip()
        size, fev = _build_file_event(ws_id, norm_path, caption=caption)
        return {
            "ok": True,
            "summary": f"Đã đính kèm tệp {fev['name']} ({size}B)",
            "sources": [],
            "output": f"Đã gửi thẻ tải xuống tệp `{norm_path}` ({size} bytes) trong chat.",
            "file_event": fev,
        }

    if name in ("office_create_docx", "office_create_xlsx", "office_create_pdf", "office_create_slides"):
        if name == "office_create_docx":
            res = office_engine.create_docx(
                ws_id,
                str(args.get("path", "report.docx")),
                str(args.get("title", "Báo cáo")),
                subtitle=str(args.get("subtitle", "")),
                author=str(args.get("author", "Lưu Vân AI")),
                sections=args.get("sections"),
            )
            kind_lbl = "Word (.docx)"
        elif name == "office_create_xlsx":
            res = office_engine.create_xlsx(
                ws_id,
                str(args.get("path", "sheet.xlsx")),
                sheets=args.get("sheets"),
            )
            kind_lbl = "Excel (.xlsx)"
        elif name == "office_create_pdf":
            res = office_engine.create_pdf(
                ws_id,
                str(args.get("path", "report.pdf")),
                str(args.get("title", "Báo cáo")),
                subtitle=str(args.get("subtitle", "")),
                sections=args.get("sections"),
            )
            kind_lbl = "PDF"
        else:
            res = office_engine.create_slides(
                ws_id,
                str(args.get("path", "deck.html")),
                str(args.get("title", "Bài thuyết trình")),
                subtitle=str(args.get("subtitle", "")),
                theme=str(args.get("theme", "dark")),
                slides=args.get("slides"),
                also_pptx=bool(args.get("also_pptx", False)),
            )
            kind_lbl = "Slide thuyết trình"

        if not res.get("ok"):
            return {"ok": False, "summary": f"Lỗi tạo {kind_lbl}", "sources": [], "output": str(res.get("error") or "Không thể tạo tệp")}

        out_path = str(res["path"])
        context_engine.record_touched_file(safe_sid, out_path)
        size, fev = _build_file_event(ws_id, out_path, caption=kind_lbl)
        extra_msg = f" (kèm {res['pptx_path']})" if res.get("pptx_path") else ""
        return {
            "ok": True,
            "summary": f"Đã tạo {kind_lbl} {out_path} ({size}B)",
            "sources": [],
            "output": f"Đã tạo thành công {kind_lbl} `{out_path}` ({size} bytes){extra_msg} và gửi thẻ tải xuống trong chat.",
            "workspace_event": _ws_event(ws_id, active_file=out_path),
            "file_event": fev,
        }

    if name == "data_analyze_file":
        res = office_engine.analyze_data_file(ws_id, str(args.get("path", "")), int(args.get("max_rows", 5000) or 5000))
        ok = bool(res.get("ok"))
        return {
            "ok": ok,
            "summary": str(res.get("summary") or (res.get("error") or "Lỗi phân tích dữ liệu")),
            "sources": [],
            "output": str(res.get("markdown") or "") if ok else str(res.get("error") or "Lỗi phân tích dữ liệu"),
        }

    # --- Browser actions ---
    browser_map = {
        "browser_open": ("open", lambda a: {"url": a.get("url", ""), "workspace_id": ws_id}),
        "browser_click": ("click", lambda a: {"index": a.get("index"), "selector": a.get("selector"), "text": a.get("text"), "x": a.get("x"), "y": a.get("y"), "workspace_id": ws_id}),
        "browser_type": ("type", lambda a: {"text": a.get("text", ""), "index": a.get("index"), "selector": a.get("selector"), "press_enter": bool(a.get("press_enter", a.get("submit", False))), "clear_first": bool(a.get("clear_first", a.get("clear", True))), "workspace_id": ws_id}),
        "browser_select": ("select", lambda a: {"index": a.get("index"), "selector": a.get("selector"), "value": a.get("value"), "label": a.get("label"), "workspace_id": ws_id}),
        "browser_hover": ("hover", lambda a: {"index": a.get("index"), "selector": a.get("selector"), "x": a.get("x"), "y": a.get("y"), "workspace_id": ws_id}),
        "browser_press_key": ("press_key", lambda a: {"key": a.get("key", "Enter"), "workspace_id": ws_id}),
        "browser_scroll": ("scroll", lambda a: {"direction": a.get("direction", "down"), "amount": a.get("amount", 600), "workspace_id": ws_id}),
        "browser_wait": ("wait", lambda a: {"ms": a.get("ms"), "selector": a.get("selector"), "text": a.get("text"), "workspace_id": ws_id}),
        "browser_tabs": ("tabs", lambda a: {"op": a.get("op", "list"), "tab_index": a.get("tab_index"), "url": a.get("url"), "workspace_id": ws_id}),
        "browser_back": ("back", lambda a: {"workspace_id": ws_id}),
        "browser_forward": ("forward", lambda a: {"workspace_id": ws_id}),
        "browser_reload": ("reload", lambda a: {"workspace_id": ws_id}),
        "browser_upload_file": ("upload_file", lambda a: {"workspace_path": a.get("workspace_path", a.get("path", "")), "index": a.get("index"), "selector": a.get("selector"), "workspace_id": ws_id}),
        "browser_extract": ("extract", lambda a: {"mode": a.get("mode", "markdown"), "workspace_id": ws_id}),
        "browser_save_pdf": ("save_pdf", lambda a: {"output_path": a.get("output_path"), "workspace_id": ws_id}),
        "browser_eval_js": ("eval_js", lambda a: {"expression": a.get("expression", ""), "workspace_id": ws_id}),
        "browser_session": ("session", lambda a: {"op": a.get("op", "save"), "profile": a.get("profile", "default"), "workspace_id": ws_id}),
    }
    if name in browser_map:
        action, arg_fn = browser_map[name]
        res = browser_engine.get_browser().dispatch(action, arg_fn(args))
        out_res = {
            "ok": bool(res.get("ok")),
            "summary": str(res.get("summary") or action),
            "sources": [],
            "output": _fmt_browser_for_llm(res, action=action),
            "browser_event": res,
        }
        if res.get("ok") and (res.get("workspace_path") or res.get("downloads")):
            out_res["workspace_event"] = _ws_event(ws_id, active_file=None)
        return out_res

    if name == "plan_update":
        goal = str(args.get("goal") or "").strip()[:200]
        raw_steps = args.get("steps") if isinstance(args.get("steps"), list) else []
        steps = [
            {
                "title": str(st.get("title") or "").strip()[:140],
                "status": st.get("status") if st.get("status") in ("pending", "in_progress", "done", "failed") else "pending",
            }
            for st in raw_steps[:12]
            if isinstance(st, dict) and str(st.get("title") or "").strip()
        ]
        context_engine.update_plan_state(safe_sid, goal, steps)
        done_cnt = sum(1 for st in steps if st["status"] == "done")
        return {
            "ok": True,
            "summary": f"Kế hoạch Cowork ({done_cnt}/{len(steps)} bước)",
            "sources": [],
            "output": f"Đã cập nhật kế hoạch: {goal} ({done_cnt}/{len(steps)} hoàn tất).",
            "plan_event": {"goal": goal, "steps": steps},
        }

    if name == "memory_save":
        res = dot_engine.save_memory(str(args.get("key", "")), str(args.get("content", "")), str(args.get("category", "general")))
        ok = bool(res.get("ok"))
        return {
            "ok": ok,
            "summary": f"Đã lưu ghi nhớ: {args.get('key')}" if ok else str(res.get("error")),
            "sources": [],
            "output": f"Đã lưu vào bộ nhớ dài hạn: {args.get('key')}." if ok else str(res.get("error")),
            "memory_saved": ok,
        }

    if name == "load_skill":
        slug = str(args.get("slug") or "").strip()
        sk = skills_engine.get_skill_playbook(slug)
        if not sk:
            avail = ", ".join(s["slug"] for s in skills_engine.list_skills()[:16])
            return {
                "ok": False,
                "summary": f"Không tìm thấy kỹ năng '{slug}'",
                "sources": [],
                "output": f"Lỗi: không tồn tại kỹ năng `{slug}`. Một số slug khả dụng: {avail}...",
            }
        if sk.get("mode") == "off":
            return {
                "ok": False,
                "summary": f"Kỹ năng '{sk['slug']}' đang bị tắt",
                "sources": [],
                "output": f"Kỹ năng `{sk['slug']}` hiện đang ở chế độ Tắt (`off`) theo cấu hình người dùng.",
            }
        body = (
            f"### Kỹ năng đã nạp: {sk['name']} (`{sk['slug']}` · nguồn `{sk['source']}`)\n"
            f"Tóm tắt: {sk['summary']}\n\n"
            f"{sk['instructions']}"
        )
        return {
            "ok": True,
            "summary": f"Đã nạp kỹ năng {sk['slug']}",
            "sources": [],
            "output": body,
            "skill": sk,
        }

    if name == "session_pin_fact":
        fact = str(args.get("fact") or "").strip()
        category = str(args.get("category") or "constraint").strip() or "constraint"
        res = context_engine.pin_fact(safe_sid, fact, category=category)
        if not res.get("ok"):
            return {
                "ok": False,
                "summary": "Lỗi ghim bộ nhớ phiên",
                "sources": [],
                "output": str(res.get("error") or "Không thể ghim sự thật vào phiên."),
            }
        pinned = res["fact"]
        return {
            "ok": True,
            "summary": f"Đã ghim vào phiên {safe_sid}",
            "sources": [],
            "output": f"Đã ghim bất biến vào sổ tay phiên `{safe_sid}`: [{pinned['category']}] {pinned['text']}",
            "session_event": res["state"],
        }

    if name == "session_get_ledger":
        state = context_engine.get_session_state(safe_sid)
        ledger_txt = context_engine.format_ledger_block(safe_sid)
        return {
            "ok": True,
            "summary": f"Sổ tay phiên {safe_sid} ({len(state.get('pinned_facts') or [])} ghim)",
            "sources": [],
            "output": ledger_txt or f"Sổ tay phiên `{safe_sid}` hiện đang trống (chưa có ghim, tệp chạm hay bản nén).",
            "ledger": state,
        }

    return None
