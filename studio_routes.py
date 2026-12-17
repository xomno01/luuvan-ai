"""Authenticated REST routes and Dot background turn runner for Luu Van Studio v2.0."""

from __future__ import annotations

import base64
import binascii
import html as html_mod
import http.client
import json
from pathlib import Path
import re
import urllib.parse

import api_keys_engine
import browser_engine
import context_engine
import dot_engine
import engine_manager
import harness_engine
import ide_engine
import skills_engine
from tools_engine import build_tool_system_prompt, execute_tool, expand_tools_enabled, get_tools_for_ollama

UPLOAD_JSON_MAX_BYTES = 20 * 1024 * 1024
UPLOAD_DECODED_MAX_BYTES = 15 * 1024 * 1024
ALLOWED_BROWSER_ACTIONS = frozenset({
    "open",
    "click",
    "click_xy",
    "type",
    "select",
    "hover",
    "press_key",
    "scroll",
    "wait",
    "back",
    "forward",
    "reload",
    "tabs",
    "upload_file",
    "save_pdf",
    "full_screenshot",
    "extract",
    "eval_js",
    "session",
    "toggle_som",
    "close",
    "get_state",
})


def _safe_content_disposition(rel_path: str) -> str:
    raw_name = Path(str(rel_path or "download").replace("\\", "/")).name or "download"
    clean_utf8 = re.sub(r'[\x00-\x1f\x7f"\\;]', "_", raw_name).strip() or "download"
    ascii_fallback = re.sub(r"[^A-Za-z0-9._-]", "_", clean_utf8).lstrip(".") or "download"
    quoted_utf8 = urllib.parse.quote(clean_utf8, safe="")
    return f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{quoted_utf8}'


def _extract_tool_calls(msg: dict, round_idx: int, start_idx: int) -> list[dict]:
    raw_calls = msg.get("tool_calls")
    if not isinstance(raw_calls, list) or not raw_calls:
        return []
    out: list[dict] = []
    for tc in raw_calls:
        if not isinstance(tc, dict):
            continue
        fn = tc.get("function")
        if not isinstance(fn, dict):
            continue
        fn_name = str(fn.get("name") or "").strip()
        if not fn_name:
            continue
        raw_args = fn.get("arguments")
        fn_args: dict = {}
        if isinstance(raw_args, dict):
            fn_args = dict(raw_args)
        elif isinstance(raw_args, str) and raw_args.strip():
            try:
                parsed = json.loads(raw_args)
                if isinstance(parsed, dict):
                    fn_args = parsed
            except json.JSONDecodeError:
                fn_args = {}
        call_id = str(tc.get("id") or f"call_{round_idx}_{start_idx + len(out)}")
        out.append({"call_id": call_id, "name": fn_name, "args": fn_args})
    return out


