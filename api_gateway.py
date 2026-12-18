# -*- coding: utf-8 -*-
"""Multi-Protocol Pro API Gateway (OpenAI Chat/Responses, Anthropic Messages, Gemini v1beta & Agentic 47 Tools)."""

from __future__ import annotations

import http.client
import json
import time
import urllib.parse
import urllib.request
import uuid

import api_keys_engine
import context_engine
import engine_manager
import harness_engine
import ide_engine
import multi_agent_engine
import shield_bridge
import skills_engine
import tools_engine

_EXTERNAL_ALIAS_PREFIXES = (
    "claude-",
    "gpt-",
    "o1",
    "o3",
    "o4",
    "codex",
    "gemini-",
    "deepseek",
    "auto",
    "default",
    "luuvan",
    "roloc",
)


class UpstreamApiError(Exception):
    """Normalized upstream error preserving HTTP status and detail."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


def _err_payload(protocol: str, status: int, message: str, err_type: str = "invalid_request_error") -> dict:
    if protocol == "anthropic":
        return {"type": "error", "error": {"type": err_type, "message": message}}
    if protocol == "gemini":
        g_status = {
            400: "INVALID_ARGUMENT",
            401: "UNAUTHENTICATED",
            403: "PERMISSION_DENIED",
            404: "NOT_FOUND",
            409: "FAILED_PRECONDITION",
            429: "RESOURCE_EXHAUSTED",
            502: "UNAVAILABLE",
            503: "UNAVAILABLE",
        }.get(status, "INTERNAL")
        return {"error": {"code": status, "message": message, "status": g_status}}
    return {"error": {"message": message, "type": err_type, "code": err_type}}


def send_protocol_error(
    handler,
    protocol: str,
    status: int,
    message: str,
    err_type: str = "invalid_request_error",
    req_id: str = "",
    extra_headers: dict | None = None,
) -> None:
    hdrs = dict(extra_headers or {})
    if req_id:
        hdrs["X-Request-Id"] = req_id
    handler._send_json(status, _err_payload(protocol, status, message, err_type), is_v1=True, extra_headers=hdrs)


def _classify_upstream_error_type(status: int, message: str) -> str:
    low = str(message or "").lower()
    if status == 400 and any(
        tok in low
        for tok in (
            "exceed_context_size",
            "exceeds the available context size",
            "context_length_exceeded",
            "maximum context length",
        )
    ):
        return "context_length_exceeded"
    if status == 400:
        return "invalid_request_error"
    if status == 429:
        return "rate_limit_error"
    return "api_error"


def _detect_protocol_from_path(path: str) -> str:
    if path.startswith("/v1beta/"):
        return "gemini"
    if path.startswith("/v1/messages"):
        return "anthropic"
    return "openai"


def resolve_api_model(
    requested: str,
    ollama_host: str,
    ollama_port: int,
    default_qwen: str,
    gpu_label: str,
) -> tuple[str, bool, tuple[int, str] | None]:
    """Resolve requested or external-client model alias to the live GPU engine without VRAM collision."""
    eng_st = engine_manager.get_engine_status(ollama_host, ollama_port, default_qwen)
    if eng_st.get("state") == "switching":
        return "", False, (409, f"Engine is currently switching ({eng_st.get('phase')}). Please retry shortly.")

    ds_ok = bool(eng_st.get("deepseek_healthy"))
    if eng_st.get("deepseek_locked"):
        if not ds_ok:
            return "", False, (503, f"DeepSeek-V4.1 is warming up on {gpu_label}. Please retry shortly.")
        return engine_manager.DEEPSEEK_MODEL_ID, True, None

    active_id = engine_manager.DEEPSEEK_MODEL_ID if ds_ok else default_qwen
    req = str(requested or "").strip()
    if req.startswith("models/"):
        req = req[len("models/"):]
    low = req.lower()

    is_alias = (
        not req
        or low in ("auto", "default", "luuvan", "luuvan-ai", "roloc", "roloc-ai")
        or (low.startswith(_EXTERNAL_ALIAS_PREFIXES) and not engine_manager.is_deepseek_model(req))
    )
    if is_alias:
        return active_id, ds_ok, None

    if engine_manager.is_deepseek_model(req):
        if not ds_ok:
            return (
                "",
                False,
                (409, f"DeepSeek-V4.1 is not loaded on {gpu_label}. Switch engine via POST /api/engine/switch first."),
            )
        return engine_manager.DEEPSEEK_MODEL_ID, True, None

    if ds_ok:
        return (
            "",
            False,
            (
                409,
                f"{gpu_label} is currently serving DeepSeek-V4.1. Use '{engine_manager.DEEPSEEK_MODEL_ID}' "
                "or switch engine to 'ollama' first.",
            ),
        )
    return req, False, None


def resolve_api_effort(body: dict, protocol: str) -> dict:
    """Resolve effort_mode, reasoning_effort, Anthropic thinking, or Gemini thinkingConfig cleanly."""
    raw_effort = body.get("effort_mode")
    if raw_effort is not None and str(raw_effort).strip():
        prof = multi_agent_engine.get_effort_profile(raw_effort)
        think = bool(prof["think"])
        effort_id = str(prof["id"])
    else:
        think = None
        effort_id = "balanced"
        re_val = body.get("reasoning_effort")
        if re_val is None and isinstance(body.get("reasoning"), dict):
            re_val = body["reasoning"].get("effort")
        if re_val is not None:
            low_re = str(re_val).strip().lower()
            if low_re in ("none", "minimal", "low"):
                effort_id = "fast"
                think = False
            elif low_re == "medium":
                effort_id = "balanced"
                think = False
            elif low_re in ("high", "xhigh", "max"):
                effort_id = "deep"
                think = True
        elif protocol == "anthropic" and isinstance(body.get("thinking"), dict):
            ttype = str(body["thinking"].get("type") or "").strip().lower()
            if ttype == "enabled":
                effort_id = "deep"
                think = True
            elif ttype == "disabled":
                effort_id = "fast"
                think = False
        elif protocol == "gemini":
            gc = body.get("generationConfig") if isinstance(body.get("generationConfig"), dict) else {}
            tc = gc.get("thinkingConfig") if isinstance(gc.get("thinkingConfig"), dict) else {}
            if "thinkingBudget" in tc:
                try:
                    budget = int(tc.get("thinkingBudget") or 0)
                    think = budget > 0
                    effort_id = "deep" if budget > 0 else "fast"
                except (TypeError, ValueError):
                    pass
            elif isinstance(tc.get("includeThoughts"), bool):
                think = tc["includeThoughts"]
                effort_id = "deep" if think else "balanced"

    prof = multi_agent_engine.get_effort_profile(effort_id)
    agent_mode = str(prof["agent_mode"])
    if body.get("agent_mode") is not None and str(body.get("agent_mode") or "").strip():
        agent_mode = multi_agent_engine.normalize_agent_mode(body.get("agent_mode"))

    return {
        "effort_id": effort_id,
        "effort_label": str(prof["label"]),
        "think": think,
        "agent_mode": agent_mode,
        "profile": prof,
    }


def _should_use_server_agent(body: dict, key_info: dict, effort_info: dict) -> tuple[bool, object, tuple[int, str] | None]:
    raw_lt = body.get("roloc_tools") if body.get("roloc_tools") is not None else body.get("luuvan_tools")
    agent_flag = bool(body.get("roloc_agent") or body.get("luuvan_agent"))
    multi_req = effort_info.get("agent_mode") in ("multi_2", "multi_3")
    explicit_tools = (isinstance(raw_lt, str) and bool(raw_lt.strip())) or (isinstance(raw_lt, list) and len(raw_lt) > 0)
    use_agent = bool(explicit_tools or agent_flag or multi_req)
    if not use_agent:
        return False, None, None
    if not key_info.get("allow_agentic_tools", True):
        return False, None, (403, "This API key does not allow server-side agentic tools.")
    return True, raw_lt if explicit_tools else "auto", None


def _normalize_schema_tools(raw_tools: object, style: str = "openai") -> list[dict]:
    if not isinstance(raw_tools, list):
        return []
    out: list[dict] = []
    if style == "gemini":
        for item in raw_tools:
            if not isinstance(item, dict):
                continue
            decls = item.get("functionDeclarations") or item.get("function_declarations") or []
            if not isinstance(decls, list):
                continue
            for fn in decls:
                if not isinstance(fn, dict):
                    continue
                name = str(fn.get("name") or "").strip()
                if not name:
                    continue
                params = fn.get("parameters") if isinstance(fn.get("parameters"), dict) else {"type": "object", "properties": {}}
                out.append({
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": str(fn.get("description") or ""),
                        "parameters": params,
                    },
                })
        return out

    for t in raw_tools:
        if not isinstance(t, dict):
            continue
        if isinstance(t.get("function"), dict):
            fn = dict(t["function"])
            name = str(fn.get("name") or "").strip()
            if name:
                out.append({
                    "type": "function",
                    "function": {
                        "name": name,
                        "description": str(fn.get("description") or ""),
                        "parameters": fn.get("parameters") if isinstance(fn.get("parameters"), dict) else {"type": "object", "properties": {}},
                    },
                })
        elif t.get("name"):
            # Flat OpenAI Responses or Anthropic tool schema
            params = t.get("parameters") or t.get("input_schema")
            out.append({
                "type": "function",
                "function": {
                    "name": str(t["name"]).strip(),
                    "description": str(t.get("description") or ""),
                    "parameters": params if isinstance(params, dict) else {"type": "object", "properties": {}},
                },
            })
    return out


def _openai_messages_to_internal(raw_msgs: object) -> list[dict]:
    if not isinstance(raw_msgs, list):
        return []
    out: list[dict] = []
    for m in raw_msgs:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "user").strip().lower()
        if role == "developer":
            role = "system"
        if role not in ("system", "user", "assistant", "tool"):
            continue
        content = m.get("content")
        text_parts: list[str] = []
        imgs: list[str] = []
        if isinstance(content, str):
            text_parts.append(content)
        elif isinstance(content, list):
            for part in content:
                if isinstance(part, dict):
                    ptype = str(part.get("type") or "")
                    if ptype in ("text", "input_text", "output_text") and part.get("text"):
                        text_parts.append(str(part["text"]))
                    elif ptype in ("image_url", "input_image"):
                        iu = part.get("image_url")
                        url = str(iu.get("url") if isinstance(iu, dict) else (iu or "")).strip()
                        if url:
                            b64 = url.split(",", 1)[1] if url.startswith("data:") and "," in url else url
                            imgs.append(b64)
        entry: dict = {"role": role, "content": "\n".join(text_parts)}
        if imgs:
            entry["images"] = imgs[:4]
        if role == "assistant" and isinstance(m.get("tool_calls"), list):
            entry["tool_calls"] = m["tool_calls"]
        if role == "tool":
            if m.get("tool_call_id"):
                entry["tool_call_id"] = str(m["tool_call_id"])
            if m.get("name"):
                entry["tool_name"] = str(m["name"])
        out.append(entry)
    return out


def _responses_input_to_internal(body: dict) -> list[dict]:
    msgs: list[dict] = []
    instr = str(body.get("instructions") or "").strip()
    if instr:
        msgs.append({"role": "system", "content": instr})
    raw_in = body.get("input")
    if isinstance(raw_in, str):
        msgs.append({"role": "user", "content": raw_in})
        return msgs
    if not isinstance(raw_in, list):
        return msgs

    pending_tcs: list[dict] = []

    def _flush_pending() -> None:
        nonlocal pending_tcs
        if pending_tcs:
            msgs.append({"role": "assistant", "content": "", "tool_calls": list(pending_tcs)})
            pending_tcs = []

    for item in raw_in:
        if isinstance(item, str):
            _flush_pending()
            msgs.append({"role": "user", "content": item})
            continue
        if not isinstance(item, dict):
            continue
        itype = str(item.get("type") or "")
        if itype == "function_call":
            cid = str(item.get("call_id") or item.get("id") or _new_id("call"))
            pending_tcs.append({
                "id": cid,
                "type": "function",
                "function": {
                    "name": str(item.get("name") or ""),
                    "arguments": str(item.get("arguments") or "{}"),
                },
            })
            continue
        if itype == "function_call_output":
            _flush_pending()
            out_val = item.get("output")
            out_str = out_val if isinstance(out_val, str) else json.dumps(out_val, ensure_ascii=False)
            msgs.append({
                "role": "tool",
                "tool_call_id": str(item.get("call_id") or ""),
                "content": out_str,
            })
            continue
        _flush_pending()
        msgs.extend(_openai_messages_to_internal([{
            "role": item.get("role") or "user",
            "content": item.get("content") or "",
        }]))

    _flush_pending()
    return msgs


def _anthropic_to_internal(body: dict) -> list[dict]:
    out: list[dict] = []
    sys_val = body.get("system")
    if isinstance(sys_val, str) and sys_val.strip():
        out.append({"role": "system", "content": sys_val.strip()})
    elif isinstance(sys_val, list):
        sys_txt = "\n".join(str(b.get("text") or "") for b in sys_val if isinstance(b, dict) and b.get("text"))
        if sys_txt.strip():
            out.append({"role": "system", "content": sys_txt.strip()})

    raw_msgs = body.get("messages") if isinstance(body.get("messages"), list) else []
    for m in raw_msgs:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "user").strip().lower()
        content = m.get("content")
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        if not isinstance(content, list):
            continue

        txt_parts: list[str] = []
        imgs: list[str] = []
        tool_calls: list[dict] = []
        tool_results: list[dict] = []

        for blk in content:
            if not isinstance(blk, dict):
                continue
            btype = str(blk.get("type") or "")
            if btype == "text" and blk.get("text") is not None:
                txt_parts.append(str(blk["text"]))
            elif btype == "image" and isinstance(blk.get("source"), dict):
                src = blk["source"]
                if src.get("data"):
                    imgs.append(str(src["data"]))
            elif btype == "tool_use":
                tool_calls.append({
                    "id": str(blk.get("id") or _new_id("toolu")),
                    "type": "function",
                    "function": {
                        "name": str(blk.get("name") or ""),
                        "arguments": blk.get("input") if isinstance(blk.get("input"), dict) else {},
                    },
                })
            elif btype == "tool_result":
                rc = blk.get("content")
                if isinstance(rc, list):
                    rc_str = "\n".join(str(x.get("text") or "") for x in rc if isinstance(x, dict) and x.get("text"))
                elif isinstance(rc, str):
                    rc_str = rc
                else:
                    rc_str = json.dumps(rc, ensure_ascii=False) if rc is not None else ""
                tool_results.append({
                    "role": "tool",
                    "tool_call_id": str(blk.get("tool_use_id") or ""),
                    "content": rc_str,
                })

        if tool_results:
            out.extend(tool_results)
        if txt_parts or imgs or tool_calls or not tool_results:
            entry: dict = {"role": role, "content": "\n".join(txt_parts)}
            if imgs:
                entry["images"] = imgs[:4]
            if tool_calls and role == "assistant":
                entry["tool_calls"] = tool_calls
            out.append(entry)
    return out


def _gemini_to_internal(body: dict) -> list[dict]:
    out: list[dict] = []
    si = body.get("systemInstruction") or body.get("system_instruction")
    if isinstance(si, dict) and isinstance(si.get("parts"), list):
        sys_txt = "\n".join(str(p.get("text") or "") for p in si["parts"] if isinstance(p, dict) and p.get("text"))
        if sys_txt.strip():
            out.append({"role": "system", "content": sys_txt.strip()})

    contents = body.get("contents") if isinstance(body.get("contents"), list) else []
    for item in contents:
        if not isinstance(item, dict):
            continue
        raw_role = str(item.get("role") or "user").strip().lower()
        role = "assistant" if raw_role == "model" else "user"
        parts = item.get("parts") if isinstance(item.get("parts"), list) else []
        txt_parts: list[str] = []
        imgs: list[str] = []
        tcs: list[dict] = []
        tresps: list[dict] = []
        for p in parts:
            if not isinstance(p, dict):
                continue
            if "text" in p and p["text"] is not None:
                txt_parts.append(str(p["text"]))
            elif isinstance(p.get("inlineData"), dict) and p["inlineData"].get("data"):
                imgs.append(str(p["inlineData"]["data"]))
            elif isinstance(p.get("functionCall"), dict):
                fc = p["functionCall"]
                tcs.append({
                    "id": _new_id("call"),
                    "type": "function",
                    "function": {
                        "name": str(fc.get("name") or ""),
                        "arguments": fc.get("args") if isinstance(fc.get("args"), dict) else {},
                    },
                })
            elif isinstance(p.get("functionResponse"), dict):
                fr = p["functionResponse"]
                tresps.append({
                    "role": "tool",
                    "tool_name": str(fr.get("name") or ""),
                    "content": json.dumps(fr.get("response") or {}, ensure_ascii=False),
                })
        if tresps:
            out.extend(tresps)
        if txt_parts or imgs or tcs or not tresps:
            entry: dict = {"role": role, "content": "\n".join(txt_parts)}
            if imgs:
                entry["images"] = imgs[:4]
            if tcs:
                entry["tool_calls"] = tcs
                entry["role"] = "assistant"
            out.append(entry)
    return out


def _messages_for_ollama_chat(messages: list[dict]) -> list[dict]:
    """Convert OpenAI string tool_calls.function.arguments into dicts expected by Ollama /api/chat."""
    out: list[dict] = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        tcs = m.get("tool_calls")
        if not isinstance(tcs, list) or not tcs:
            out.append(m)
            continue
        norm_tcs: list[dict] = []
        for tc in tcs:
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function")
            if isinstance(fn, dict):
                raw_args = fn.get("arguments")
                if isinstance(raw_args, dict):
                    parsed_args = raw_args
                elif isinstance(raw_args, str) and raw_args.strip():
                    try:
                        loaded = json.loads(raw_args)
                        parsed_args = loaded if isinstance(loaded, dict) else {}
                    except Exception:
                        parsed_args = {}
                else:
                    parsed_args = {}
                norm_tcs.append({**tc, "function": {**fn, "arguments": parsed_args}})
            else:
                norm_tcs.append(dict(tc))
        out.append({**m, "tool_calls": norm_tcs})
    return out


def _shield_bypass_requested(handler) -> bool:
    hdrs = getattr(handler, "headers", None)
    val = hdrs.get("X-Shield-Bypass") if hdrs is not None else ""
    return str(val or "").strip().lower() in ("1", "true", "yes")


def _handler_headers_dict(handler) -> dict[str, str]:
    hdrs = getattr(handler, "headers", None)
    return {str(k): str(v) for k, v in hdrs.items()} if hdrs is not None else {}


def _run_direct_completion(
    handler,
    model: str,
    use_ds: bool,
    messages: list[dict],
    tools: list[dict],
    options: dict,
    think_flag: bool | None,
    response_format: dict | None = None,
    stop: object = None,
    tool_choice: object = None,
    on_delta=None,
) -> dict:
    if use_ds:
        try:
            ds_res = engine_manager.stream_deepseek_chat(
                messages,
                tools=(tools if tools else None),
                options=options,
                think_flag=think_flag,
                on_delta=on_delta,
                timeout=300.0,
                response_format=response_format,
                stop=stop,
                tool_choice=tool_choice,
            )
            return {
                "content": str(ds_res.get("content") or ""),
                "thinking": str(ds_res.get("thinking") or ""),
                "tool_calls": ds_res.get("tool_calls") or [],
                "prompt_tokens": int(ds_res.get("prompt_tokens") or 0),
                "cached_tokens": int(ds_res.get("cached_tokens") or 0),
                "completion_tokens": int(ds_res.get("eval_count") or 0),
                "finish_reason": str(ds_res.get("finish_reason") or ("tool_calls" if ds_res.get("tool_calls") else "stop")),
            }
        except engine_manager.DeepSeekUpstreamError as exc:
            raise UpstreamApiError(exc.status, exc.message) from exc

    payload: dict = {
        "model": model,
        "messages": _messages_for_ollama_chat(messages),
        "stream": True,
        "options": options,
    }
    if think_flag is not None:
        payload["think"] = think_flag
    if tools:
        payload["tools"] = tools
    if isinstance(response_format, dict) and response_format.get("type") == "json_object":
        payload["format"] = "json"
    if stop:
        payload["options"] = {**options, "stop": stop if isinstance(stop, list) else [str(stop)]}

    conn, resp, _tools_unsup = handler._open_ollama_chat_stream(payload)
    c_parts: list[str] = []
    t_parts: list[str] = []
    tcs: list[dict] = []
    pt, ct = 0, 0
    done_reason = "stop"
    try:
        while True:
            raw_line = resp.readline()
            if not raw_line:
                break
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                chunk = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(chunk, dict):
                continue
            msg = chunk.get("message") if isinstance(chunk.get("message"), dict) else {}
            cd = str(msg.get("content") or "")
            td = str(msg.get("thinking") or "")
            if cd:
                c_parts.append(cd)
            if td:
                t_parts.append(td)
            if (cd or td) and callable(on_delta):
                on_delta(cd, td)
            if isinstance(msg.get("tool_calls"), list):
                for tc in msg["tool_calls"]:
                    if not isinstance(tc, dict):
                        continue
                    fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                    fname = str(fn.get("name") or "").strip()
                    if not fname:
                        continue
                    raw_a = fn.get("arguments")
                    fargs = raw_a if isinstance(raw_a, dict) else {}
                    if isinstance(raw_a, str) and raw_a.strip():
                        try:
                            p = json.loads(raw_a)
                            if isinstance(p, dict):
                                fargs = p
                        except json.JSONDecodeError:
                            fargs = {}
                    tcs.append({"call_id": str(tc.get("id") or _new_id("call")), "name": fname, "args": fargs})
            if chunk.get("done"):
                pt = int(chunk.get("prompt_eval_count") or 0)
                ct = int(chunk.get("eval_count") or 0)
                if chunk.get("done_reason") == "length":
                    done_reason = "length"
                break
    finally:
        try:
            conn.close()
        except Exception:
            pass

    if tcs:
        done_reason = "tool_calls"
    return {
        "content": "".join(c_parts),
        "thinking": "".join(t_parts),
        "tool_calls": tcs,
        "prompt_tokens": pt,
        "cached_tokens": 0,
        "completion_tokens": ct,
        "finish_reason": done_reason,
    }


def _run_server_agentic_completion(
    handler,
    model: str,
    use_ds: bool,
    messages: list[dict],
    body: dict,
    options: dict,
    effort_info: dict,
    tools_spec: object,
    on_delta=None,
) -> dict:
    """Execute Roloc AI's full 47-tool / Skill / Harness² / Multi-Agent loop headlessly for /v1 APIs."""
    prof = effort_info["profile"]
    effort_id = effort_info["effort_id"]
    agent_mode = effort_info["agent_mode"]
    think_flag = effort_info["think"] if effort_info["think"] is not None else bool(prof["think"])

    try:
        ws_id = ide_engine.validate_ws_id(body.get("workspace_id") or "default")
    except ValueError:
        ws_id = "default"
    try:
        sess_id = context_engine.validate_session_id(body.get("session_id") or "api_default")
    except ValueError:
        sess_id = "api_default"

    if isinstance(tools_spec, list):
        raw_tools_in = [str(x) for x in tools_spec if x]
    elif str(tools_spec or "").lower() in ("all", "browser"):
        raw_tools_in = ["web_search", "run_python", "ide_workspace", "office_suite", "browser_auto", "cowork_dot"]
    else:
        raw_tools_in = ["web_search", "run_python", "ide_workspace", "office_suite", "cowork_dot"]

    last_user_text = next((str(m.get("content") or "") for m in reversed(messages) if m.get("role") == "user"), "")
    parsed_slash = skills_engine.parse_slash_command(last_user_text)
    slash_cmd = parsed_slash.get("command")
    slash_meta = parsed_slash.get("meta")
    clean_text = str(parsed_slash.get("clean_text") or "") or last_user_text
    if isinstance(slash_meta, dict) and slash_meta.get("agent_mode_override"):
        agent_mode = multi_agent_engine.normalize_agent_mode(slash_meta["agent_mode_override"])

    slash_auto_tools = (slash_meta.get("auto_tools") or []) if isinstance(slash_meta, dict) else []
    tools_enabled = tools_engine.expand_tools_enabled(raw_tools_in + list(slash_auto_tools))
    enabled_set = set(tools_enabled)

    skill_routing = skills_engine.route_skills(
        clean_text,
        slash_meta=slash_meta,
        max_auto=int(prof["max_auto_skills"]),
        include_pinned=(effort_id != "fast" or bool(slash_meta)),
    )
    active_skills = skill_routing.get("active_skills") or []
    req_tools = tools_engine.get_tools_for_request(
        tools_enabled,
        user_text=clean_text,
        is_deepseek=use_ds,
        slash_cmd=slash_cmd,
        effort_mode=effort_id,
    )
    lessons = (
        harness_engine.retrieve_lessons(clean_text, active_skills=active_skills)
        if prof["use_harness_lessons"]
        else []
    )
    working_messages = tools_engine.inject_tool_system_prompt(
        messages,
        enabled_tools=tools_enabled,
        gpu_label=handler.gpu_label,
        workspace_id=ws_id,
        active_skills=skill_routing,
        slash_meta=slash_meta,
        session_ledger_text=context_engine.format_ledger_block(sess_id),
        harness_lessons_text=harness_engine.format_lessons_block(lessons),
        effort_hint=str(prof["system_hint"] or ""),
        include_skill_index=bool(prof["include_skill_index"]),
    )

    if agent_mode in ("multi_2", "multi_3"):
        task_domain = harness_engine.infer_domain(clean_text, active_skills=active_skills)

        def _spec_runner(
            extra_patch: str,
            max_rounds: int = 6,
            stream_to_client: bool = False,
            allow_tools: bool = True,
        ) -> dict:
            return handler._run_agent_rollout(
                model=model,
                base_messages=working_messages,
                options=options,
                think_flag=think_flag,
                max_rounds=max_rounds,
                ollama_tools=(req_tools if allow_tools else []),
                enabled_tool_set=(enabled_set if allow_tools else set()),
                autonomy_mode="auto",
                workspace_id=ws_id,
                session_id=sess_id,
                stream_to_client=False,
                extra_system_patch=extra_patch,
                preamble_fn=None,
                emit_sse_events=False,
                on_text_delta=(on_delta if stream_to_client else None),
            )

        res = multi_agent_engine.run_multi_agent_workflow(
            mode=agent_mode,
            user_prompt=clean_text,
            domain=task_domain,
            run_specialist_fn=_spec_runner,
            emit_sse=lambda _ev: None,
            can_parallel=(not use_ds),
            specialist_max_rounds=int(prof["specialist_max_rounds"]),
        )
    else:
        res = handler._run_agent_rollout(
            model=model,
            base_messages=working_messages,
            options=options,
            think_flag=think_flag,
            max_rounds=int(prof["max_rounds"]),
            ollama_tools=req_tools,
            enabled_tool_set=enabled_set,
            autonomy_mode="auto",
            workspace_id=ws_id,
            session_id=sess_id,
            stream_to_client=False,
            preamble_fn=None,
            emit_sse_events=False,
            on_text_delta=on_delta,
        )

    pt = int(res.get("prompt_tokens") or 0) or max(16, len(json.dumps(working_messages, ensure_ascii=False)) // 4)
    ct = int(res.get("eval_count") or 0) or max(1, len(str(res.get("content") or "")) // 4)
    return {
        "content": str(res.get("content") or ""),
        "thinking": str(res.get("thinking") or ""),
        "tool_calls": [],
        "prompt_tokens": pt,
        "cached_tokens": 0,
        "completion_tokens": ct,
        "finish_reason": "stop",
        "tool_rounds": int(res.get("tool_rounds") or 0),
    }


def _extract_options(body: dict, protocol: str, use_ds: bool = True) -> dict:
    ctx_default = int(engine_manager.detect_hardware_profile()["deepseek_tuning"]["ctx"]) if use_ds else 65536
    if protocol == "gemini":
        gc = body.get("generationConfig") if isinstance(body.get("generationConfig"), dict) else {}
        max_tok = gc.get("maxOutputTokens") or 4096
        temp = gc.get("temperature")
        top_p = gc.get("topP")
    else:
        max_tok = body.get("max_output_tokens") or body.get("max_completion_tokens") or body.get("max_tokens") or 4096
        temp = body.get("temperature")
        top_p = body.get("top_p")
    try:
        np_val = max(1, min(int(max_tok), ctx_default))
    except (TypeError, ValueError):
        np_val = 4096
    return {
        "temperature": float(temp if temp is not None else 0.6),
        "top_p": float(top_p if top_p is not None else 0.9),
        "num_ctx": ctx_default,
        "num_predict": np_val,
    }


def _begin_sse(handler, headers_map: dict) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
    handler.send_header("Cache-Control", "no-cache")
    handler.send_header("X-Accel-Buffering", "no")
    handler._send_security_headers(is_v1=True)
    for k, v in headers_map.items():
        handler.send_header(k, str(v))
    handler.end_headers()


def _write_sse_frame(handler, payload: dict, event_name: str = "") -> None:
    buf = ""
    if event_name:
        buf += f"event: {event_name}\n"
    buf += f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
    handler.wfile.write(buf.encode("utf-8"))
    handler.wfile.flush()


def _handle_models_get(handler, path: str, protocol: str, req_id: str) -> None:
    ds_avail = engine_manager.is_deepseek_available()
    ds_ok = engine_manager.is_deepseek_healthy(timeout=1.5) if ds_avail else False
    ds_locked = bool(engine_manager.is_deepseek_locked() and (ds_avail or ds_ok))
    ctx_ds = int(engine_manager.detect_hardware_profile()["deepseek_tuning"]["ctx"])
    items: list[dict] = []
    if ds_ok or ds_avail or ds_locked:
        items.append({
            "id": engine_manager.DEEPSEEK_MODEL_ID,
            "object": "model",
            "created": 1735689600,
            "owned_by": "luuvan-ai-llama-cpp",
            "context_window": ctx_ds,
            "capabilities": ["chat", "tools", "thinking", "responses", "anthropic_messages", "gemini"],
        })
    if not ds_locked:
        try:
            conn = http.client.HTTPConnection(handler.ollama_host, handler.ollama_port, timeout=3.0)
            conn.request("GET", "/v1/models")
            r = conn.getresponse()
            if r.status == 200:
                raw = json.loads(r.read().decode("utf-8", "replace"))
                for m in raw.get("data") or []:
                    if isinstance(m, dict) and m.get("id") and not engine_manager.is_deepseek_model(m["id"]):
                        items.append({
                            **m,
                            "context_window": 65536,
                            "capabilities": ["chat", "tools", "thinking", "vision", "responses", "anthropic_messages", "gemini"],
                        })
            conn.close()
        except Exception:
            pass

    if protocol == "gemini":
        if path in ("/v1beta/models", "/v1beta/models/"):
            g_models = [
                {
                    "name": f"models/{m['id']}",
                    "baseModelId": m["id"],
                    "displayName": m["id"],
                    "inputTokenLimit": m.get("context_window", 24576),
                    "outputTokenLimit": 16384,
                    "supportedGenerationMethods": ["generateContent", "streamGenerateContent"],
                }
                for m in items
            ]
            handler._send_json(200, {"models": g_models}, is_v1=True, extra_headers={"X-Request-Id": req_id})
            return
        target = path[len("/v1beta/models/"):].strip("/")
        found = next((m for m in items if m["id"] == target), None)
        if not found:
            send_protocol_error(handler, "gemini", 404, f"Model '{target}' not found", "not_found", req_id)
            return
        handler._send_json(
            200,
            {
                "name": f"models/{found['id']}",
                "baseModelId": found["id"],
                "displayName": found["id"],
                "inputTokenLimit": found.get("context_window", 24576),
                "outputTokenLimit": 16384,
                "supportedGenerationMethods": ["generateContent", "streamGenerateContent"],
            },
            is_v1=True,
            extra_headers={"X-Request-Id": req_id},
        )
        return

    if path in ("/v1/models", "/v1/models/"):
        handler._send_json(200, {"object": "list", "data": items}, is_v1=True, extra_headers={"X-Request-Id": req_id})
        return
    target = urllib.parse.unquote(path[len("/v1/models/"):].strip("/"))
    found = next((m for m in items if m["id"] == target), None)
    if not found:
        send_protocol_error(handler, "openai", 404, f"The model '{target}' does not exist", "invalid_request_error", req_id)
        return
    handler._send_json(200, found, is_v1=True, extra_headers={"X-Request-Id": req_id})


def _handle_embeddings(handler, body: dict, key_info: dict, req_id: str) -> None:
    ds_ok = engine_manager.is_deepseek_healthy(timeout=1.2)
    if ds_ok:
        send_protocol_error(
            handler,
            "openai",
            400,
            f"DeepSeek-V4.1 currently occupies {handler.gpu_label} VRAM; switch engine to Ollama with an embedding model first.",
            "invalid_request_error",
            req_id,
        )
        return
    try:
        http_conn, resp = handler._open_ollama_post("/v1/embeddings", body, allow_think_fallback=False)
        raw = resp.read()
        http_conn.close()
        handler.send_response(resp.status)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(raw)))
        handler.send_header("X-Request-Id", req_id)
        handler._send_security_headers(is_v1=True)
        handler.end_headers()
        handler.wfile.write(raw)
        api_keys_engine.record_usage(key_info["id"], 0, 0, str(body.get("model") or ""), "embeddings")
    except Exception as exc:
        send_protocol_error(handler, "openai", 502, str(exc), "api_error", req_id)


