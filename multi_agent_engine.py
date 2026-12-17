"""Selectable 1-Agent / 2-Agent / 3-Agent & 5-Level Effort Engine for Luu Van AI v7.1."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import time
from typing import Callable

VALID_AGENT_MODES = ("single", "multi_2", "multi_3")
VALID_EFFORT_MODES = ("fast", "balanced", "deep", "thorough", "max")

EFFORT_PROFILES: dict[str, dict] = {
    "fast": {
        "id": "fast",
        "label": "Nhanh",
        "agent_mode": "single",
        "think": False,
        "max_rounds": 2,
        "max_auto_skills": 0,
        "include_skill_index": False,
        "use_harness_lessons": False,
        "specialist_max_rounds": 2,
        "fast_tools_only": True,
        "system_hint": (
            "[CHẾ ĐỘ NHANH] Trả lời trực tiếp, súc tích, đi thẳng vào kết quả. "
            "Chỉ gọi công cụ khi thực sự bắt buộc (tối đa 2 lượt)."
        ),
    },
    "balanced": {
        "id": "balanced",
        "label": "Vừa",
        "agent_mode": "single",
        "think": False,
        "max_rounds": 6,
        "max_auto_skills": 2,
        "include_skill_index": True,
        "use_harness_lessons": True,
        "specialist_max_rounds": 4,
        "fast_tools_only": False,
        "system_hint": "",
    },
    "deep": {
        "id": "deep",
        "label": "Đợi chút",
        "agent_mode": "single",
        "think": True,
        "max_rounds": 12,
        "max_auto_skills": 3,
        "include_skill_index": True,
        "use_harness_lessons": True,
        "specialist_max_rounds": 6,
        "fast_tools_only": False,
        "system_hint": (
            "[CHẾ ĐỘ ĐỢI CHÚT — SUY LUẬN SÂU] Phân tích kỹ yêu cầu, tự kiểm tra trường hợp biên "
            "và xác minh bằng công cụ trước khi kết luận."
        ),
    },
    "thorough": {
        "id": "thorough",
        "label": "Hơi lâu á",
        "agent_mode": "multi_2",
        "think": True,
        "max_rounds": 12,
        "max_auto_skills": 3,
        "include_skill_index": True,
        "use_harness_lessons": True,
        "specialist_max_rounds": 6,
        "fast_tools_only": False,
        "system_hint": (
            "[CHẾ ĐỘ HƠI LÂU Á — 2 AGENTS PHẢN BIỆN] Thực thi đầy đủ và kiểm chứng chéo logic, "
            "số liệu, ca biên."
        ),
    },
    "max": {
        "id": "max",
        "label": "Ngủ 1 giấc đi",
        "agent_mode": "multi_3",
        "think": True,
        "max_rounds": 18,
        "max_auto_skills": 4,
        "include_skill_index": True,
        "use_harness_lessons": True,
        "specialist_max_rounds": 10,
        "fast_tools_only": False,
        "system_hint": (
            "[CHẾ ĐỘ NGỦ 1 GIẤC ĐI — HỘI ĐỒNG 3 AGENTS TỐI ĐA] Đào sâu toàn diện từ nhiều góc độ, "
            "kiểm chứng bằng công cụ và tổng hợp chuẩn production."
        ),
    },
}


def normalize_effort_mode(raw: object) -> str:
    """Normalize user-selected effort mode name/alias to canonical ID."""
    clean = str(raw or "balanced").strip().lower()
    if clean in ("fast", "nhanh", "quick", "instant"):
        return "fast"
    if clean in ("balanced", "vua", "vừa", "normal", "default", "medium"):
        return "balanced"
    if clean in ("deep", "doi_chut", "đợi chút", "doi chut", "think"):
        return "deep"
    if clean in ("thorough", "hoi_lau", "hơi lâu á", "hoi lau a", "multi_2"):
        return "thorough"
    if clean in ("max", "ngu", "ngủ 1 giấc đi", "ngu 1 giac di", "sleep", "multi_3", "council"):
        return "max"
    return "balanced"


def get_effort_profile(raw: object) -> dict:
    """Return a safe copy of the effort configuration profile."""
    return dict(EFFORT_PROFILES[normalize_effort_mode(raw)])


def normalize_agent_mode(raw: object) -> str:
    clean = str(raw or "single").strip().lower()
    if clean in ("2", "multi2", "multi_2", "dual"):
        return "multi_2"
    if clean in ("3", "multi3", "multi_3", "swarm", "council"):
        return "multi_3"
    return "single"


def build_team_blueprint(mode: str, domain: str, user_prompt: str = "") -> list[dict]:
    """Return ordered specialist specs for multi_2 or multi_3 based on task domain."""
    norm_mode = normalize_agent_mode(mode)
    dom = str(domain or "general").strip().lower()
    low = str(user_prompt or "").lower()

    if norm_mode == "multi_2":
        return [
            {
                "id": "builder",
                "role": "Chuyên gia Thực thi",
                "focus": "Phân tích và triển khai giải pháp đầy đủ với công cụ",
                "use_tools": True,
                "instruction": (
                    "Bạn là **Agent 1 — Chuyên gia Thực thi**.\n"
                    "Hãy giải quyết trực diện yêu cầu bằng mã nguồn, công cụ, phép tính hoặc tài liệu cụ thể. "
                    "Trình bày rõ giả định, kết quả kiểm chứng và các điểm cần đồng nghiệp phản biện."
                ),
            },
            {
                "id": "critic",
                "role": "Phản biện & Kiểm chứng",
                "focus": "Soi lỗi logic, ca biên, sai số hoặc thiếu sót kiểm chứng",
                "use_tools": False,
                "instruction": (
                    "Bạn là **Agent 2 — Phản biện & Kiểm chứng Độc lập**.\n"
                    "Hãy kiểm tra chặt chẽ phương án của Agent 1: tìm lỗi cú pháp/logic, thiếu trường hợp biên, "
                    "số liệu chưa có nguồn hoặc giả định rủi ro. Đưa ra danh sách chỉnh sửa cụ thể, súc tích."
                ),
            },
        ]

    if norm_mode == "multi_3":
        if dom in ("coding", "frontend", "system"):
            return [
                {
                    "id": "architect",
                    "role": "Kiến trúc sư & Lập trình",
                    "focus": "Thiết kế kiến trúc, viết mã nguồn và chạy kiểm thử",
                    "use_tools": True,
                    "instruction": (
                        "Bạn là **Chuyên gia 1 — Kiến trúc sư & Lập trình**.\n"
                        "Phân tích kiến trúc, triển khai mã nguồn sạch vào workspace (nếu cần) và kiểm chứng bằng công cụ."
                    ),
                },
                {
                    "id": "qa_security",
                    "role": "Kỹ sư QA & Bảo mật",
                    "focus": "Soi lỗ hổng OWASP, race condition, validation và ca kiểm thử",
                    "use_tools": False,
                    "instruction": (
                        "Bạn là **Chuyên gia 2 — Kỹ sư QA & Bảo mật**.\n"
                        "Đánh giá yêu cầu theo góc nhìn bảo mật (OWASP, injection, quyền truy cập, rò rỉ bí mật) "
                        "và liệt kê các test case dễ gãy nhất."
                    ),
                },
                {
                    "id": "perf_edge",
                    "role": "Chuyên gia Tối ưu & Ca biên",
                    "focus": "Đánh giá độ phức tạp, hiệu năng, bộ nhớ và edge cases",
                    "use_tools": False,
                    "instruction": (
                        "Bạn là **Chuyên gia 3 — Tối ưu Hiệu năng & Ca biên**.\n"
                        "Chỉ ra nút thắt cổ chai I/O, bộ nhớ, tương thích đa nền tảng và đề xuất cải tiến gọn gàng nhất."
                    ),
                },
            ]

        if dom in ("research", "browser"):
            return [
                {
                    "id": "researcher",
                    "role": "Nghiên cứu viên Chính",
                    "focus": "Thu thập thông tin đa chiều và nguồn gốc uy tín",
                    "use_tools": True,
                    "instruction": (
                        "Bạn là **Chuyên gia 1 — Nghiên cứu viên Chính**.\n"
                        "Dùng công cụ tra cứu web/tài liệu tìm số liệu mới nhất kèm liên kết nguồn thật."
                    ),
                },
                {
                    "id": "verifier",
                    "role": "Kiểm chứng viên Độc lập",
                    "focus": "Đối chiếu chéo mốc thời gian, giá trị và nguồn phản chứng",
                    "use_tools": True,
                    "instruction": (
                        "Bạn là **Chuyên gia 2 — Kiểm chứng viên Độc lập**.\n"
                        "Tìm nguồn độc lập khác để xác thực hoặc bác bỏ các số liệu phổ biến, ghi rõ ngày/mốc cập nhật."
                    ),
                },
                {
                    "id": "skeptic",
                    "role": "Phân tích Đối lập",
                    "focus": "Chỉ ra thiên kiến, ngoại lệ và giới hạn áp dụng",
                    "use_tools": False,
                    "instruction": (
                        "Bạn là **Chuyên gia 3 — Phân tích Đối lập**.\n"
                        "Nêu các rủi ro, điều kiện tiên quyết, điểm chưa chắc chắn hoặc trường hợp ngược lại."
                    ),
                },
            ]

        is_biz = dom in ("office", "data") or any(
            k in low for k in ("ceo", "marketing", "sales", "kinh doanh", "doanh thu", "ngân sách", "excel", "word", "slide")
        )
        return [
            {
                "id": "lead_strategist",
                "role": "Chiến lược gia & Điều phối" if is_biz else "Chuyên gia Giải pháp Chính",
                "focus": "Xây dựng cấu trúc giải pháp, kế hoạch và sản phẩm chính",
                "use_tools": True,
                "instruction": (
                    "Bạn là **Chuyên gia 1 — Chiến lược & Triển khai**.\n"
                    "Lập phương án tổng thể rõ ràng (có thể tạo file Word/Excel/PDF/Slide hoặc tra cứu nếu cần)."
                ),
            },
            {
                "id": "quant_analyst",
                "role": "Chuyên gia Dữ liệu & Tài chính" if is_biz else "Chuyên gia Kiểm chứng Sự thật",
                "focus": "Soi số liệu, công thức tài chính, KPI và bằng chứng thực tế",
                "use_tools": False,
                "instruction": (
                    "Bạn là **Chuyên gia 2 — Dữ liệu & Định lượng**.\n"
                    "Rà soát các giả định số liệu, phép tính chi phí/ROI/KPI và tính khả thi định lượng."
                ),
            },
            {
                "id": "risk_critic",
                "role": "Phản biện Rủi ro & Thực thi",
                "focus": "Tìm điểm mù vận hành, phản ứng thị trường và phương án dự phòng",
                "use_tools": False,
                "instruction": (
                    "Bạn là **Chuyên gia 3 — Phản biện Độc lập**.\n"
                    "Chỉ ra điểm yếu, câu hỏi phản biện từ khách hàng/sếp và hành động giảm rủi ro cụ thể."
                ),
            },
        ]

    return []


def _summarize_note(text: str, limit: int = 240) -> str:
    lines = [ln.strip(" -#*>") for ln in str(text or "").splitlines() if ln.strip()]
    joined = " · ".join(lines[:3])
    return (joined[:limit] + "…") if len(joined) > limit else (joined or "Hoàn tất phân tích.")


def run_multi_agent_workflow(
    *,
    mode: str,
    user_prompt: str,
    domain: str,
    run_specialist_fn: Callable[..., dict],
    emit_sse: Callable[[dict], None],
    can_parallel: bool = True,
    specialist_max_rounds: int = 6,
) -> dict:
    """Coordinate multi_2 (sequential Builder->Critic->Synthesizer) or multi_3 council."""
    norm_mode = normalize_agent_mode(mode)
    spec_rounds = max(1, min(int(specialist_max_rounds or 6), 16))
    blueprint = build_team_blueprint(norm_mode, domain, user_prompt)
    if not blueprint:
        return run_specialist_fn("", max_rounds=12, stream_to_client=True, allow_tools=True)

    # On single-slot servers (DeepSeek -np 1), sequential execution keeps KV-cache warm & avoids queue delay.
    parallel_exec = bool(can_parallel and norm_mode == "multi_3")
    emit_sse({
        "type": "agent_team_start",
        "mode": norm_mode,
        "domain": domain,
        "parallel": parallel_exec,
        "agents": [
            {"id": a["id"], "role": a["role"], "focus": a["focus"], "status": "pending"}
            for a in blueprint
        ],
    })

    results_by_id: dict[str, dict] = {}

    def _exec_member(spec: dict, extra_context: str = "") -> dict:
        aid = spec["id"]
        emit_sse({
            "type": "agent_update",
            "agent_id": aid,
            "role": spec["role"],
            "status": "running",
            "summary": spec["focus"],
        })
        t0 = time.monotonic()
        patch = (
            f"{spec['instruction']}\n"
            "Giới hạn trình bày trong 220-400 từ trọng tâm, đi thẳng vào luận điểm và bằng chứng kỹ thuật."
            + (f"\n\n{extra_context}" if extra_context else "")
        )
        try:
            res = run_specialist_fn(
                patch,
                max_rounds=(spec_rounds if spec.get("use_tools") else 0),
                stream_to_client=False,
                allow_tools=bool(spec.get("use_tools")),
            )
            dur_ms = int((time.monotonic() - t0) * 1000)
            content = str(res.get("content") or "").strip()
            traj = str(res.get("trajectory") or "").strip()
            out_rec = {
                "id": aid,
                "role": spec["role"],
                "ok": True,
                "content": content,
                "trajectory": traj,
                "duration_ms": dur_ms,
                "eval_count": int(res.get("eval_count") or 0),
                "eval_duration": int(res.get("eval_duration") or 0),
                "tool_rounds": int(res.get("tool_rounds") or 0),
            }
            emit_sse({
                "type": "agent_update",
                "agent_id": aid,
                "role": spec["role"],
                "status": "done",
                "duration_ms": dur_ms,
                "summary": _summarize_note(content, 200),
                "detail": content[:1800],
            })
            return out_rec
        except Exception as exc:
            dur_ms = int((time.monotonic() - t0) * 1000)
            emit_sse({
                "type": "agent_update",
                "agent_id": aid,
                "role": spec["role"],
                "status": "error",
                "duration_ms": dur_ms,
                "summary": f"Lỗi: {exc}",
            })
            return {
                "id": aid,
                "role": spec["role"],
                "ok": False,
                "content": f"(Agent gặp lỗi: {exc})",
                "trajectory": "",
                "duration_ms": dur_ms,
                "eval_count": 0,
                "eval_duration": 0,
                "tool_rounds": 0,
            }

    if norm_mode == "multi_2":
        builder_spec, critic_spec = blueprint[0], blueprint[1]
        b_res = _exec_member(builder_spec)
        results_by_id[builder_spec["id"]] = b_res
        critic_ctx = (
            f"# KẾT QUẢ CỦA {builder_spec['role'].upper()}\n{b_res['content'][:3200]}\n\n"
            f"# NHẬT KÝ CÔNG CỤ ĐÃ CHẠY\n{b_res['trajectory'][:1400] or '(Không dùng công cụ)'}"
        )
        c_res = _exec_member(critic_spec, critic_ctx)
        results_by_id[critic_spec["id"]] = c_res
    elif parallel_exec:
        with ThreadPoolExecutor(max_workers=len(blueprint), thread_name_prefix="lv-agent") as pool:
            futs = [(spec, pool.submit(_exec_member, spec)) for spec in blueprint]
            for spec, fut in futs:
                results_by_id[spec["id"]] = fut.result()
    else:
        for spec in blueprint:
            results_by_id[spec["id"]] = _exec_member(spec)

    # Final Synthesis (streams directly to user & may run tools to fix Critic findings!)
    emit_sse({
        "type": "agent_synthesis_start",
        "title": f"Tổng hợp kết quả từ {len(blueprint)} Agent",
    })
    brief_blocks: list[str] = []
    for spec in blueprint:
        rec = results_by_id.get(spec["id"]) or {}
        traj_part = f"\n[Tool trajectory]\n{rec.get('trajectory', '')[:900]}" if rec.get("trajectory") else ""
        brief_blocks.append(f"## {spec['role']}\n{str(rec.get('content') or '')[:2600]}{traj_part}")

    synth_patch = (
        f"Bạn là **Tổng hợp Trưởng (Lead Synthesizer)** điều phối đội {len(blueprint)} Agent.\n"
        "Dưới đây là kết quả phân tích độc lập và phản biện của từng chuyên gia:\n\n"
        + "\n\n".join(brief_blocks)
        + "\n\n# NHIỆM VỤ TỔNG HỢP CUỐI CÙNG\n"
        "1. Hợp nhất các phần chính xác nhất, xử lý triệt để mọi lỗi/ca biên mà chuyên gia QA hoặc Phản biện đã chỉ ra.\n"
        "2. Nếu có tệp trong workspace cần vá lỗi hoặc xuất sản phẩm cuối (.docx/.xlsx/.pdf/.html), dùng công cụ hoàn thiện ngay trước khi chốt.\n"
        "3. Trả lời mạch lạc, đầy đủ, không lặp lại máy móc văn phong báo cáo nội bộ giữa các Agent."
    )
    final_res = run_specialist_fn(
        synth_patch,
        max_rounds=4,
        stream_to_client=True,
        allow_tools=True,
    )

    total_rounds = sum(int(r.get("tool_rounds") or 0) for r in results_by_id.values()) + int(final_res.get("tool_rounds") or 0)
    return {
        "content": final_res.get("content") or "",
        "thinking": final_res.get("thinking") or "",
        "last_done_chunk": final_res.get("last_done_chunk") or {},
        "eval_count": int(final_res.get("eval_count") or 0),
        "eval_duration": int(final_res.get("eval_duration") or 0),
        "tool_rounds": total_rounds,
    }