def run_dot_background_task(
    ollama_host: str, ollama_port: int, model: str, gpu_label: str, task: dict
) -> dict:
    """Execute one autonomous Dot task headlessly against local Ollama with full tools."""
    prompt = str(task.get("prompt") or "").strip()
    raw_tools = task.get("tools_enabled") or ["web_search", "run_python"]
    expanded = expand_tools_enabled([str(x) for x in raw_tools])
    ollama_tools = get_tools_for_ollama(expanded)
    sys_prompt = build_tool_system_prompt(expanded, gpu_label, workspace_id="default") if ollama_tools else (
        f"Bạn là Lưu Vân Dot chạy nền 24/7 trên GPU riêng ({gpu_label}). Trả lời trực diện, đầy đủ bằng tiếng Việt."
    )
    messages: list[dict] = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": prompt},
    ]
    tool_trace: list[str] = []
    final_answer = ""

    for round_idx in range(8):
        payload: dict = {
            "model": model,
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {"num_ctx": 65536, "num_predict": 2048, "temperature": 0.4},
        }
        if ollama_tools and round_idx < 7:
            payload["tools"] = ollama_tools
        conn = http.client.HTTPConnection(ollama_host, ollama_port, timeout=180)
        try:
            conn.request("POST", "/api/chat", body=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", errors="replace")
            if resp.status >= 400:
                return {"ok": False, "summary": f"Ollama HTTP {resp.status}", "error": raw[:400], "tool_calls": tool_trace}
            data = json.loads(raw)
        finally:
            conn.close()

        msg = data.get("message") if isinstance(data.get("message"), dict) else {}
        content = str(msg.get("content") or "")
        calls = _extract_tool_calls(msg, round_idx, 0)
        if not calls or round_idx >= 7:
            final_answer = content.strip()
            break

        messages.append({
            "role": "assistant",
            "content": content,
            "tool_calls": [{"function": {"name": c["name"], "arguments": c["args"]}} for c in calls],
        })
        for c in calls:
            res = execute_tool(c["name"], c["args"], context={"workspace_id": "default", "session_id": "dot_bg"})
            tool_trace.append(f"{c['name']}: {res.get('summary', '')}")
            messages.append({"role": "tool", "tool_name": c["name"], "content": str(res.get("output") or "")[:12000]})

    first_line = (final_answer.splitlines()[0] if final_answer else "Hoàn tất tác vụ nền")[:140]
    return {"ok": True, "summary": first_line, "answer": final_answer, "tool_calls": tool_trace}


def _send_binary(handler, status: int, data: bytes, content_type: str, extra: dict | None = None) -> None:
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "no-store")
    handler._send_security_headers(is_v1=False)
    if extra:
        for k, v in extra.items():
            handler.send_header(k, v)
    handler.end_headers()
    handler.wfile.write(data)


def _send_sandbox_html(handler, status: int, html_text: str) -> None:
    """Serve Canvas preview HTML with relaxed inline sandbox CSP isolated from parent origin."""
    raw = str(html_text or "").encode("utf-8", errors="replace")
    handler.send_response(status)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Frame-Options", "SAMEORIGIN")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("Referrer-Policy", "no-referrer")
    handler.send_header(
        "Content-Security-Policy",
        "sandbox allow-scripts allow-forms allow-modals allow-popups; "
        "default-src * 'unsafe-inline' 'unsafe-eval' data: blob:; "
        "script-src * 'unsafe-inline' 'unsafe-eval' data: blob:; "
        "style-src * 'unsafe-inline' data: blob:; "
        "img-src * data: blob:; "
        "font-src * data: blob:; "
        "frame-ancestors 'self'",
    )
    handler.end_headers()
    handler.wfile.write(raw)


def _qs(raw_query: str, key: str, default: str = "") -> str:
    params = urllib.parse.parse_qs(raw_query)
    vals = params.get(key)
    return str(vals[0]) if vals else default


def _ws_path(path: str) -> tuple[str, str] | None:
    parts = [urllib.parse.unquote(p) for p in path.split("/") if p]
    if len(parts) >= 4 and parts[0] == "api" and parts[1] == "workspace":
        return parts[2], "/".join(parts[3:])
    return None


def _session_path(path: str) -> tuple[str, list[str]] | None:
    parts = [urllib.parse.unquote(p) for p in path.split("/") if p]
    if len(parts) >= 4 and parts[0] == "api" and parts[1] == "session":
        return parts[2], parts[3:]
    return None