def _handle_openai_chat(handler, path: str, body: dict, key_info: dict, req_id: str) -> None:
    is_legacy = path == "/v1/completions"
    requested = str(body.get("model") or "")
    model, use_ds, err = resolve_api_model(
        requested, handler.ollama_host, handler.ollama_port, engine_manager.DEFAULT_QWEN_MODEL, handler.gpu_label
    )
    if err:
        send_protocol_error(handler, "openai", err[0], err[1], "conflict_error" if err[0] == 409 else "invalid_request_error", req_id)
        return

    effort_info = resolve_api_effort(body, "openai")
    use_agent, tools_spec, agent_err = _should_use_server_agent(body, key_info, effort_info)
    if agent_err:
        send_protocol_error(handler, "openai", agent_err[0], agent_err[1], "permission_error", req_id)
        return

    if is_legacy:
        messages = [{"role": "user", "content": str(body.get("prompt") or "")}]
        client_tools = []
    else:
        messages = _openai_messages_to_internal(body.get("messages"))
        client_tools = _normalize_schema_tools(body.get("tools"), style="openai")
    if not messages:
        send_protocol_error(handler, "openai", 400, "Missing messages or prompt", "invalid_request_error", req_id)
        return

    options = _extract_options(body, "openai", use_ds=use_ds)
    is_stream = bool(body.get("stream"))
    cid = _new_id("chatcmpl")
    now_ts = int(time.time())
    ret_model = requested.strip() or model
    shield_bypass = _shield_bypass_requested(handler)
    shield_sid = shield_bridge.resolve_server_session_id(
        _handler_headers_dict(handler), body, messages, "openai_chat", key_id=str(key_info.get("id") or "")
    )
    resp_hdrs = {
        "X-Request-Id": req_id,
        "X-LuuVan-Model": model,
        "X-LuuVan-Key-Id": key_info["id"],
        "X-LuuVan-Effort-Mode": effort_info["effort_id"],
    }

    if is_stream:
        sse_started = False
        role_sent = False
        streamed_chars = 0

        def _ensure_sse() -> None:
            nonlocal sse_started
            if not sse_started:
                _begin_sse(handler, resp_hdrs)
                sse_started = True

        def _on_delta(cd: str, td: str) -> None:
            nonlocal role_sent, streamed_chars
            if not cd and not td:
                return
            _ensure_sse()
            streamed_chars += len(cd)
            delta: dict = {}
            if not role_sent:
                delta["role"] = "assistant"
                role_sent = True
            if cd:
                delta["content"] = cd
            if td:
                delta["reasoning_content"] = td
            chunk = {
                "id": cid,
                "object": "chat.completion.chunk",
                "created": now_ts,
                "model": ret_model,
                "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
            }
            _write_sse_frame(handler, chunk)

        try:
            if use_agent:
                res = _run_server_agentic_completion(
                    handler, model, use_ds, messages, body, options, effort_info, tools_spec, on_delta=_on_delta
                )
            else:
                res = shield_bridge.run_shielded_direct_completion(
                    model=model,
                    use_ds=use_ds,
                    messages=messages,
                    tools=client_tools,
                    explicit_ctx=options.get("num_ctx"),
                    session_id=shield_sid,
                    resp_hdrs=resp_hdrs,
                    streamed_flag=lambda: sse_started,
                    bypass=shield_bypass,
                    run_fn=lambda packed_msgs: _run_direct_completion(
                        handler, model, use_ds, packed_msgs, client_tools, options, effort_info["think"],
                        response_format=body.get("response_format"), stop=body.get("stop"), tool_choice=body.get("tool_choice"),
                        on_delta=_on_delta,
                    ),
                )
            _ensure_sse()
            if streamed_chars == 0 and res["content"]:
                _on_delta(res["content"], "")
            if res["tool_calls"]:
                tc_deltas = [
                    {
                        "index": i,
                        "id": tc["call_id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": json.dumps(tc["args"], ensure_ascii=False)},
                    }
                    for i, tc in enumerate(res["tool_calls"])
                ]
                tc_delta_obj = {"tool_calls": tc_deltas}
                if not role_sent:
                    tc_delta_obj["role"] = "assistant"
                    role_sent = True
                _write_sse_frame(handler, {
                    "id": cid, "object": "chat.completion.chunk", "created": now_ts, "model": ret_model,
                    "choices": [{"index": 0, "delta": tc_delta_obj, "finish_reason": None}],
                })
            elif not role_sent:
                _write_sse_frame(handler, {
                    "id": cid, "object": "chat.completion.chunk", "created": now_ts, "model": ret_model,
                    "choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}],
                })

            final_chunk: dict = {
                "id": cid,
                "object": "chat.completion.chunk",
                "created": now_ts,
                "model": ret_model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": res["finish_reason"]}],
            }
            so = body.get("stream_options")
            if isinstance(so, dict) and so.get("include_usage"):
                pt, ct = res["prompt_tokens"], res["completion_tokens"]
                cached_pt = int(res.get("cached_tokens") or 0)
                usage_obj: dict = {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}
                if cached_pt > 0:
                    usage_obj["prompt_tokens_details"] = {"cached_tokens": min(cached_pt, pt)}
                final_chunk["usage"] = usage_obj
            _write_sse_frame(handler, final_chunk)
            handler.wfile.write(b"data: [DONE]\n\n")
            handler.wfile.flush()
            api_keys_engine.record_usage(key_info["id"], res["prompt_tokens"], res["completion_tokens"], model, "openai_chat")
        except Exception as exc:
            err_status = int(getattr(exc, "status", 502) or 502)
            err_msg = str(getattr(exc, "message", str(exc)))
            err_type = _classify_upstream_error_type(err_status, err_msg)
            if not sse_started:
                send_protocol_error(handler, "openai", err_status, err_msg, err_type, req_id)
            else:
                try:
                    _write_sse_frame(handler, _err_payload("openai", err_status, err_msg, err_type))
                    handler.wfile.write(b"data: [DONE]\n\n")
                    handler.wfile.flush()
                except OSError:
                    pass
        return

    try:
        if use_agent:
            res = _run_server_agentic_completion(handler, model, use_ds, messages, body, options, effort_info, tools_spec)
        else:
            res = shield_bridge.run_shielded_direct_completion(
                model=model,
                use_ds=use_ds,
                messages=messages,
                tools=client_tools,
                explicit_ctx=options.get("num_ctx"),
                session_id=shield_sid,
                resp_hdrs=resp_hdrs,
                bypass=shield_bypass,
                run_fn=lambda packed_msgs: _run_direct_completion(
                    handler, model, use_ds, packed_msgs, client_tools, options, effort_info["think"],
                    response_format=body.get("response_format"), stop=body.get("stop"), tool_choice=body.get("tool_choice"),
                ),
            )
    except Exception as exc:
        err_status = int(getattr(exc, "status", 502) or 502)
        err_msg = str(getattr(exc, "message", str(exc)))
        err_type = _classify_upstream_error_type(err_status, err_msg)
        send_protocol_error(handler, "openai", err_status, err_msg, err_type, req_id)
        return

    pt, ct = res["prompt_tokens"], res["completion_tokens"]
    cached_pt = int(res.get("cached_tokens") or 0)
    usage_obj: dict = {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": pt + ct}
    if cached_pt > 0:
        usage_obj["prompt_tokens_details"] = {"cached_tokens": min(cached_pt, pt)}
    resp_hdrs["X-LuuVan-Tool-Rounds"] = str(res.get("tool_rounds", 0))
    if is_legacy:
        payload = {
            "id": cid,
            "object": "text_completion",
            "created": now_ts,
            "model": ret_model,
            "choices": [{"text": res["content"], "index": 0, "finish_reason": res["finish_reason"]}],
            "usage": usage_obj,
        }
    else:
        msg_obj: dict = {"role": "assistant", "content": res["content"] if res["content"] else (None if res["tool_calls"] else "")}
        if res["thinking"]:
            msg_obj["reasoning_content"] = res["thinking"]
        if res["tool_calls"]:
            msg_obj["tool_calls"] = [
                {
                    "id": tc["call_id"],
                    "type": "function",
                    "function": {"name": tc["name"], "arguments": json.dumps(tc["args"], ensure_ascii=False)},
                }
                for tc in res["tool_calls"]
            ]
        payload = {
            "id": cid,
            "object": "chat.completion",
            "created": now_ts,
            "model": ret_model,
            "choices": [{"index": 0, "message": msg_obj, "finish_reason": res["finish_reason"]}],
            "usage": usage_obj,
        }
    api_keys_engine.record_usage(key_info["id"], pt, ct, model, "openai_chat")
    handler._send_json(200, payload, is_v1=True, extra_headers=resp_hdrs)


def _handle_openai_responses(handler, body: dict, key_info: dict, req_id: str) -> None:
    requested = str(body.get("model") or "")
    model, use_ds, err = resolve_api_model(
        requested, handler.ollama_host, handler.ollama_port, engine_manager.DEFAULT_QWEN_MODEL, handler.gpu_label
    )
    if err:
        send_protocol_error(handler, "openai", err[0], err[1], "conflict_error" if err[0] == 409 else "invalid_request_error", req_id)
        return

    effort_info = resolve_api_effort(body, "responses")
    use_agent, tools_spec, agent_err = _should_use_server_agent(body, key_info, effort_info)
    if agent_err:
        send_protocol_error(handler, "openai", agent_err[0], agent_err[1], "permission_error", req_id)
        return

    messages = _responses_input_to_internal(body)
    if not messages:
        send_protocol_error(handler, "openai", 400, "Missing Responses input", "invalid_request_error", req_id)
        return

    client_tools = _normalize_schema_tools(body.get("tools"), style="openai")
    text_cfg = body.get("text") if isinstance(body.get("text"), dict) else {}
    resp_fmt = text_cfg.get("format") if isinstance(text_cfg.get("format"), dict) else None
    options = _extract_options(body, "responses", use_ds=use_ds)
    is_stream = bool(body.get("stream"))
    resp_id = _new_id("resp")
    now_ts = int(time.time())
    ret_model = requested.strip() or model
    shield_bypass = _shield_bypass_requested(handler)
    shield_sid = shield_bridge.resolve_server_session_id(
        _handler_headers_dict(handler), body, messages, "openai_responses", key_id=str(key_info.get("id") or "")
    )
    resp_hdrs = {
        "X-Request-Id": req_id,
        "X-LuuVan-Model": model,
        "X-LuuVan-Key-Id": key_info["id"],
        "X-LuuVan-Effort-Mode": effort_info["effort_id"],
    }

    def _build_resp_obj(status_str: str, output_items: list[dict], out_text: str, pt: int, ct: int) -> dict:
        return {
            "id": resp_id,
            "object": "response",
            "created_at": now_ts,
            "status": status_str,
            "model": ret_model,
            "output": output_items,
            "output_text": out_text,
            "usage": {"input_tokens": pt, "output_tokens": ct, "total_tokens": pt + ct},
            "metadata": body.get("metadata") if isinstance(body.get("metadata"), dict) else {},
        }

    if is_stream:
        stream_pack = None
        active_msgs = messages
        if not use_agent and not shield_bypass:
            stream_pack = shield_bridge.shield_pack_round(
                shield_sid, messages, client_tools, model, use_ds=use_ds, explicit_ctx=options.get("num_ctx")
            )
            active_msgs = stream_pack.messages
            resp_hdrs.update(shield_bridge.shield_diag_headers(stream_pack, shield_sid, retries=0))
        _begin_sse(handler, resp_hdrs)
        _write_sse_frame(handler, {"type": "response.created", "response": _build_resp_obj("in_progress", [], "", 0, 0)}, "response.created")
        _write_sse_frame(handler, {"type": "response.in_progress", "response": _build_resp_obj("in_progress", [], "", 0, 0)}, "response.in_progress")

        msg_id = _new_id("msg")
        msg_opened = False
        out_idx = 0

        def _on_delta(cd: str, _td: str) -> None:
            nonlocal msg_opened
            if not cd:
                return
            if not msg_opened:
                msg_opened = True
                _write_sse_frame(handler, {
                    "type": "response.output_item.added",
                    "output_index": out_idx,
                    "item": {"id": msg_id, "type": "message", "status": "in_progress", "role": "assistant", "content": []},
                }, "response.output_item.added")
                _write_sse_frame(handler, {
                    "type": "response.content_part.added",
                    "item_id": msg_id,
                    "output_index": out_idx,
                    "content_index": 0,
                    "part": {"type": "output_text", "text": "", "annotations": []},
                }, "response.content_part.added")
            _write_sse_frame(handler, {
                "type": "response.output_text.delta",
                "item_id": msg_id,
                "output_index": out_idx,
                "content_index": 0,
                "delta": cd,
            }, "response.output_text.delta")

        try:
            if use_agent:
                res = _run_server_agentic_completion(
                    handler, model, use_ds, messages, body, options, effort_info, tools_spec, on_delta=_on_delta
                )
            else:
                res = _run_direct_completion(
                    handler, model, use_ds, active_msgs, client_tools, options, effort_info["think"],
                    response_format=resp_fmt, stop=body.get("stop"), tool_choice=body.get("tool_choice"),
                    on_delta=_on_delta,
                )
                if stream_pack is not None:
                    shield_bridge.observe_prompt_tokens(model, stream_pack.after_tokens, int(res.get("prompt_tokens") or 0))

            output_items: list[dict] = []
            if res["thinking"]:
                output_items.append({
                    "id": _new_id("rs"),
                    "type": "reasoning",
                    "status": "completed",
                    "summary": [{"type": "summary_text", "text": res["thinking"]}],
                })
            if msg_opened or (not res["tool_calls"]):
                full_t = res["content"]
                msg_item = {
                    "id": msg_id,
                    "type": "message",
                    "status": "completed",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": full_t, "annotations": []}],
                }
                if not msg_opened:
                    _write_sse_frame(handler, {
                        "type": "response.output_item.added",
                        "output_index": out_idx,
                        "item": {"id": msg_id, "type": "message", "status": "in_progress", "role": "assistant", "content": []},
                    }, "response.output_item.added")
                    _write_sse_frame(handler, {
                        "type": "response.content_part.added",
                        "item_id": msg_id,
                        "output_index": out_idx,
                        "content_index": 0,
                        "part": {"type": "output_text", "text": "", "annotations": []},
                    }, "response.content_part.added")
                _write_sse_frame(handler, {
                    "type": "response.output_text.done", "item_id": msg_id, "output_index": out_idx, "content_index": 0, "text": full_t,
                }, "response.output_text.done")
                _write_sse_frame(handler, {
                    "type": "response.content_part.done", "item_id": msg_id, "output_index": out_idx, "content_index": 0,
                    "part": {"type": "output_text", "text": full_t, "annotations": []},
                }, "response.content_part.done")
                _write_sse_frame(handler, {
                    "type": "response.output_item.done", "output_index": out_idx, "item": msg_item,
                }, "response.output_item.done")
                output_items.append(msg_item)
                out_idx += 1

            for tc in res["tool_calls"]:
                fc_id = _new_id("fc")
                args_str = json.dumps(tc["args"], ensure_ascii=False)
                fc_item = {
                    "id": fc_id, "type": "function_call", "status": "completed",
                    "call_id": tc["call_id"], "name": tc["name"], "arguments": args_str,
                }
                _write_sse_frame(handler, {
                    "type": "response.output_item.added", "output_index": out_idx,
                    "item": {**fc_item, "status": "in_progress", "arguments": ""},
                }, "response.output_item.added")
                _write_sse_frame(handler, {
                    "type": "response.function_call_arguments.delta", "item_id": fc_id, "output_index": out_idx, "delta": args_str,
                }, "response.function_call_arguments.delta")
                _write_sse_frame(handler, {
                    "type": "response.function_call_arguments.done", "item_id": fc_id, "output_index": out_idx, "arguments": args_str,
                }, "response.function_call_arguments.done")
                _write_sse_frame(handler, {
                    "type": "response.output_item.done", "output_index": out_idx, "item": fc_item,
                }, "response.output_item.done")
                output_items.append(fc_item)
                out_idx += 1

            done_resp = _build_resp_obj("completed", output_items, res["content"], res["prompt_tokens"], res["completion_tokens"])
            _write_sse_frame(handler, {"type": "response.completed", "response": done_resp}, "response.completed")
            api_keys_engine.record_usage(key_info["id"], res["prompt_tokens"], res["completion_tokens"], model, "openai_responses")
        except Exception as exc:
            try:
                _write_sse_frame(handler, {"type": "error", "message": getattr(exc, "message", str(exc))}, "error")
            except OSError:
                pass
        return

    try:
        if use_agent:
            res = _run_server_agentic_completion(handler, model, use_ds, messages, body, options, effort_info, tools_spec)
        else:
            res = shield_bridge.run_shielded_direct_completion(
                model=model,
                use_ds=use_ds,
                messages=messages,
                tools=client_tools,
                explicit_ctx=options.get("num_ctx"),
                session_id=shield_sid,
                resp_hdrs=resp_hdrs,
                bypass=shield_bypass,
                run_fn=lambda packed_msgs: _run_direct_completion(
                    handler, model, use_ds, packed_msgs, client_tools, options, effort_info["think"],
                    response_format=resp_fmt, stop=body.get("stop"), tool_choice=body.get("tool_choice"),
                ),
            )
    except Exception as exc:
        send_protocol_error(handler, "openai", getattr(exc, "status", 502), getattr(exc, "message", str(exc)), "api_error", req_id)
        return

    output_items = []
    if res["thinking"]:
        output_items.append({
            "id": _new_id("rs"),
            "type": "reasoning",
            "status": "completed",
            "summary": [{"type": "summary_text", "text": res["thinking"]}],
        })
    if res["content"] or not res["tool_calls"]:
        output_items.append({
            "id": _new_id("msg"),
            "type": "message",
            "status": "completed",
            "role": "assistant",
            "content": [{"type": "output_text", "text": res["content"], "annotations": []}],
        })
    for tc in res["tool_calls"]:
        output_items.append({
            "id": _new_id("fc"),
            "type": "function_call",
            "status": "completed",
            "call_id": tc["call_id"],
            "name": tc["name"],
            "arguments": json.dumps(tc["args"], ensure_ascii=False),
        })
    resp_hdrs["X-LuuVan-Tool-Rounds"] = str(res.get("tool_rounds", 0))
    payload = _build_resp_obj("completed", output_items, res["content"], res["prompt_tokens"], res["completion_tokens"])
    api_keys_engine.record_usage(key_info["id"], res["prompt_tokens"], res["completion_tokens"], model, "openai_responses")
    handler._send_json(200, payload, is_v1=True, extra_headers=resp_hdrs)


def _handle_anthropic_count_tokens(handler, body: dict, req_id: str) -> None:
    msgs = _anthropic_to_internal(body)
    tools = _normalize_schema_tools(body.get("tools"), style="anthropic")
    total_chars = len(json.dumps(msgs, ensure_ascii=False)) + len(json.dumps(tools, ensure_ascii=False))
    handler._send_json(200, {"input_tokens": max(1, total_chars // 4)}, is_v1=True, extra_headers={"X-Request-Id": req_id})


def _handle_anthropic_messages(handler, body: dict, key_info: dict, req_id: str) -> None:
    requested = str(body.get("model") or "")
    model, use_ds, err = resolve_api_model(
        requested, handler.ollama_host, handler.ollama_port, engine_manager.DEFAULT_QWEN_MODEL, handler.gpu_label
    )
    if err:
        send_protocol_error(handler, "anthropic", err[0], err[1], "invalid_request_error", req_id)
        return

    effort_info = resolve_api_effort(body, "anthropic")
    use_agent, tools_spec, agent_err = _should_use_server_agent(body, key_info, effort_info)
    if agent_err:
        send_protocol_error(handler, "anthropic", agent_err[0], agent_err[1], "permission_error", req_id)
        return

    messages = _anthropic_to_internal(body)
    if not messages:
        send_protocol_error(handler, "anthropic", 400, "messages must be non-empty", "invalid_request_error", req_id)
        return

    client_tools = _normalize_schema_tools(body.get("tools"), style="anthropic")
    raw_tc = body.get("tool_choice") if isinstance(body.get("tool_choice"), dict) else None
    oai_tc = None
    if raw_tc:
        tct = str(raw_tc.get("type") or "")
        if tct == "any":
            oai_tc = "required"
        elif tct == "auto":
            oai_tc = "auto"
        elif tct == "tool" and raw_tc.get("name"):
            oai_tc = {"type": "function", "function": {"name": str(raw_tc["name"])}}

    options = _extract_options(body, "anthropic", use_ds=use_ds)
    is_stream = bool(body.get("stream"))
    msg_id = _new_id("msg")
    ret_model = requested.strip() or model
    shield_bypass = _shield_bypass_requested(handler)
    shield_sid = shield_bridge.resolve_server_session_id(
        _handler_headers_dict(handler), body, messages, "anthropic_messages", key_id=str(key_info.get("id") or "")
    )
    resp_hdrs = {
        "X-Request-Id": req_id,
        "X-LuuVan-Model": model,
        "X-LuuVan-Key-Id": key_info["id"],
        "X-LuuVan-Effort-Mode": effort_info["effort_id"],
    }

    if is_stream:
        stream_pack = None
        active_msgs = messages
        if not use_agent and not shield_bypass:
            stream_pack = shield_bridge.shield_pack_round(
                shield_sid, messages, client_tools, model, use_ds=use_ds, explicit_ctx=options.get("num_ctx")
            )
            active_msgs = stream_pack.messages
            resp_hdrs.update(shield_bridge.shield_diag_headers(stream_pack, shield_sid, retries=0))
        _begin_sse(handler, resp_hdrs)
        _write_sse_frame(handler, {
            "type": "message_start",
            "message": {
                "id": msg_id,
                "type": "message",
                "role": "assistant",
                "content": [],
                "model": ret_model,
                "stop_reason": None,
                "stop_sequence": None,
                "usage": {"input_tokens": 0, "output_tokens": 0},
            },
        }, "message_start")

        next_idx = 0
        open_kind = ""
        open_idx = -1

        def _close_open() -> None:
            nonlocal open_kind, open_idx
            if open_idx >= 0:
                _write_sse_frame(handler, {"type": "content_block_stop", "index": open_idx}, "content_block_stop")
                open_kind = ""
                open_idx = -1

        def _on_delta(cd: str, td: str) -> None:
            nonlocal next_idx, open_kind, open_idx
            if td:
                if open_kind != "thinking":
                    _close_open()
                    open_idx = next_idx
                    next_idx += 1
                    open_kind = "thinking"
                    _write_sse_frame(handler, {
                        "type": "content_block_start",
                        "index": open_idx,
                        "content_block": {"type": "thinking", "thinking": ""},
                    }, "content_block_start")
                _write_sse_frame(handler, {
                    "type": "content_block_delta",
                    "index": open_idx,
                    "delta": {"type": "thinking_delta", "thinking": td},
                }, "content_block_delta")
            if cd:
                if open_kind != "text":
                    _close_open()
                    open_idx = next_idx
                    next_idx += 1
                    open_kind = "text"
                    _write_sse_frame(handler, {
                        "type": "content_block_start",
                        "index": open_idx,
                        "content_block": {"type": "text", "text": ""},
                    }, "content_block_start")
                _write_sse_frame(handler, {
                    "type": "content_block_delta",
                    "index": open_idx,
                    "delta": {"type": "text_delta", "text": cd},
                }, "content_block_delta")

        try:
            if use_agent:
                res = _run_server_agentic_completion(
                    handler, model, use_ds, messages, body, options, effort_info, tools_spec, on_delta=_on_delta
                )
            else:
                res = _run_direct_completion(
                    handler, model, use_ds, active_msgs, client_tools, options, effort_info["think"],
                    stop=body.get("stop_sequences"), tool_choice=oai_tc, on_delta=_on_delta,
                )
                if stream_pack is not None:
                    shield_bridge.observe_prompt_tokens(model, stream_pack.after_tokens, int(res.get("prompt_tokens") or 0))
            if open_kind != "text" and res["content"]:
                _on_delta(res["content"], "")
            _close_open()

            for tc in res["tool_calls"]:
                idx = next_idx
                next_idx += 1
                _write_sse_frame(handler, {
                    "type": "content_block_start",
                    "index": idx,
                    "content_block": {"type": "tool_use", "id": tc["call_id"], "name": tc["name"], "input": {}},
                }, "content_block_start")
                _write_sse_frame(handler, {
                    "type": "content_block_delta",
                    "index": idx,
                    "delta": {"type": "input_json_delta", "partial_json": json.dumps(tc["args"], ensure_ascii=False)},
                }, "content_block_delta")
                _write_sse_frame(handler, {"type": "content_block_stop", "index": idx}, "content_block_stop")

            if next_idx == 0:
                _write_sse_frame(handler, {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}, "content_block_start")
                _write_sse_frame(handler, {"type": "content_block_stop", "index": 0}, "content_block_stop")

            stop_r = "tool_use" if res["tool_calls"] else ("max_tokens" if res["finish_reason"] == "length" else "end_turn")
            _write_sse_frame(handler, {
                "type": "message_delta",
                "delta": {"stop_reason": stop_r, "stop_sequence": None},
                "usage": {"output_tokens": res["completion_tokens"]},
            }, "message_delta")
            _write_sse_frame(handler, {"type": "message_stop"}, "message_stop")
            api_keys_engine.record_usage(key_info["id"], res["prompt_tokens"], res["completion_tokens"], model, "anthropic_messages")
        except Exception as exc:
            try:
                _write_sse_frame(handler, _err_payload("anthropic", getattr(exc, "status", 502), getattr(exc, "message", str(exc)), "api_error"), "error")
            except OSError:
                pass
        return

    try:
        if use_agent:
            res = _run_server_agentic_completion(handler, model, use_ds, messages, body, options, effort_info, tools_spec)
        else:
            res = shield_bridge.run_shielded_direct_completion(
                model=model,
                use_ds=use_ds,
                messages=messages,
                tools=client_tools,
                explicit_ctx=options.get("num_ctx"),
                session_id=shield_sid,
                resp_hdrs=resp_hdrs,
                bypass=shield_bypass,
                run_fn=lambda packed_msgs: _run_direct_completion(
                    handler, model, use_ds, packed_msgs, client_tools, options, effort_info["think"],
                    stop=body.get("stop_sequences"), tool_choice=oai_tc,
                ),
            )
    except Exception as exc:
        send_protocol_error(handler, "anthropic", getattr(exc, "status", 502), getattr(exc, "message", str(exc)), "api_error", req_id)
        return

    blocks: list[dict] = []
    if res["thinking"]:
        blocks.append({"type": "thinking", "thinking": res["thinking"]})
    if res["content"] or not res["tool_calls"]:
        blocks.append({"type": "text", "text": res["content"]})
    for tc in res["tool_calls"]:
        blocks.append({"type": "tool_use", "id": tc["call_id"], "name": tc["name"], "input": tc["args"]})

    stop_r = "tool_use" if res["tool_calls"] else ("max_tokens" if res["finish_reason"] == "length" else "end_turn")
    resp_hdrs["X-LuuVan-Tool-Rounds"] = str(res.get("tool_rounds", 0))
    payload = {
        "id": msg_id,
        "type": "message",
        "role": "assistant",
        "model": ret_model,
        "content": blocks,
        "stop_reason": stop_r,
        "stop_sequence": None,
        "usage": {"input_tokens": res["prompt_tokens"], "output_tokens": res["completion_tokens"]},
    }
    api_keys_engine.record_usage(key_info["id"], res["prompt_tokens"], res["completion_tokens"], model, "anthropic_messages")
    handler._send_json(200, payload, is_v1=True, extra_headers=resp_hdrs)


def _handle_gemini_generate(handler, path: str, raw_query: str, body: dict, key_info: dict, req_id: str) -> None:
    tail = path[len("/v1beta/models/"):]
    if ":" not in tail:
        send_protocol_error(handler, "gemini", 404, f"Unsupported endpoint: {path}", "not_found", req_id)
        return
    raw_model, action = tail.rsplit(":", 1)
    if action not in ("generateContent", "streamGenerateContent"):
        send_protocol_error(handler, "gemini", 404, f"Unsupported action '{action}'", "not_found", req_id)
        return

    model, use_ds, err = resolve_api_model(
        raw_model, handler.ollama_host, handler.ollama_port, engine_manager.DEFAULT_QWEN_MODEL, handler.gpu_label
    )
    if err:
        send_protocol_error(handler, "gemini", err[0], err[1], "failed_precondition", req_id)
        return

    effort_info = resolve_api_effort(body, "gemini")
    use_agent, tools_spec, agent_err = _should_use_server_agent(body, key_info, effort_info)
    if agent_err:
        send_protocol_error(handler, "gemini", agent_err[0], agent_err[1], "permission_error", req_id)
        return

    messages = _gemini_to_internal(body)
    if not messages:
        send_protocol_error(handler, "gemini", 400, "Missing Gemini contents", "invalid_request_error", req_id)
        return

    client_tools = _normalize_schema_tools(body.get("tools"), style="gemini")
    gc = body.get("generationConfig") if isinstance(body.get("generationConfig"), dict) else {}
    resp_fmt = {"type": "json_object"} if gc.get("responseMimeType") == "application/json" else None
    options = _extract_options(body, "gemini", use_ds=use_ds)
    is_stream = action == "streamGenerateContent"
    shield_bypass = _shield_bypass_requested(handler)
    shield_sid = shield_bridge.resolve_server_session_id(
        _handler_headers_dict(handler), body, messages, "gemini", key_id=str(key_info.get("id") or "")
    )
    resp_hdrs = {
        "X-Request-Id": req_id,
        "X-LuuVan-Model": model,
        "X-LuuVan-Key-Id": key_info["id"],
        "X-LuuVan-Effort-Mode": effort_info["effort_id"],
    }

    def _gemini_envelope(parts: list[dict], finish: str, pt: int, ct: int) -> dict:
        return {
            "candidates": [{
                "content": {"role": "model", "parts": parts},
                "finishReason": finish,
                "index": 0,
            }],
            "usageMetadata": {
                "promptTokenCount": pt,
                "candidatesTokenCount": ct,
                "totalTokenCount": pt + ct,
            },
            "modelVersion": model,
        }

    if is_stream:
        stream_pack = None
        active_msgs = messages
        if not use_agent and not shield_bypass:
            stream_pack = shield_bridge.shield_pack_round(
                shield_sid, messages, client_tools, model, use_ds=use_ds, explicit_ctx=options.get("num_ctx")
            )
            active_msgs = stream_pack.messages
            resp_hdrs.update(shield_bridge.shield_diag_headers(stream_pack, shield_sid, retries=0))
        _begin_sse(handler, resp_hdrs)
        g_streamed = 0

        def _on_delta(cd: str, td: str) -> None:
            nonlocal g_streamed
            pts: list[dict] = []
            if td:
                pts.append({"text": td, "thought": True})
            if cd:
                g_streamed += len(cd)
                pts.append({"text": cd})
            if pts:
                _write_sse_frame(handler, _gemini_envelope(pts, "", 0, 0))

        try:
            if use_agent:
                res = _run_server_agentic_completion(
                    handler, model, use_ds, messages, body, options, effort_info, tools_spec, on_delta=_on_delta
                )
            else:
                res = _run_direct_completion(
                    handler, model, use_ds, active_msgs, client_tools, options, effort_info["think"],
                    response_format=resp_fmt, stop=gc.get("stopSequences"), on_delta=_on_delta,
                )
                if stream_pack is not None:
                    shield_bridge.observe_prompt_tokens(model, stream_pack.after_tokens, int(res.get("prompt_tokens") or 0))
            if g_streamed == 0 and res["content"]:
                _on_delta(res["content"], "")
            tail_parts: list[dict] = [
                {"functionCall": {"name": tc["name"], "args": tc["args"]}}
                for tc in res["tool_calls"]
            ]
            if not tail_parts and not res["content"] and not res["thinking"]:
                tail_parts = [{"text": ""}]
            fin = "MAX_TOKENS" if res["finish_reason"] == "length" else "STOP"
            _write_sse_frame(handler, _gemini_envelope(tail_parts, fin, res["prompt_tokens"], res["completion_tokens"]))
            api_keys_engine.record_usage(key_info["id"], res["prompt_tokens"], res["completion_tokens"], model, "gemini")
        except Exception as exc:
            try:
                _write_sse_frame(handler, _err_payload("gemini", getattr(exc, "status", 502), getattr(exc, "message", str(exc)), "api_error"))
            except OSError:
                pass
        return

    try:
        if use_agent:
            res = _run_server_agentic_completion(handler, model, use_ds, messages, body, options, effort_info, tools_spec)
        else:
            res = shield_bridge.run_shielded_direct_completion(
                model=model,
                use_ds=use_ds,
                messages=messages,
                tools=client_tools,
                explicit_ctx=options.get("num_ctx"),
                session_id=shield_sid,
                resp_hdrs=resp_hdrs,
                bypass=shield_bypass,
                run_fn=lambda packed_msgs: _run_direct_completion(
                    handler, model, use_ds, packed_msgs, client_tools, options, effort_info["think"],
                    response_format=resp_fmt, stop=gc.get("stopSequences"),
                ),
            )
    except Exception as exc:
        send_protocol_error(handler, "gemini", getattr(exc, "status", 502), getattr(exc, "message", str(exc)), "api_error", req_id)
        return

    parts: list[dict] = []
    if res["thinking"]:
        parts.append({"text": res["thinking"], "thought": True})
    if res["content"] or not res["tool_calls"]:
        parts.append({"text": res["content"]})
    for tc in res["tool_calls"]:
        parts.append({"functionCall": {"name": tc["name"], "args": tc["args"]}})
    fin = "MAX_TOKENS" if res["finish_reason"] == "length" else "STOP"
    resp_hdrs["X-LuuVan-Tool-Rounds"] = str(res.get("tool_rounds", 0))
    payload = _gemini_envelope(parts, fin, res["prompt_tokens"], res["completion_tokens"])
    api_keys_engine.record_usage(key_info["id"], res["prompt_tokens"], res["completion_tokens"], model, "gemini")
    handler._send_json(200, payload, is_v1=True, extra_headers=resp_hdrs)


def handle_api_get(handler, path: str, raw_query: str, key_info: dict) -> None:
    req_id = _new_id("req")
    proto = _detect_protocol_from_path(path)
    if path == "/v1/models" or path.startswith("/v1/models/") or path == "/v1beta/models" or path.startswith("/v1beta/models/"):
        _handle_models_get(handler, path, proto, req_id)
        return
    send_protocol_error(handler, proto, 404, f"Not found: {path}", "not_found", req_id)


def handle_api_post(handler, path: str, raw_query: str, key_info: dict, max_body_bytes: int) -> None:
    req_id = _new_id("req")
    proto = _detect_protocol_from_path(path)
    try:
        body = handler._read_json_body(max_body_bytes)
    except (ValueError, json.JSONDecodeError) as exc:
        send_protocol_error(handler, proto, 400, str(exc), "invalid_request_error", req_id)
        return

    if path in ("/v1/chat/completions", "/v1/completions"):
        _handle_openai_chat(handler, path, body, key_info, req_id)
        return
    if path == "/v1/responses":
        _handle_openai_responses(handler, body, key_info, req_id)
        return
    if path == "/v1/embeddings":
        _handle_embeddings(handler, body, key_info, req_id)
        return
    if path == "/v1/messages/count_tokens":
        _handle_anthropic_count_tokens(handler, body, req_id)
        return
    if path == "/v1/messages":
        _handle_anthropic_messages(handler, body, key_info, req_id)
        return
    if path.startswith("/v1beta/models/"):
        _handle_gemini_generate(handler, path, raw_query, body, key_info, req_id)
        return

    send_protocol_error(handler, proto, 404, f"Unsupported API path: {path}", "not_found", req_id)