def handle_studio_get(handler, path: str, raw_query: str) -> bool:
    if path == "/api/workspaces":
        handler._send_json(200, {"ok": True, "workspaces": ide_engine.list_workspaces()})
        return True

    if ws := _ws_path(path):
        ws_id, tail = ws
        try:
            if tail == "files":
                dirs = ide_engine.list_dirs(ws_id) if hasattr(ide_engine, "list_dirs") else []
                handler._send_json(
                    200,
                    {
                        "ok": True,
                        "workspace_id": ide_engine.validate_ws_id(ws_id),
                        "files": ide_engine.list_files(ws_id),
                        "dirs": dirs,
                    },
                )
                return True
            if tail == "file":
                res = ide_engine.read_file(ws_id, _qs(raw_query, "path"))
                status = 200 if (res.get("ok") or res.get("is_binary")) else 404
                handler._send_json(status, res)
                return True
            if tail == "search":
                q = _qs(raw_query, "q") or _qs(raw_query, "query")
                glob_pat = _qs(raw_query, "glob") or _qs(raw_query, "glob_pat")
                regex_flag = _qs(raw_query, "regex").strip().lower() in ("1", "true", "yes", "on")
                res = ide_engine.search_workspace(ws_id, q, glob_pat=glob_pat, regex=regex_flag)
                handler._send_json(200 if res.get("ok") else 400, res)
                return True
            if tail == "diff":
                rel_path = _qs(raw_query, "path")
                rev_raw = _qs(raw_query, "rev") or _qs(raw_query, "rev_index")
                rev_arg: int | str = rev_raw if rev_raw != "" else -1
                res = ide_engine.get_file_diff(ws_id, rel_path, rev_arg)
                status = 200 if res.get("ok") else (400 if "không hợp lệ" in str(res.get("error") or "") else 404)
                handler._send_json(status, res)
                return True
            if tail == "download":
                rel_path = _qs(raw_query, "path")
                art = ide_engine.read_artifact(ws_id, rel_path)
                if art is None:
                    handler._send_json(404, {"ok": False, "error": "Không tìm thấy tệp để tải xuống."})
                    return True
                raw_bytes, ctype = art
                _send_binary(
                    handler,
                    200,
                    raw_bytes,
                    ctype,
                    {"Content-Disposition": _safe_content_disposition(rel_path)},
                )
                return True
            if tail == "history":
                items = ide_engine.get_file_history(ws_id, _qs(raw_query, "path"))
                handler._send_json(200, {"ok": True, "history": items})
                return True
            if tail == "preview":
                res = ide_engine.build_canvas_preview(ws_id, _qs(raw_query, "entry", "index.html"))
                handler._send_json(200 if res.get("ok") else 404, res)
                return True
            if tail == "sandbox":
                res = ide_engine.build_canvas_preview(ws_id, _qs(raw_query, "entry", "index.html"))
                if res.get("ok") and res.get("html"):
                    _send_sandbox_html(handler, 200, str(res["html"]))
                else:
                    err_msg = html_mod.escape(str(res.get("error") or "Chưa có HTML để xem trước."))
                    _send_sandbox_html(
                        handler,
                        200,
                        f"<!DOCTYPE html><html lang='vi'><head><meta charset='utf-8'><style>body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#0c0d14;color:#b8b4aa;font-family:system-ui,sans-serif;padding:24px;text-align:center}}</style></head><body><p>{err_msg}</p></body></html>",
                    )
                return True
            if tail == "artifact":
                art = ide_engine.read_artifact(ws_id, _qs(raw_query, "path"))
                if art is None:
                    handler._send_json(404, {"ok": False, "error": "Không tìm thấy artifact."})
                    return True
                raw_bytes, ctype = art
                _send_binary(handler, 200, raw_bytes, ctype)
                return True
            if tail == "export.zip":
                zip_bytes = ide_engine.export_workspace_zip(ws_id)
                safe_ws = ide_engine.validate_ws_id(ws_id)
                _send_binary(handler, 200, zip_bytes, "application/zip", {"Content-Disposition": f'attachment; filename="{safe_ws}.zip"'})
                return True
        except ValueError as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
            return True

    if path == "/api/browser/state":
        handler._send_json(200, browser_engine.get_browser().dispatch("get_state"))
        return True

    if path == "/api/memory":
        handler._send_json(200, {"ok": True, "memories": dot_engine.list_memories()})
        return True

    if path == "/api/dot/config":
        handler._send_json(200, {"ok": True, "config": dot_engine.get_config()})
        return True

    if path == "/api/dot/tasks":
        handler._send_json(200, {"ok": True, "tasks": dot_engine.list_tasks()})
        return True

    if path == "/api/skills":
        handler._send_json(
            200,
            {
                "ok": True,
                "skills": skills_engine.list_skills(),
                "slash_commands": skills_engine.SLASH_COMMANDS,
            },
        )
        return True

    if path == "/api/engine/status":
        st = engine_manager.get_engine_status(
            getattr(handler, "ollama_host", "127.0.0.1"),
            int(getattr(handler, "ollama_port", 11434)),
            engine_manager.DEFAULT_QWEN_MODEL,
        )
        handler._send_json(200, {"ok": True, **st})
        return True

    if path == "/api/harness":
        handler._send_json(200, {"ok": True, **harness_engine.get_harness_state()})
        return True

    if path == "/api/keys":
        handler._send_json(200, {"ok": True, **api_keys_engine.list_keys_summary()})
        return True

    if len(parts) == 3 and parts[0] == "api" and parts[1] == "keys":
        res = api_keys_engine.revoke_key(parts[2])
        handler._send_json(200 if res.get("ok") else 404, res)
        return True

    if sp := _session_path(path):
        sid, tail = sp
        if tail == ["context"]:
            try:
                state = context_engine.get_session_state(sid)
                handler._send_json(200, state)
            except ValueError as exc:
                handler._send_json(400, {"ok": False, "error": str(exc)})
            return True

    return False


def handle_studio_post(handler, path: str) -> bool:
    if path == "/api/keys":
        try:
            body = handler._read_json_body()
            res = api_keys_engine.create_key(
                str(body.get("name") or ""),
                rpm_limit=body.get("rpm_limit", 60),
                allow_agentic_tools=bool(body.get("allow_agentic_tools", True)),
            )
            handler._send_json(201 if res.get("ok") else 400, res)
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
        return True

    if path == "/api/workspaces":
        try:
            body = handler._read_json_body()
            res = ide_engine.create_workspace(str(body.get("id") or body.get("name") or ""))
            if res.get("ok") and "dirs" not in res and hasattr(ide_engine, "list_dirs"):
                res["dirs"] = ide_engine.list_dirs(res["id"])
            handler._send_json(200, res)
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
        return True

    if ws := _ws_path(path):
        ws_id, tail = ws
        ws_post_tails = {"file", "edit", "mkdir", "rename", "upload", "archive", "extract", "restore", "convert", "run"}
        if tail not in ws_post_tails:
            return False
        try:
            body = handler._read_json_body(UPLOAD_JSON_MAX_BYTES) if tail == "upload" else handler._read_json_body()
            if tail == "file":
                res = ide_engine.write_file(ws_id, str(body.get("path") or ""), str(body.get("content") or ""))
                if res.get("ok"):
                    res["files"] = ide_engine.list_files(ws_id)
                    if hasattr(ide_engine, "list_dirs"):
                        res["dirs"] = ide_engine.list_dirs(ws_id)
                handler._send_json(200 if res.get("ok") else 400, res)
                return True
            if tail == "edit":
                res = ide_engine.edit_file(ws_id, str(body.get("path") or ""), str(body.get("target") or ""), str(body.get("replacement") or ""))
                if res.get("ok"):
                    res["files"] = ide_engine.list_files(ws_id)
                    if hasattr(ide_engine, "list_dirs"):
                        res["dirs"] = ide_engine.list_dirs(ws_id)
                handler._send_json(200 if res.get("ok") else 400, res)
                return True
            if tail == "mkdir":
                res = ide_engine.mkdir_path(ws_id, str(body.get("path") or ""))
                handler._send_json(200 if res.get("ok") else 400, res)
                return True
            if tail == "rename":
                old_p = str(body.get("old_path") or body.get("from") or "")
                new_p = str(body.get("new_path") or body.get("to") or "")
                res = ide_engine.rename_path(ws_id, old_p, new_p)
                handler._send_json(200 if res.get("ok") else 400, res)
                return True
            if tail == "upload":
                rel_path = str(body.get("path") or "")
                has_b64 = "content_b64" in body or "data_b64" in body
                raw_b64 = body.get("content_b64") if "content_b64" in body else body.get("data_b64")
                if not has_b64 or not isinstance(raw_b64, str):
                    handler._send_json(400, {"ok": False, "error": "Thiếu dữ liệu base64 (content_b64)."})
                    return True
                b64_str = raw_b64.strip()
                if b64_str.startswith("data:") and "," in b64_str:
                    b64_str = b64_str.split(",", 1)[1]
                b64_clean = re.sub(r"\s+", "", b64_str)
                try:
                    raw_bytes = base64.b64decode(b64_clean, validate=True) if b64_clean else b""
                except (binascii.Error, ValueError):
                    handler._send_json(400, {"ok": False, "error": "Chuỗi base64 tải lên không hợp lệ."})
                    return True
                if len(raw_bytes) > UPLOAD_DECODED_MAX_BYTES:
                    handler._send_json(400, {"ok": False, "error": "Tệp tải lên vượt quá giới hạn 15 MB."})
                    return True
                res = ide_engine.upload_bytes(ws_id, rel_path, raw_bytes)
                handler._send_json(200 if res.get("ok") else 400, res)
                return True
            if tail == "archive":
                paths = body.get("paths")
                if not isinstance(paths, list):
                    handler._send_json(400, {"ok": False, "error": "Trường paths phải là danh sách đường dẫn."})
                    return True
                output_path = str(body.get("output_path") or "")
                fmt = str(body.get("format") or body.get("fmt") or "zip")
                res = ide_engine.compress_paths(ws_id, paths, output_path, fmt=fmt)
                handler._send_json(200 if res.get("ok") else 400, res)
                return True
            if tail == "extract":
                archive_path = str(body.get("archive_path") or body.get("path") or "")
                dest_dir = str(body.get("dest_dir") or "")
                res = ide_engine.extract_archive(ws_id, archive_path, dest_dir=dest_dir)
                handler._send_json(200 if res.get("ok") else 400, res)
                return True
            if tail == "restore":
                rel_path = str(body.get("path") or "")
                rev = body.get("rev") if "rev" in body else body.get("rev_index")
                if rev is None or (isinstance(rev, str) and not rev.strip()):
                    handler._send_json(400, {"ok": False, "error": "Thiếu chỉ số phiên bản (rev)."})
                    return True
                res = ide_engine.restore_revision(ws_id, rel_path, rev)
                handler._send_json(200 if res.get("ok") else 400, res)
                return True
            if tail == "convert":
                rel_path = str(body.get("path") or "")
                raw_max = body.get("max_chars", 30_000)
                try:
                    max_chars = int(raw_max)
                except (TypeError, ValueError):
                    max_chars = 30_000
                res = ide_engine.convert_file_to_markdown(ws_id, rel_path, max_chars=max_chars)
                handler._send_json(200 if res.get("ok") else 400, res)
                return True
            if tail == "run":
                res = ide_engine.run_workspace_command(
                    ws_id,
                    command=str(body.get("command") or ""),
                    language=str(body.get("language") or "auto"),
                    entry=str(body.get("entry") or ""),
                )
                handler._send_json(200, res)
                return True
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
            return True

    if path == "/api/browser/action":
        try:
            body = handler._read_json_body()
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
            return True
        action = str(body.get("action") or "").strip().lower()
        if action not in ALLOWED_BROWSER_ACTIONS:
            handler._send_json(400, {"ok": False, "error": f"Thao tác trình duyệt không hợp lệ: {action}"})
            return True
        if body.get("workspace_id") is not None and str(body.get("workspace_id")).strip():
            try:
                body["workspace_id"] = ide_engine.validate_ws_id(str(body.get("workspace_id")))
            except ValueError as exc:
                handler._send_json(400, {"ok": False, "error": str(exc)})
                return True
        fn = "click" if action == "click_xy" else action
        res = browser_engine.get_browser().dispatch(fn, body)
        err_str = str(res.get("error") or "")
        status = 400 if (err_str and ("SSRF" in err_str or "Chỉ cho phép truy cập" in err_str)) else 200
        handler._send_json(status, res)
        return True

    if path == "/api/memory":
        try:
            body = handler._read_json_body()
            res = dot_engine.save_memory(str(body.get("key") or ""), str(body.get("content") or ""), str(body.get("category") or "general"))
            handler._send_json(200 if res.get("ok") else 400, res)
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
        return True

    if path == "/api/dot/tasks":
        try:
            body = handler._read_json_body()
            res = dot_engine.create_task(
                title=str(body.get("title") or ""),
                prompt=str(body.get("prompt") or ""),
                interval_min=body.get("interval_min", 0),
                tools_enabled=body.get("tools_enabled"),
                enabled=body.get("enabled", True),
            )
            if res.get("ok"):
                dot_engine.get_scheduler().wake()
            handler._send_json(200 if res.get("ok") else 400, res)
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
        return True

    if path.startswith("/api/dot/tasks/") and path.endswith("/run"):
        tid = path.split("/")[4] if len(path.split("/")) >= 6 else ""
        res = dot_engine.trigger_task_now(tid)
        if res.get("ok"):
            dot_engine.get_scheduler().wake()
        handler._send_json(200 if res.get("ok") else 404, res)
        return True

    if path.startswith("/api/approvals/"):
        aid = path.split("/")[-1]
        try:
            body = handler._read_json_body()
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
            return True
        ok = dot_engine.get_approvals().resolve(aid, bool(body.get("approved")))
        handler._send_json(200 if ok else 404, {"ok": ok, "approval_id": aid})
        return True

    if path == "/api/skills/toggle":
        try:
            body = handler._read_json_body()
            res = skills_engine.set_skill_mode(str(body.get("slug") or ""), str(body.get("mode") or ""))
            handler._send_json(200 if res.get("ok") else 400, res)
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
        return True

    if path == "/api/skills/import-github":
        try:
            body = handler._read_json_body()
            res = skills_engine.import_github_skill(str(body.get("url") or ""))
            handler._send_json(200 if res.get("ok") else 400, res)
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
        return True

    if path == "/api/engine/switch":
        try:
            body = handler._read_json_body()
            target = str(body.get("engine") or body.get("target") or "").strip()
            res = engine_manager.switch_engine(
                target,
                ollama_host=getattr(handler, "ollama_host", "127.0.0.1"),
                ollama_port=int(getattr(handler, "ollama_port", 11434)),
                qwen_model=engine_manager.DEFAULT_QWEN_MODEL,
            )
            handler._send_json(int(res.get("status") or 200), res)
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
        return True

    if path == "/api/harness/config":
        try:
            body = handler._read_json_body()
            cfg = harness_engine.update_config(body if isinstance(body, dict) else {})
            handler._send_json(200, {"ok": True, "config": cfg, **harness_engine.get_harness_state()})
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
        return True

    if path == "/api/harness/lessons":
        try:
            body = handler._read_json_body()
            res = harness_engine.add_lesson(body if isinstance(body, dict) else {})
            handler._send_json(200 if res.get("ok") else 400, res)
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
        return True

    if path == "/api/harness/reflect":
        try:
            body = handler._read_json_body(2 * 1024 * 1024)
            sid = context_engine.validate_session_id(body.get("session_id") or "default")
            raw_msgs = body.get("messages") if isinstance(body.get("messages"), list) else []
            last_user = next(
                (str(m.get("content") or "") for m in reversed(raw_msgs) if isinstance(m, dict) and m.get("role") == "user"),
                str(body.get("prompt") or ""),
            )
            domain = str(body.get("domain") or harness_engine.infer_domain(last_user)).strip().lower()
            traj_lines: list[str] = []
            for m in raw_msgs[-8:]:
                if isinstance(m, dict):
                    role = str(m.get("role") or "")
                    content = str(m.get("content") or "")[:400]
                    if content:
                        traj_lines.append(f"[{role}] {content}")
            ledger = context_engine.format_ledger_block(sid)
            if ledger:
                traj_lines.append(ledger[:1200])
            trajectory_text = str(body.get("trajectory") or "\n".join(traj_lines) or "(Không có lịch sử)")

            ollama_host = getattr(handler, "ollama_host", "127.0.0.1")
            ollama_port = int(getattr(handler, "ollama_port", 11434))
            req_model = str(body.get("model") or "").strip() or engine_manager.DEFAULT_QWEN_MODEL
            st_eng = engine_manager.get_engine_status(ollama_host, ollama_port, engine_manager.DEFAULT_QWEN_MODEL)
            use_ds = (engine_manager.is_deepseek_model(req_model) or st_eng.get("active_engine") == "deepseek") and st_eng.get("deepseek_healthy")

            def _reflect_llm(msgs: list[dict], max_tokens: int = 500, think: bool = False) -> str:
                if use_ds:
                    return engine_manager.call_deepseek_once(
                        msgs, options={"temperature": 0.3, "num_predict": max_tokens}, think_flag=think, timeout=180.0
                    )
                payload = {
                    "model": engine_manager.DEFAULT_QWEN_MODEL if engine_manager.is_deepseek_model(req_model) else req_model,
                    "messages": msgs,
                    "stream": False,
                    "think": think,
                    "options": {"num_ctx": 65536, "temperature": 0.3, "num_predict": max_tokens},
                }
                conn = http.client.HTTPConnection(ollama_host, ollama_port, timeout=120)
                try:
                    conn.request("POST", "/api/chat", body=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
                    resp = conn.getresponse()
                    raw = resp.read().decode("utf-8", errors="replace")
                    if resp.status >= 400:
                        raise RuntimeError(f"Ollama HTTP {resp.status}: {raw[:200]}")
                    return str((json.loads(raw).get("message") or {}).get("content") or "")
                finally:
                    conn.close()

            res = harness_engine.reflect_on_trajectory(_reflect_llm, domain, last_user, trajectory_text)
            handler._send_json(200, {"ok": True, **res, "state": harness_engine.get_harness_state()})
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
        return True

    if len(parts) == 3 and parts[0] == "api" and parts[1] == "keys":
        res = api_keys_engine.revoke_key(parts[2])
        handler._send_json(200 if res.get("ok") else 404, res)
        return True

    if sp := _session_path(path):
        sid, tail = sp
        if tail == ["pin"]:
            try:
                body = handler._read_json_body()
                raw_fact = body.get("fact") if body.get("fact") is not None else body.get("text")
                res = context_engine.pin_fact(
                    sid,
                    str(raw_fact or ""),
                    category=str(body.get("category") or "constraint"),
                )
                handler._send_json(200 if res.get("ok") else 400, res)
            except (ValueError, json.JSONDecodeError) as exc:
                handler._send_json(400, {"ok": False, "error": str(exc)})
            return True
        if tail == ["compact"]:
            try:
                body = handler._read_json_body(16 * 1024 * 1024)
                raw_msgs = body.get("messages")
                if raw_msgs is not None and not isinstance(raw_msgs, list):
                    handler._send_json(400, {"ok": False, "error": "Trường messages phải là danh sách."})
                    return True
                default_model = getattr(handler, "default_model", "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q8_K_XL")
                model = str(body.get("model") or default_model).strip() or default_model
                compact_model = (
                    ""
                    if (engine_manager.is_deepseek_model(model) or engine_manager.is_deepseek_healthy(timeout=0.4))
                    else model
                )
                raw_keep = body.get("keep_recent", 10)
                try:
                    keep_recent = max(1, min(int(raw_keep if raw_keep is not None else 10), 40))
                except (TypeError, ValueError):
                    keep_recent = 10
                res = context_engine.compact_messages(
                    sid,
                    raw_msgs if isinstance(raw_msgs, list) else [],
                    ollama_host=getattr(handler, "ollama_host", "127.0.0.1"),
                    ollama_port=int(getattr(handler, "ollama_port", 11434)),
                    model=compact_model,
                    keep_recent=keep_recent,
                )
                handler._send_json(200 if res.get("ok") else 400, res)
            except (ValueError, json.JSONDecodeError) as exc:
                handler._send_json(400, {"ok": False, "error": str(exc)})
            return True

    return False


def handle_studio_put(handler, path: str) -> bool:
    if path == "/api/dot/config":
        try:
            body = handler._read_json_body()
            handler._send_json(200, {"ok": True, "config": dot_engine.update_config(body)})
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
        return True

    if path.startswith("/api/dot/tasks/"):
        tid = path.split("/")[-1]
        try:
            body = handler._read_json_body()
            res = dot_engine.update_task(tid, body)
            if res.get("ok"):
                dot_engine.get_scheduler().wake()
            handler._send_json(200 if res.get("ok") else 404, res)
        except (ValueError, json.JSONDecodeError) as exc:
            handler._send_json(400, {"ok": False, "error": str(exc)})
        return True

    return False


def handle_studio_delete(handler, path: str, raw_query: str) -> bool:
    if ws := _ws_path(path):
        ws_id, tail = ws
        if tail == "file":
            try:
                res = ide_engine.delete_file(ws_id, _qs(raw_query, "path"))
                if res.get("ok"):
                    res["files"] = ide_engine.list_files(ws_id)
                    if hasattr(ide_engine, "list_dirs"):
                        res["dirs"] = ide_engine.list_dirs(ws_id)
                handler._send_json(200 if res.get("ok") else 404, res)
            except ValueError as exc:
                handler._send_json(400, {"ok": False, "error": str(exc)})
            return True

    if path.startswith("/api/memory/"):
        mid = path.split("/")[-1]
        res = dot_engine.delete_memory(mid)
        handler._send_json(200 if res.get("ok") else 404, res)
        return True

    if path.startswith("/api/dot/tasks/"):
        tid = path.split("/")[-1]
        res = dot_engine.delete_task(tid)
        handler._send_json(200 if res.get("ok") else 404, res)
        return True

    parts = [urllib.parse.unquote(p) for p in path.split("/") if p]
    if len(parts) == 3 and parts[0] == "api" and parts[1] == "skills":
        res = skills_engine.delete_custom_skill(parts[2])
        status = 200 if res.get("ok") else (404 if "Không tìm thấy" in str(res.get("error") or "") else 400)
        handler._send_json(status, res)
        return True

    if len(parts) == 4 and parts[0] == "api" and parts[1] == "harness" and parts[2] == "lessons":
        res = harness_engine.delete_lesson(parts[3])
        status = 200 if res.get("ok") else 404
        handler._send_json(status, res)
        return True

    if len(parts) == 3 and parts[0] == "api" and parts[1] == "keys":
        res = api_keys_engine.revoke_key(parts[2])
        handler._send_json(200 if res.get("ok") else 404, res)
        return True

    if sp := _session_path(path):
        sid, tail = sp
        if len(tail) == 2 and tail[0] == "pin":
            try:
                res = context_engine.unpin_fact(sid, tail[1])
                status = 200 if res.get("ok") else (404 if "Không tìm thấy" in str(res.get("error") or "") else 400)
                handler._send_json(status, res)
            except ValueError as exc:
                handler._send_json(400, {"ok": False, "error": str(exc)})
            return True

    return False
