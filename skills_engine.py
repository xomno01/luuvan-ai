"""Progressive Disclosure Skill Registry, Slash Router & SSRF-Safe GitHub Importer for Luu Van AI."""

from __future__ import annotations

from datetime import datetime, timezone
import ipaddress
import http.client
import json
import os
from pathlib import Path
import re
import socket
import ssl
import threading
import unicodedata
import urllib.parse

import dot_engine

MAX_GITHUB_SKILL_BYTES = 120 * 1024  # 120 KB hard cap
GITHUB_FETCH_TIMEOUT_SEC = 15
MAX_REDIRECTS = 3
VALID_MODES = frozenset({"auto", "pinned", "off"})
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_WORD_RE = re.compile(r"[a-z0-9_-]+")
_STORE_LOCK = threading.Lock()


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _strip_accents(text: str) -> str:
    norm = unicodedata.normalize("NFD", (text or "").replace("đ", "d").replace("Đ", "D"))
    return "".join(ch for ch in norm if unicodedata.category(ch) != "Mn").lower()


def _sanitize_slug(raw: str, fallback: str = "custom-skill") -> str:
    cleaned = re.sub(r"[^a-z0-9_-]+", "-", _strip_accents(str(raw or "")).strip()).strip("-_")
    cleaned = re.sub(r"-{2,}", "-", cleaned)[:56]
    if not cleaned or not cleaned[0].isalnum():
        return fallback
    return cleaned


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json_atomic(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _skill(
    slug: str,
    name: str,
    source: str,
    category: str,
    summary: str,
    triggers: list[str],
    instructions: str,
) -> dict:
    return {
        "slug": slug,
        "name": name,
        "source": source,
        "category": category,
        "summary": summary,
        "triggers": list(triggers),
        "instructions": instructions.strip(),
    }


BUILTIN_SKILLS: list[dict] = [
    # --- Gemini (4) ---
    _skill(
        "gemini-api-dev",
        "Gemini API & GenAI SDK",
        "google-gemini/gemini-skills",
        "gemini",
        "Tích hợp chuẩn Google GenAI SDK (`google-genai`), structured outputs, streaming & multimodal.",
        ["gemini", "genai", "google-genai", "gemini api", "interactions api", "live api", "veo", "imagen", "multimodal"],
        "1. Luôn dùng SDK `google-genai` (`from google import genai; client = genai.Client()`), tránh SDK cũ `google-generativeai` đã deprecated.\n"
        "2. Ưu tiên model Gemini mới nhất đúng tác vụ (Flash cho tốc độ/chi phí, Pro cho suy luận sâu), khai báo `response_schema` JSON rõ ràng khi cần output có cấu trúc.\n"
        "3. Không hardcode `GEMINI_API_KEY`; đọc qua biến môi trường, xử lý rate-limit/timeout và trích xuất text/tool calls an toàn.",
    ),
    _skill(
        "deep-research",
        "Nghiên cứu Sâu Đa nguồn",
        "google-gemini/gemini-skills",
        "gemini",
        "Tìm kiếm đa góc độ, đọc nguồn gốc đầy đủ, đối chiếu mâu thuẫn và tổng hợp báo cáo có trích dẫn.",
        ["research", "nghiên cứu", "tìm hiểu sâu", "so sánh", "báo cáo", "tổng hợp", "nguồn", "fact check", "kiểm chứng"],
        "1. Chia câu hỏi lớn thành 3-5 truy vấn con độc lập và gọi `web_search` với góc nhìn đối lập.\n"
        "2. Dùng `fetch_webpage` đọc nội dung gốc các trang uy tín thay vì chỉ dựa vào snippet ngắn.\n"
        "3. Đối chiếu chéo số liệu, ngày tháng và công bố rõ điểm đồng thuận vs mâu thuẫn; mọi khẳng định quan trọng phải gắn link `[Tiêu đề](URL)` thật từ tool.",
    ),
    _skill(
        "frontend-design",
        "Thiết kế Frontend Hiện đại",
        "google-gemini/gemini-skills",
        "gemini",
        "Xây dựng bố cục web tinh gọn, phân cấp thị giác rõ, responsive mobile-first và trạng thái UI đầy đủ.",
        ["frontend", "giao diện", "landing page", "css", "html", "tailwind", "responsive", "layout", "bố cục", "web app"],
        "1. Xác định rõ lưới bố cục, nhịp khoảng trắng (`clamp`, CSS grid/flex) và phân cấp typographic trước khi viết markup.\n"
        "2. Tách biến màu, chữ, bán kính, khoảng cách vào token CSS thống nhất; không lặp màu hex cứng khắp nơi.\n"
        "3. Bảo đảm đủ 4 trạng thái (loading, empty, error, success), focus-visible cho bàn phím và 0 tràn ngang trên 375px.",
    ),
    _skill(
        "workspace-conductor",
        "Điều phối Workspace & Phiên",
        "google-gemini/gemini-skills",
        "gemini",
        "Quản lý track tiến độ, tệp workspace đa file và ghim ràng buộc phiên qua `plan_update` & `session_pin_fact`.",
        ["workspace", "track", "kế hoạch", "conductor", "multi-file", "nhiều file", "dự án", "ghi nhớ phiên", "ràng buộc"],
        "1. Đọc danh sách tệp (`ide_list_files`) và sổ tay phiên (`session_get_ledger`) trước khi sửa dự án có sẵn.\n"
        "2. Khi người dùng đặt ràng buộc cứng (DB, stack, port, quy ước tên), gọi ngay `session_pin_fact` để khóa vĩnh viễn.\n"
        "3. Với tác vụ >= 3 bước, cập nhật `plan_update` (`in_progress` -> `done`) và giữ thay đổi gọn, đúng phạm vi.",
    ),
    # --- Superpowers (4) ---
    _skill(
        "systematic-debugging",
        "Gỡ lỗi Hệ thống Tận gốc",
        "obra/superpowers",
        "superpowers",
        "Quy trình 4 pha: Tái hiện lỗi -> Cô lập nguyên nhân gốc -> Sửa tối thiểu -> Xác minh sạch.",
        ["debug", "bug", "lỗi", "crash", "traceback", "exception", "fail", "không chạy", "sửa lỗi", "treo", "hang"],
        "1. CẤM đoán mò hay vá triệu chứng khi chưa đọc đủ log/stacktrace và tái hiện được lỗi.\n"
        "2. Lần ngược dòng dữ liệu từ điểm lỗi về nguồn gốc; tạo bài test/script tái hiện tối thiểu bằng `ide_run_command` hoặc `run_python`.\n"
        "3. Đặt 1 giả thuyết tại 1 thời điểm, sửa đúng root cause bằng `ide_edit_file`, rồi chạy lại toàn bộ kiểm tra để chứng minh hết lỗi.",
    ),
    _skill(
        "tdd-workflow",
        "Phát triển Hướng Kiểm thử (TDD)",
        "obra/superpowers",
        "superpowers",
        "Chu trình Red -> Green -> Refactor: viết test mô tả hành vi mong đợi trước khi viết code.",
        ["tdd", "unit test", "pytest", "unittest", "test first", "viết test", "kiểm thử tự động", "red green"],
        "1. RED: Viết test thất bại trước cho yêu cầu hoặc bug mới để xác nhận test thực sự bắt được sai sót.\n"
        "2. GREEN: Viết lượng code sạch tối thiểu giúp test đi qua.\n"
        "3. REFACTOR: Dọn trùng lặp, tách helper rõ nghĩa và chạy lại toàn bộ test suite bảo đảm xanh 100%.",
    ),
    _skill(
        "brainstorm-plan",
        "Phân tích & Lập Kế hoạch Chi tiết",
        "obra/superpowers",
        "superpowers",
        "Chốt yêu cầu, cân nhắc trade-off kiến trúc và chia nhỏ thành các bước thực thi kiểm chứng được.",
        ["plan", "kế hoạch", "brainstorm", "thiết kế", "lộ trình", "chia bước", "spec", "ý tưởng", "blueprint"],
        "1. Làm rõ mục tiêu, đầu vào/đầu ra, ràng buộc kỹ thuật và các ca biên dễ vỡ trước khi mở file code.\n"
        "2. Đưa ra phương án đơn giản-mà-đủ-mạnh, chỉ rõ danh sách file cần tạo/sửa và tiêu chí nghiệm thu từng bước.\n"
        "3. Xuất checklist ngắn gọn qua `plan_update` để theo dõi tiến độ minh bạch.",
    ),
    _skill(
        "verification-before-completion",
        "Kiểm chứng Bắt buộc Trước Khi Xong",
        "obra/superpowers",
        "superpowers",
        "Không tuyên bố hoàn tất nếu chưa chạy lệnh kiểm chứng thực tế sau lần sửa cuối cùng.",
        ["verify", "xác minh", "kiểm tra", "chứng minh", "hoàn thành", "done", "nghiệm thu", "check lại", "build"],
        "1. TUYỆT ĐỐI không nói 'đã xong' hoặc 'đã sửa' dựa trên suy đoán hay kết quả chạy trước khi sửa.\n"
        "2. Sau lần chỉnh sửa cuối, chạy trực tiếp `py_compile`/`node --check`/test suite thực tế qua `ide_run_command`.\n"
        "3. Chỉ báo cáo đúng tên lệnh, mã thoát (`exit code`) và kết quả đã quan sát trực tiếp từ output.",
    ),
    # --- ECC (10) ---
    _skill(
        "ecc-core",
        "Chuẩn Kỹ thuật ECC Cốt lõi",
        "affaan-m/ECC",
        "ecc",
        "Kỷ luật phần mềm cấp production: hàm gọn, DRY, bất biến dữ liệu, tách boundary và kiểm lỗi rõ.",
        ["ecc", "chuẩn code", "clean code", "production", "refactor", "best practice", "tối ưu code", "solid", "dry"],
        "1. Giữ hàm nhỏ, đơn nhiệm, lồng nhau nông (early return); không sao chép logic trùng lặp.\n"
        "2. Tách biệt ranh giới dữ liệu ngoài (HTTP, file, user input): luôn validate schema/kích thước/kiểu trước khi xử lý.\n"
        "3. Không tạo wrapper/abstraction thừa cho kịch bản giả định; giữ code đồng bộ với phong cách sẵn có trong repo.",
    ),
    _skill(
        "architect",
        "Kiến trúc Hệ thống & Data Model",
        "affaan-m/ECC",
        "ecc",
        "Thiết kế cấu trúc module, luồng dữ liệu, schema DB/API, hợp đồng giao tiếp và khả năng mở rộng.",
        ["architect", "kiến trúc", "system design", "database", "schema", "api design", "data model", "backend", "microservice"],
        "1. Vẽ rõ ranh giới module, hợp đồng hàm/API và mô hình dữ liệu trước khi code.\n"
        "2. Cân nhắc đồng thời: concurrency/locking, ghi tệp nguyên tử (`atomic replace`), tính toàn vẹn tham chiếu và đường nâng cấp.\n"
        "3. Chọn kiến trúc ít phần chuyển động nhất đáp ứng đủ hiệu năng và bảo mật.",
    ),
    _skill(
        "senior-dev",
        "Kỹ sư Phần mềm Cấp cao",
        "affaan-m/ECC",
        "ecc",
        "Triển khai tính năng hoàn chỉnh trên Python, Node.js, React, Electron, SQL/NoSQL không để stub.",
        ["code", "lập trình", "xây dựng", "viết code", "tính năng", "feature", "python", "node", "react", "javascript", "api"],
        "1. Đọc code liên quan trước khi sửa để khớp naming, cấu trúc và helper sẵn có.\n"
        "2. Viết mã chạy được 100%, không để `TODO`/`pass` giả định, xử lý đúng encoding UTF-8 và lỗi biên.\n"
        "3. Ghi thẳng vào workspace (`ide_write_file`/`ide_edit_file`) và chạy kiểm thử ngay sau khi viết.",
    ),
    _skill(
        "code-reviewer",
        "Thẩm định Mã nguồn (Code Review)",
        "affaan-m/ECC",
        "ecc",
        "Soi bug logic, race condition, rò tài nguyên, lỗ hổng bảo mật và vi phạm tính nhất quán.",
        ["review", "audit", "soi code", "đánh giá code", "code review", "kiểm tra code", "pr review", "diff"],
        "1. Kiểm tra theo thứ tự ưu tiên: Correctness/Edge cases -> Security/SSRF/Injection -> Concurrency/Locks -> Readability.\n"
        "2. Chỉ trích dẫn file, dòng và hành vi thực sự đọc thấy trong mã nguồn; phân loại rõ mức Critical / High / Medium.\n"
        "3. Đề xuất bản sửa cụ thể, gọn, không phá vỡ tương thích ngược.",
    ),
    _skill(
        "security-review",
        "Rà soát Bảo mật & Chống Xâm nhập",
        "affaan-m/ECC",
        "ecc",
        "Kiểm tra OWASP Top 10, SSRF, Path Traversal, XSS, CSRF, Command Injection và rò rỉ bí mật.",
        ["security", "bảo mật", "ssrf", "xss", "sqli", "injection", "traversal", "auth", "token", "secret", "owasp", "lỗ hổng"],
        "1. Kiểm tra mọi đầu vào URL (chặn private/loopback/link-local IP, kiểm tra lại sau redirect, khóa scheme/host).\n"
        "2. Kiểm tra mọi đường dẫn tệp (`jail` vào thư mục gốc, chặn `..`, symlink escape, kiểm soát dung lượng upload/download).\n"
        "3. Cấm `eval`/shell string interpolation với dữ liệu người dùng, cấm lộ secret/key vào log hay client HTML.",
    ),
    _skill(
        "qa-tester",
        "Kỹ sư QA & Kiểm thử Hồi quy",
        "affaan-m/ECC",
        "ecc",
        "Thiết kế test case biên, dữ liệu độc hại, kiểm thử E2E và phát hiện hồi quy (regression).",
        ["qa", "test", "kiểm thử", "e2e", "regression", "edge case", "kiểm tra lại", "test case", "assert"],
        "1. Liệt kê đủ happy path, boundary (rỗng, max length, Unicode tiếng Việt, số âm/0) và negative/security path.\n"
        "2. Cô lập môi trường test (temp dir / mock upstream), KHÔNG phá dữ liệu người dùng thật.\n"
        "3. Xác nhận 100% assertion chặt chẽ, không nới lỏng điều kiện để cho qua.",
    ),
    _skill(
        "automation-engineer",
        "Tự động hóa Web & Trình duyệt",
        "affaan-m/ECC",
        "ecc",
        "Điều khiển Chromium Set-of-Mark, đa tab, điền form, chờ động, trích xuất bảng/link và xuất PDF.",
        ["browser", "trình duyệt", "playwright", "scrape", "crawl", "tự động hóa", "click", "form", "web automation", "pdf"],
        "1. Mở trang công khai bằng `browser_open`, quan sát chỉ số Set-of-Mark `[index]` và log mạng trả về.\n"
        "2. Dùng `browser_wait` theo selector/text ổn định thay vì đoán thời gian; ưu tiên `[index]` khi `browser_click` / `browser_type`.\n"
        "3. Dùng `browser_extract` (`markdown`/`tables`/`links`) lấy dữ liệu sạch và `browser_save_pdf` khi cần xuất tài liệu.",
    ),
    _skill(
        "risk-first",
        "Lập trình Risk-First (Lát cắt Dọc)",
        "affaan-m/ECC",
        "ecc",
        "Kiểm chứng mảnh ghép rủi ro cao nhất trước bằng vertical slice chạy được ngay.",
        ["risk", "prototype", "poc", "vertical slice", "rủi ro", "thử nghiệm", "tích hợp khó", "mvp"],
        "1. Xác định điểm dễ chết nhất (upstream API, auth, concurrency, parser, WebGL) và dựng lát cắt dọc chạy thật đầu tiên.\n"
        "2. Kiểm chứng giả định trên dữ liệu thật sớm trước khi mở rộng giao diện hay tính năng phụ.\n"
        "3. Khi điểm rủi ro chạy thông, mới khóa hợp đồng và mở rộng các module xung quanh.",
    ),
    _skill(
        "source-driven",
        "Xác minh Tài liệu & Mã nguồn Gốc",
        "affaan-m/ECC",
        "ecc",
        "Tra cứu đúng chữ ký hàm/API từ mã nguồn hoặc tài liệu chính thức, tuyệt đối không bịa API.",
        ["docs", "tài liệu", "sdk", "library", "thư viện", "api reference", "version", "verify api", "xác minh nguồn"],
        "1. Trước khi gọi hàm/SDK bên thứ ba hoặc module nội bộ, đọc định nghĩa thực tế hoặc tra tài liệu qua `web_search`/`fetch_webpage`.\n"
        "2. Đối chiếu chính xác tên hàm, tham số, kiểu trả về và phiên bản runtime (vd: Python 3.9 vs 3.12).\n"
        "3. Ghi rõ nguồn đã kiểm chứng; không suy đoán cờ CLI hay thuộc tính chưa từng quan sát.",
    ),
    _skill(
        "trace-log",
        "Log Truy vết & Chẩn đoán Đa luồng",
        "affaan-m/ECC",
        "ecc",
        "Gắn correlation ID, đo thời gian từng chặng và tóm tắt ngữ cảnh cho tác vụ song song/async.",
        ["log", "trace", "logging", "async", "song song", "worker", "queue", "monitor", "latency", "chẩn đoán"],
        "1. Mọi luồng nhiều bước/đa luồng cần ID truy vết ngắn (`session_id`, `call_id`, `round`) và thời lượng ms.\n"
        "2. Log thông tin hành động có ích (trạng thái, lỗi gốc, bước đang chạy), tuyệt đối che/bỏ mật khẩu, cookie, API key.\n"
        "3. Phân tách rõ lỗi mạng upstream vs lỗi đầu vào người dùng vs lỗi nội bộ.",
    ),
    # --- Agentic: Anthropic / Codex / Awesome (10) ---
    _skill(
        "hallmark-ui",
        "Thẩm mỹ Web Cao cấp (Anti-AI-Slop)",
        "anthropics/skills",
        "agentic",
        "Thiết kế giao diện sắc sảo có chủ đích, bỏ card sáo rỗng/gradient tím generic, giữ tỷ lệ cân bằng.",
        ["ui", "ux", "thẩm mỹ", "đẹp", "sang", "hallmark", "vantage", "design system", "polishing", "dashboard"],
        "1. Tránh rập khuôn AI slop: không lạm dụng gradient tím-hồng neon, bóng đổ dày, hoặc hàng chục thẻ KPI giống hệt nhau.\n"
        "2. Dùng bảng màu có kỷ luật (1 nền chính, 1 màu chữ chính/phụ, 1 màu nhấn sắc bén), con số dùng `tabular-nums`.\n"
        "3. Đảm bảo tương phản dễ đọc ở cả Dark lẫn Light, khoảng thở hào phóng và kiểm tra ảnh chụp ở desktop + mobile.",
    ),
    _skill(
        "document-master",
        "Xử lý Tài liệu PDF / DOCX / XLSX",
        "anthropics/skills",
        "agentic",
        "Trích xuất, phân tích và tạo lập tài liệu văn phòng chuẩn xác qua `ws_read_document` & Python.",
        ["pdf", "docx", "xlsx", "excel", "word", "csv", "tài liệu", "hợp đồng", "bảng tính", "báo cáo file"],
        "1. Đọc tài liệu trong workspace bằng `ws_read_document` trước để lấy cấu trúc Markdown sạch.\n"
        "2. Khi xử lý số liệu bảng/Excel/CSV hoặc tạo báo cáo PDF/XLSX mới, viết script Python chuẩn (`csv`, `openpyxl`, `reportlab`) và kiểm tra file xuất ra.\n"
        "3. Luôn gọi `ws_send_file(path, caption)` gửi thẻ tải xuống ngay cho người dùng khi hoàn tất tệp đầu ra.",
    ),
    _skill(
        "canvas-game-2d",
        "Game 2D & Đồ họa HTML5 Canvas",
        "ComposioHQ/awesome-claude-skills",
        "agentic",
        "Dựng game Canvas 2D mượt 60 FPS: game loop delta-time, vật lý va chạm, HUD, hiệu ứng & âm thanh WebAudio.",
        ["game", "canvas", "2d", "trò chơi", "animation", "hoạt hình", "webgl", "sprite", "physics", "rpg", "arcade"],
        "1. Dùng `requestAnimationFrame` với `dt` giới hạn (`min(dt, 0.05)`) để game không nhảy cóc khi đổi tab.\n"
        "2. Tách rõ state (`title`, `playing`, `paused`, `gameover`), hỗ trợ cả bàn phím lẫn chuột/chạm và resize `devicePixelRatio` sắc nét.\n"
        "3. Thêm game feel: screen shake nhẹ, particle burst, hit flash, điểm số rõ ràng và ghi trực tiếp vào workspace `index.html` để chạy Canvas ngay.",
    ),
    _skill(
        "data-analyst",
        "Phân tích Dữ liệu & Trực quan hóa",
        "openai/skills",
        "agentic",
        "Làm sạch dữ liệu, thống kê chính xác bằng Python (`run_python`) và xuất biểu đồ SVG/PNG sắc nét.",
        ["data", "dữ liệu", "phân tích", "thống kê", "chart", "biểu đồ", "matplotlib", "pandas", "csv", "json", "tính toán"],
        "1. Tuyệt đối không tính nhẩm: mọi tổng, trung bình, tăng trưởng %, hồi quy đều chạy bằng `run_python` hoặc `ide_run_command`.\n"
        "2. Kiểm tra giá trị thiếu (`null`/`NaN`), ngoại lệ (outlier) và đơn vị đo trước khi kết luận.\n"
        "3. Khi vẽ biểu đồ bằng Python, lưu ảnh PNG/SVG sạch vào workspace (không lộ cache) và đính kèm qua `ws_send_file`.",
    ),
    _skill(
        "devops-builder",
        "Đóng gói, Triển khai & Hạ tầng",
        "affaan-m/ECC",
        "agentic",
        "Xây dựng Dockerfile, script deploy, CI/CD, đóng gói ZIP/installer và cấu hình Cloudflare/Server.",
        ["deploy", "docker", "ci", "cd", "build", "đóng gói", "triển khai", "server", "nginx", "cloudflare", "wrangler", "systemd"],
        "1. Viết script build/deploy idempotent, thoát ngay khi lỗi và không ghi đè dữ liệu/secret đang chạy.\n"
        "2. Không lưu API key hay mật khẩu trong repo/Dockerfile; truyền qua biến môi trường hoặc secret store.\n"
        "3. Kiểm tra healthcheck, port, phân quyền và nén bản phát hành bằng `ws_compress` nếu cần bàn giao.",
    ),
    _skill(
        "reverse-engineering",
        "Dịch ngược & Phân tích Nhị phân/Bundle",
        "ComposioHQ/awesome-claude-skills",
        "agentic",
        "Phân tích cấu trúc PE/ELF, JS bundle, giao thức mạng và xác minh bằng chứng thực tế trước khi kết luận.",
        ["reverse", "dịch ngược", "decompile", "binary", "assembly", "apk", "obfuscated", "protocol", "unpack", "ghidra", "ida"],
        "1. Làm việc dựa trên bằng chứng đo được từ file/binary/bundle thực tế; mọi offset, struct hay chữ ký hàm chưa xác minh phải ghi rõ `unknown`.\n"
        "2. Lần theo chuỗi chuỗi văn bản (strings), imports, bảng hàm ảo và luồng giải mã trước khi phỏng đoán logic.\n"
        "3. Phân biệt rõ: dữ liệu quan sát được vs suy luận kỹ thuật.",
    ),
    _skill(
        "prompt-optimizer",
        "Tối ưu Prompt & Cấu trúc Agent",
        "openai/skills",
        "agentic",
        "Thiết kế system prompt ngắn gọn, ít token rác, ràng buộc định dạng đầu ra và chuỗi tool chuẩn xác.",
        ["prompt", "system prompt", "few-shot", "agent", "llm", "qwen", "ollama", "token", "structured output"],
        "1. Đặt vai trò, ràng buộc cứng và định dạng đầu ra ngay đầu prompt bằng câu mệnh lệnh cụ thể.\n"
        "2. Cắt bỏ lời rào đón dài dòng; thay hướng dẫn mơ hồ bằng 1-2 ví dụ ngắn hoặc tiêu chí kiểm tra rõ ràng.\n"
        "3. Nếu cần LLM trả JSON ổn định, định nghĩa schema tối giản và quy định xử lý ca biên.",
    ),
    _skill(
        "technical-writer",
        "Biên tập Tài liệu Kỹ thuật",
        "anthropics/skills",
        "agentic",
        "Viết README, API docs, hướng dẫn vận hành và báo cáo kỹ thuật súc tích, dễ tra cứu.",
        ["readme", "documentation", "viết tài liệu", "hướng dẫn", "manual", "changelog", "spec", "bài viết kỹ thuật"],
        "1. Mở đầu bằng kết quả/tổng quan trong 2-3 câu, sau đó mới đi vào kiến trúc, tham số và ví dụ chạy được.\n"
        "2. Chỉ nêu tên file, lệnh CLI, endpoint và tham số đã kiểm chứng chính xác.\n"
        "3. Dùng bảng cho thông số đối chiếu ngắn và code block kèm ngôn ngữ rõ ràng.",
    ),
    _skill(
        "web-perf",
        "Tối ưu Hiệu năng Web & Rendering",
        "google-gemini/gemini-skills",
        "agentic",
        "Giảm thời gian tải trang, tối ưu Core Web Vitals (LCP/INP/CLS), GPU/WebGL và bộ nhớ trình duyệt.",
        ["perf", "performance", "tối ưu", "chậm", "lag", "fps", "lcp", "cls", "inp", "memory leak", "bundle size"],
        "1. Đo trước khi sửa: xác định bottleneck nằm ở mạng, parse JS, reflow/layout thrashing hay GPU draw calls.\n"
        "2. Chỉ animate `transform` và `opacity`; tránh đọc `getBoundingClientRect` xen kẽ ghi style trong vòng lặp.\n"
        "3. Hủy timer/RAF/listener/WebGL buffer khi dọn component, giới hạn kích thước ảnh và tải trì hoãn tài nguyên nặng.",
    ),
    _skill(
        "autonomous-goal",
        "Thực thi Mục tiêu Tự chủ (/goal)",
        "ComposioHQ/awesome-claude-skills",
        "agentic",
        "Điều phối chuỗi đa bước tới đích cuối cùng: tự lập kế hoạch, thực thi, tự sửa lỗi và nghiệm thu.",
        ["goal", "tự chủ", "autonomous", "end to end", "từ a đến z", "tự làm hết", "multi-step", "hoàn thiện toàn bộ"],
        "1. Chốt ngay tiêu chí hoàn thành cụ thể ở bước 1 qua `plan_update` và ghim ràng buộc cốt lõi qua `session_pin_fact`.\n"
        "2. Lặp chu trình Thực thi -> Chạy kiểm chứng -> Tự sửa ngay nếu fail cho tới khi mọi tiêu chí xanh hoặc chạm giới hạn vòng.\n"
        "3. Không dừng giữa chừng để hỏi việc hiển nhiên; chỉ bàn giao khi đã chạy kiểm thử tổng thể cuối cùng.",
    ),
    # --- Business, CEO, Marketing, Sales, Office, Finance, HR, PM, Slides (8) ---
    _skill(
        "ceo-strategy",
        "Chiến lược CEO & Điều hành Doanh nghiệp",
        "luuvan-ai/executive-suite",
        "business",
        "Hoạch định OKR, phân tích SWOT/Porter, P&L cấp điều hành và bản ghi nhớ ra quyết định (Executive Memo).",
        ["ceo", "chiến lược", "okr", "swot", "ban giám đốc", "kinh doanh", "p&l", "kế hoạch năm", "executive", "kpi"],
        "1. Luôn mở đầu bằng Executive Summary (mục tiêu, tác động tài chính, quyết định đề xuất trong 3-5 gạch đầu dòng).\n"
        "2. Đặt giả định số liệu rõ ràng trước khi tính biên lợi nhuận, burn rate, runway hay payback CAC/LTV; dùng `run_python` kiểm chứng phép tính.\n"
        "3. Khi người dùng cần văn bản trình ký hoặc bảng tính điều hành, xuất thẳng `.docx`/`.pdf` qua `office_create_docx`/`office_create_pdf` hoặc `.xlsx` qua `office_create_xlsx`.",
    ),
    _skill(
        "marketing-growth",
        "Marketing Tăng trưởng & Phễu Chuyển đổi",
        "luuvan-ai/executive-suite",
        "business",
        "Thiết kế phễu AIDA/PAS, kịch bản TikTok/Facebook Ads, SEO content calendar và tối ưu CAC/ROAS.",
        ["marketing", "quảng cáo", "ads", "content", "tiktok", "facebook", "seo", "usp", "funnel", "roas", "thương hiệu", "chiến dịch"],
        "1. Xác định rõ ICP (khách hàng mục tiêu), điểm đau, USP khác biệt và hành động chuyển đổi (CTA) trước khi viết nội dung.\n"
        "2. Với kịch bản video/ads ngắn, viết Hook 3 giây đầu + Body (PAS/AIDA) + Proof + CTA cụ thể kèm biến thể A/B.\n"
        "3. Với kế hoạch kênh 30 ngày, xuất bảng lịch đăng & KPI ước lượng (CPL, CTR, ROAS) sạch ra Excel/Markdown.",
    ),
    _skill(
        "sales-copywriter",
        "Chốt đơn B2B/B2C & Copywriting Chuyển đổi",
        "luuvan-ai/executive-suite",
        "business",
        "Viết chào giá (Proposal), email B2B, trang bán hàng (Landing copy) và kịch bản xử lý từ chối.",
        ["sales", "bán hàng", "copywriting", "chốt đơn", "landing copy", "email bán hàng", "proposal", "chào giá", "báo giá"],
        "1. Đánh thẳng vào lợi ích kinh tế / thời gian tiết kiệm được thay vì liệt kê tính năng khô khan.\n"
        "2. Kèm bảng phản hồi các câu từ chối phổ biến (giá cao, chưa cần gấp, cần hỏi sếp) và phương án neo giá 3 gói.\n"
        "3. Khi lập Proposal chính thức, tạo file Word/PDF hoàn chỉnh bằng `office_create_docx` / `office_create_pdf`.",
    ),
    _skill(
        "office-admin",
        "Hành chính Văn phòng & Soạn thảo Chuẩn mực",
        "luuvan-ai/office-suite",
        "office",
        "Soạn công văn, tờ trình, biên bản họp, hợp đồng mẫu và chuẩn hóa tài liệu Word/PDF tiếng Việt.",
        ["văn phòng", "công văn", "biên bản", "hợp đồng", "word", "docx", "pdf", "báo cáo hành chính", "tờ trình", "thông báo"],
        "1. Sử dụng văn phong hành chính - doanh nghiệp Việt Nam chuẩn mực, đánh số mục rõ ràng (I, II, 1, 2) và có bảng phân công/mốc thời gian.\n"
        "2. Khi người dùng yêu cầu tạo file tải về, gọi trực tiếp `office_create_docx` hoặc `office_create_pdf` (hỗ trợ Unicode tiếng Việt đầy đủ) thay vì chỉ dán text.\n"
        "3. Nếu có tệp đầu vào `.pdf`/`.docx`, dùng `ws_read_document` đọc nguyên văn trước khi tổng hợp.",
    ),
    _skill(
        "finance-excel",
        "Tài chính Kế toán & Mô hình Excel Động",
        "luuvan-ai/office-suite",
        "office",
        "Lập bảng dòng tiền, ngân sách, bảng lương, điểm hòa vốn (BEP) dùng công thức Excel động (=SUM, =IF...).",
        ["excel", "xlsx", "tài chính", "dòng tiền", "ngân sách", "bảng lương", "hòa vốn", "bep", "doanh thu", "chi phí", "lợi nhuận"],
        "1. TUYỆT ĐỐI không gõ cứng con số tổng cộng trong Excel — mọi ô tổng, trung bình, tỷ suất phải dùng công thức Excel bắt đầu bằng `=` (vd `=SUM(B2:B13)`).\n"
        "2. Dùng `office_create_xlsx` với nhiều sheet tách bạch (TongQuan, DoanhThu, ChiPhi) và dùng `data_analyze_file` soi dữ liệu đầu vào trước.\n"
        "3. Chạy `run_python` đối chiếu lại tổng cộng để bảo đảm không sai số học.",
    ),
    _skill(
        "hr-people-ops",
        "Nhân sự, Tuyển dụng & KPI Đội ngũ",
        "luuvan-ai/executive-suite",
        "business",
        "Soạn JD thu hút ứng viên, bộ câu hỏi phỏng vấn theo năng lực, lộ trình Onboarding 30-60-90 và khung KPI.",
        ["hr", "nhân sự", "tuyển dụng", "jd", "phỏng vấn", "onboarding", "kpi nhân viên", "đánh giá nhân sự", "mô tả công việc"],
        "1. Mỗi JD cần nêu rõ sứ mệnh vị trí, 5-7 đầu việc đo lường được, tiêu chí bắt buộc vs điểm cộng và lộ trình phát triển.\n"
        "2. Kèm bảng rubric chấm điểm phỏng vấn (thang 1-5) theo tình huống thực tế (STAR) thay vì câu hỏi lý thuyết chung chung.",
    ),
    _skill(
        "product-manager",
        "Quản trị Sản phẩm (PRD, Roadmap & RICE)",
        "luuvan-ai/executive-suite",
        "business",
        "Viết tài liệu đặc tả sản phẩm PRD, User Story + Acceptance Criteria và ma trận ưu tiên RICE.",
        ["prd", "product", "roadmap", "user story", "rice", "tính năng sản phẩm", "sản phẩm", "backlog", "mvp"],
        "1. Mỗi PRD gồm: Bài toán người dùng, Mục tiêu đo lường (North Star / Guardrails), Phạm vi In/Out rõ ràng, Luồng người dùng và Tiêu chí nghiệm thu Given/When/Then.\n"
        "2. Dùng bảng chấm điểm RICE (Reach x Impact x Confidence / Effort) để lý giải thứ tự ưu tiên.",
    ),
    _skill(
        "presentation-designer",
        "Thiết kế Slide & Pitch Deck 16:9",
        "luuvan-ai/office-suite",
        "office",
        "Dựng bộ slide thuyết trình tương tác Canvas 16:9 (và PowerPoint .pptx), súc tích số liệu nổi bật.",
        ["slide", "slides", "thuyết trình", "pitch deck", "powerpoint", "pptx", "deck", "gọi vốn"],
        "1. Mỗi slide CHỈ giữ 1 thông điệp chính, 3-5 gạch đầu dòng ngắn gọn và tối đa 1 con số/chỉ số nổi bật (`stat`).\n"
        "2. Gọi `office_create_slides` tạo trực tiếp deck `.html` 16:9 xem được ngay trên Studio Canvas (hoặc kèm `also_pptx=True` xuất `.pptx` khi người dùng cần).",
    ),
]

BUILTIN_BY_SLUG: dict[str, dict] = {s["slug"]: s for s in BUILTIN_SKILLS}


SLASH_COMMANDS: list[dict] = [
    {
        "command": "/plan",
        "title": "Lập kế hoạch & Kiến trúc",
        "description": "Phân tích yêu cầu, thiết kế kiến trúc và lập checklist đa bước trước khi code.",
        "skills": ["brainstorm-plan", "architect", "risk-first"],
        "auto_tools": ["cowork_dot", "ide_workspace"],
        "think_override": True,
        "max_rounds": None,
    },
    {
        "command": "/code",
        "title": "Lập trình chuẩn Production",
        "description": "Viết mã trực tiếp vào workspace theo TDD và tự chạy kiểm thử xác minh.",
        "skills": ["senior-dev", "tdd-workflow", "verification-before-completion"],
        "auto_tools": ["ide_workspace", "run_python", "cowork_dot"],
        "think_override": None,
        "max_rounds": 16,
    },
    {
        "command": "/goal",
        "title": "Mục tiêu Tự chủ (20 vòng)",
        "description": "Chạy chuỗi đa bước tối đa 20 lượt tool tự sửa lỗi cho tới khi hoàn thành mục tiêu.",
        "skills": ["autonomous-goal", "brainstorm-plan", "verification-before-completion"],
        "auto_tools": ["ide_workspace", "web_search", "run_python", "cowork_dot"],
        "think_override": True,
        "max_rounds": 20,
    },
    {
        "command": "/debug",
        "title": "Điều tra Lỗi Tận gốc",
        "description": "Truy tìm nguyên nhân gốc bằng Systematic Debugging & Trace Log trước khi vá.",
        "skills": ["systematic-debugging", "trace-log", "verification-before-completion"],
        "auto_tools": ["ide_workspace", "run_python", "cowork_dot"],
        "think_override": True,
        "max_rounds": 16,
    },
    {
        "command": "/review",
        "title": "Thẩm định Code & Bảo mật",
        "description": "Kiểm tra bug logic, lỗ hổng OWASP/SSRF, lộ key và test hồi quy.",
        "skills": ["code-reviewer", "security-review", "qa-tester"],
        "auto_tools": ["ide_workspace", "cowork_dot"],
        "think_override": True,
        "max_rounds": None,
    },
    {
        "command": "/ecc",
        "title": "Everything Claude Code (ECC)",
        "description": "Kích hoạt bộ kỹ năng ECC: kiến trúc, clean code, bảo mật và kiểm thử.",
        "skills": ["ecc-core", "architect", "senior-dev", "code-reviewer", "security-review"],
        "auto_tools": ["ide_workspace", "run_python", "cowork_dot"],
        "think_override": True,
        "max_rounds": 16,
    },
    {
        "command": "/superpowers",
        "title": "Obra Superpowers Workflow",
        "description": "Quy trình Brainstorm -> TDD -> Systematic Debugging -> Verification.",
        "skills": ["brainstorm-plan", "tdd-workflow", "systematic-debugging", "verification-before-completion"],
        "auto_tools": ["ide_workspace", "run_python", "cowork_dot"],
        "think_override": True,
        "max_rounds": 16,
    },
    {
        "command": "/ui",
        "title": "Thiết kế UI Cao cấp",
        "description": "Dựng giao diện chuẩn token, chống AI slop, responsive và tối ưu rendering.",
        "skills": ["hallmark-ui", "frontend-design", "web-perf"],
        "auto_tools": ["ide_workspace", "cowork_dot"],
        "think_override": None,
        "max_rounds": None,
    },
    {
        "command": "/research",
        "title": "Nghiên cứu Sâu Đa nguồn",
        "description": "Tìm kiếm web đa truy vấn, đọc trang gốc và tổng hợp báo cáo có trích dẫn.",
        "skills": ["deep-research", "source-driven"],
        "auto_tools": ["web_search", "cowork_dot"],
        "think_override": True,
        "max_rounds": 16,
    },
    {
        "command": "/browser",
        "title": "Tự động hóa Trình duyệt",
        "description": "Điều khiển Chromium Set-of-Mark [index], đa tab, trích xuất dữ liệu và xuất PDF.",
        "skills": ["automation-engineer", "trace-log"],
        "auto_tools": ["browser_auto", "ide_workspace", "cowork_dot"],
        "think_override": None,
        "max_rounds": 16,
    },
    {
        "command": "/doc",
        "title": "Xử lý & Soạn Tài liệu",
        "description": "Đọc PDF/DOCX/XLSX/CSV, phân tích số liệu và biên tập tài liệu kỹ thuật.",
        "skills": ["document-master", "technical-writer", "data-analyst"],
        "auto_tools": ["ide_workspace", "run_python", "cowork_dot"],
        "think_override": None,
        "max_rounds": None,
    },
    {
        "command": "/harness",
        "title": "Harness² Tự Tối Ưu Đệ Quy",
        "description": "Chạy quy trình Propose-Probe-Compose + chọn ẩn danh Alpha/Beta và lưu bài học vào Experience Library.",
        "skills": ["autonomous-goal", "tdd-workflow", "verification-before-completion"],
        "auto_tools": ["ide_workspace", "web_search", "run_python", "cowork_dot"],
        "think_override": True,
        "max_rounds": 8,
    },
    {
        "command": "/reflect",
        "title": "Rút Kinh Nghiệm Experience Library",
        "description": "Phản chiếu cuộc hội thoại vừa qua để rút tối đa 1 bài học có bằng chứng (hoặc NO_ENTRY).",
        "skills": [],
        "auto_tools": [],
        "think_override": False,
        "max_rounds": None,
    },
    {
        "command": "/compact",
        "title": "Nén Ngữ cảnh Không Mất Dữ liệu",
        "description": "Tóm tắt các lượt hội thoại giữa, bảo toàn mục tiêu gốc, tệp đã chạm và sự thật đã ghim.",
        "skills": [],
        "auto_tools": [],
        "think_override": None,
        "max_rounds": None,
    },
    {
        "command": "/remember",
        "title": "Ghim Ràng buộc vào Phiên",
        "description": "Ghim vĩnh viễn quy tắc, quyết định hoặc sở thích vào sổ tay bộ nhớ phiên hiện tại.",
        "skills": ["workspace-conductor"],
        "auto_tools": ["cowork_dot"],
        "think_override": False,
        "max_rounds": None,
    },
    {
        "command": "/skills",
        "title": "Kho Kỹ năng & Bộ nhớ Phiên",
        "description": "Mở bảng quản lý 28+ kỹ năng, nhập SKILL.md từ GitHub và xem bộ nhớ phiên.",
        "skills": [],
        "auto_tools": ["cowork_dot"],
        "think_override": None,
        "max_rounds": None,
    },
    {
        "command": "/clear",
        "title": "Tạo Cuộc Trò chuyện Mới",
        "description": "Làm mới khung chat và khởi tạo phiên hội thoại sạch.",
        "skills": [],
        "auto_tools": [],
        "think_override": None,
        "max_rounds": None,
    },
    {
        "command": "/ceo",
        "title": "Cố vấn Điều hành & Chiến lược CEO",
        "description": "Kích hoạt bộ kỹ năng chiến lược CEO, P&L, OKR và xuất báo cáo Word/Excel.",
        "skills": ["ceo-strategy", "finance-excel", "product-manager"],
        "auto_tools": ["office_suite", "run_python", "web_search", "cowork_dot"],
        "think_override": True,
        "max_rounds": None,
    },
    {
        "command": "/marketing",
        "title": "Chiến lược Marketing & Tăng trưởng",
        "description": "Xây chiến dịch đa kênh, phễu chuyển đổi, nội dung Ads và đo lường ROAS.",
        "skills": ["marketing-growth", "sales-copywriter"],
        "auto_tools": ["web_search", "office_suite", "cowork_dot"],
        "think_override": None,
        "max_rounds": None,
    },
    {
        "command": "/copy",
        "title": "Copywriting Chốt đơn & Proposal",
        "description": "Viết thư chào giá, trang bán hàng, email B2B và xuất đề xuất Word/PDF.",
        "skills": ["sales-copywriter", "marketing-growth"],
        "auto_tools": ["office_suite", "cowork_dot"],
        "think_override": None,
        "max_rounds": None,
    },
    {
        "command": "/office",
        "title": "Trợ lý Văn phòng & Xuất DOCX/PDF",
        "description": "Soạn công văn, biên bản, báo cáo hành chính và xuất tệp Word/PDF tải ngay.",
        "skills": ["office-admin", "technical-writer"],
        "auto_tools": ["office_suite", "ide_workspace", "cowork_dot"],
        "think_override": None,
        "max_rounds": None,
    },
    {
        "command": "/excel",
        "title": "Mô hình Tài chính & Excel Động",
        "description": "Lập bảng tính Excel đa sheet với công thức =SUM/=IF và phân tích CSV/XLSX.",
        "skills": ["finance-excel", "data-analyst"],
        "auto_tools": ["office_suite", "run_python", "cowork_dot"],
        "think_override": True,
        "max_rounds": None,
    },
    {
        "command": "/slides",
        "title": "Thiết kế Pitch Deck & Slide 16:9",
        "description": "Tạo bộ slide trình chiếu tương tác 16:9 xem ngay trên Canvas và xuất PowerPoint.",
        "skills": ["presentation-designer", "ceo-strategy"],
        "auto_tools": ["office_suite", "ide_workspace", "cowork_dot"],
        "think_override": None,
        "max_rounds": None,
    },
    {
        "command": "/swarm",
        "title": "Đa Agent Hợp tác (3 Chuyên gia)",
        "description": "Kích hoạt hội đồng 3 Agent phối hợp song song, phản biện chéo và tổng hợp chuẩn xác.",
        "skills": ["brainstorm-plan", "verification-before-completion"],
        "auto_tools": ["ide_workspace", "office_suite", "web_search", "run_python", "cowork_dot"],
        "think_override": True,
        "max_rounds": 12,
        "agent_mode_override": "multi_3",
    },
]

_SLASH_BY_CMD: dict[str, dict] = {item["command"]: item for item in SLASH_COMMANDS}


def _state_path() -> Path:
    return dot_engine.get_data_dir() / "skills_state.json"


def _custom_skills_dir() -> Path:
    d = dot_engine.get_data_dir() / "custom_skills"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_modes_locked() -> dict[str, str]:
    raw = _read_json(_state_path(), {})
    modes_raw = raw.get("modes") if isinstance(raw, dict) and isinstance(raw.get("modes"), dict) else raw
    if not isinstance(modes_raw, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in modes_raw.items():
        slug = str(k or "").strip()
        mode = str(v or "").strip().lower()
        if slug and mode in VALID_MODES and mode != "auto":
            out[slug] = mode
    return out


def _load_custom_skills_locked() -> list[dict]:
    cdir = _custom_skills_dir()
    items: list[dict] = []
    for p in sorted(cdir.glob("*.json")):
        data = _read_json(p, None)
        if not isinstance(data, dict):
            continue
        slug = str(data.get("slug") or p.stem).strip()
        if not SLUG_RE.match(slug) or slug in BUILTIN_BY_SLUG:
            continue
        trigs = data.get("triggers") if isinstance(data.get("triggers"), list) else []
        items.append({
            "slug": slug,
            "name": str(data.get("name") or slug)[:100],
            "source": str(data.get("source") or "github-custom")[:240],
            "category": "custom",
            "summary": str(data.get("summary") or "")[:280],
            "triggers": [str(t).strip() for t in trigs if str(t).strip()][:24],
            "instructions": str(data.get("instructions") or "")[:8000],
            "builtin": False,
        })
    return items


def list_skills() -> list[dict]:
    """Return all built-in (36) and custom skills enriched with persisted mode."""
    with _STORE_LOCK:
        modes = _load_modes_locked()
        customs = _load_custom_skills_locked()
    out: list[dict] = []
    for s in BUILTIN_SKILLS:
        copy = dict(s)
        copy["triggers"] = list(s["triggers"])
        copy["mode"] = modes.get(s["slug"], "auto")
        copy["builtin"] = True
        out.append(copy)
    for c in customs:
        copy = dict(c)
        copy["triggers"] = list(c["triggers"])
        copy["mode"] = modes.get(c["slug"], "auto")
        copy["builtin"] = False
        out.append(copy)
    return out


def get_skill_playbook(slug: str) -> dict | None:
    """Return the full skill playbook dict by slug, or None if not found."""
    clean = str(slug or "").strip().lower()
    if not clean:
        return None
    for sk in list_skills():
        if sk["slug"].lower() == clean:
            return sk
    return None


def set_skill_mode(slug: str, mode: str) -> dict:
    """Persist skill mode override ('auto' | 'pinned' | 'off') atomically."""
    clean_slug = str(slug or "").strip()
    clean_mode = str(mode or "").strip().lower()
    if clean_mode not in VALID_MODES:
        return {"ok": False, "error": f"Chế độ kỹ năng không hợp lệ: {mode} (chỉ nhận auto, pinned, off)."}
    with _STORE_LOCK:
        custom_slugs = {c["slug"] for c in _load_custom_skills_locked()}
        if clean_slug not in BUILTIN_BY_SLUG and clean_slug not in custom_slugs:
            return {"ok": False, "error": f"Không tìm thấy kỹ năng '{clean_slug}'."}
        modes = _load_modes_locked()
        if clean_mode == "auto":
            modes.pop(clean_slug, None)
        else:
            modes[clean_slug] = clean_mode
        _write_json_atomic(_state_path(), {"modes": modes, "updated_at": _utc_iso()})
    updated = get_skill_playbook(clean_slug)
    return {"ok": True, "slug": clean_slug, "mode": clean_mode, "skill": updated}


def parse_slash_command(user_text: str) -> dict:
    """Parse leading slash command from user input -> {command, clean_text, meta}."""
    raw = str(user_text or "")
    stripped = raw.lstrip()
    if not stripped.startswith("/"):
        return {"command": None, "clean_text": raw.strip(), "meta": None}
    parts = stripped.split(None, 1)
    cmd_token = parts[0].lower()
    meta = _SLASH_BY_CMD.get(cmd_token)
    if meta is None:
        return {"command": None, "clean_text": raw.strip(), "meta": None}
    rest = parts[1].strip() if len(parts) > 1 else ""
    meta_copy = {
        "command": meta["command"],
        "title": meta["title"],
        "description": meta["description"],
        "skills": list(meta["skills"]),
        "auto_tools": list(meta["auto_tools"]),
        "think_override": meta["think_override"],
        "max_rounds": meta["max_rounds"],
        "agent_mode_override": meta.get("agent_mode_override"),
    }
    return {"command": meta["command"], "clean_text": rest, "meta": meta_copy}


def _score_skill(skill: dict, raw_low: str, folded_low: str, raw_tokens: set[str], folded_tokens: set[str]) -> int:
    score = 0
    for trig in skill.get("triggers") or []:
        t_raw = str(trig or "").strip().lower()
        t_fold = _strip_accents(t_raw)
        if not t_raw:
            continue
        is_phrase = (" " in t_raw) or ("-" in t_raw and len(t_raw) > 5)
        matched = False
        if is_phrase:
            if t_raw in raw_low or (t_fold and t_fold in folded_low):
                matched = True
                score += 14
        else:
            if len(t_fold) <= 4:
                if t_raw in raw_tokens or t_fold in folded_tokens:
                    matched = True
                    score += 10
            else:
                if re.search(rf"(?<!\w){re.escape(t_raw)}(?!\w)", raw_low) or (
                    t_fold and re.search(rf"(?<!\w){re.escape(t_fold)}(?!\w)", folded_low)
                ):
                    matched = True
                    score += 10
        if matched and t_raw == skill["slug"]:
            score += 4

    slug_parts = [p for p in skill["slug"].split("-") if len(p) >= 3]
    for sp in slug_parts:
        if sp in raw_tokens or sp in folded_tokens:
            score += 5

    summary_tokens = set(_WORD_RE.findall(_strip_accents(skill.get("summary") or "")))
    overlap = {w for w in folded_tokens if len(w) >= 4 and w in summary_tokens}
    score += min(6, len(overlap) * 2)
    return score


def build_compact_skill_index(skills: list[dict] | None = None) -> str:
    """Build compact progressive-disclosure skill directory excluding 'off' skills."""
    items = skills if skills is not None else list_skills()
    lines: list[str] = []
    for sk in items:
        if sk.get("mode") == "off":
            continue
        tag = f"{sk.get('category', 'agentic')}{'|pinned' if sk.get('mode') == 'pinned' else ''}"
        lines.append(f"- `{sk['slug']}` [{tag}]: {sk['summary']}")
    return "\n".join(lines)


def route_skills(
    user_text: str,
    slash_meta: dict | None = None,
    max_auto: int = 3,
    include_pinned: bool = True,
) -> dict:
    """Select pinned, slash-activated, and top 2-3 matching auto playbooks + compact index."""
    all_skills = list_skills()
    by_slug = {sk["slug"]: sk for sk in all_skills}
    off_slugs = [sk["slug"] for sk in all_skills if sk.get("mode") == "off"]

    active: list[dict] = []
    pinned_skills: list[dict] = []
    seen: set[str] = set()

    # 1. Pinned skills always active unless lightweight fast pass skips them
    if include_pinned:
        for sk in all_skills:
            if sk.get("mode") == "pinned":
                entry = dict(sk)
                entry["reason"] = "pinned"
                active.append(entry)
                pinned_skills.append(entry)
                seen.add(sk["slug"])

    # 2. Slash command skills (respecting 'off')
    slash_cmd = None
    if isinstance(slash_meta, dict):
        slash_cmd = slash_meta.get("command")
        for req_slug in slash_meta.get("skills") or []:
            sk = by_slug.get(str(req_slug))
            if sk and sk.get("mode") != "off" and sk["slug"] not in seen:
                entry = dict(sk)
                entry["reason"] = "slash"
                active.append(entry)
                seen.add(sk["slug"])

    # 3. Auto-match remaining 'auto' skills by prompt relevance
    raw_low = str(user_text or "").strip().lower()
    folded_low = _strip_accents(raw_low)
    raw_tokens = set(_WORD_RE.findall(raw_low))
    folded_tokens = set(_WORD_RE.findall(folded_low))

    scored: list[tuple[int, int, dict]] = []
    for idx, sk in enumerate(all_skills):
        if sk.get("mode") != "auto" or sk["slug"] in seen:
            continue
        sc = _score_skill(sk, raw_low, folded_low, raw_tokens, folded_tokens)
        if sc >= 8:
            scored.append((sc, -idx, sk))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    auto_cap = max(0, int(max_auto))
    if slash_cmd and len(active) >= 3:
        auto_cap = min(auto_cap, 2)
    for sc, _, sk in scored[:auto_cap]:
        entry = dict(sk)
        entry["reason"] = "auto"
        entry["score"] = sc
        active.append(entry)
        seen.add(sk["slug"])

    compact_index = [
        {
            "slug": sk["slug"],
            "name": sk["name"],
            "category": sk["category"],
            "source": sk["source"],
            "summary": sk["summary"],
            "mode": sk["mode"],
            "builtin": sk.get("builtin", True),
        }
        for sk in all_skills
        if sk.get("mode") != "off"
    ]

    return {
        "active_skills": active,
        "pinned_skills": pinned_skills,
        "compact_index": compact_index,
        "index": build_compact_skill_index(all_skills),
        "off_slugs": off_slugs,
        "slash_command": slash_cmd,
    }


def _is_public_ip(ip_str: str) -> bool:
    if "%" in ip_str:
        return False
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None and not _is_public_ip(str(mapped)):
        return False
    return ip.is_global and not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def _normalize_github_raw_url(raw_url: str) -> tuple[str, str]:
    """Validate strict HTTPS GitHub URL and rewrite /blob/ to raw.githubusercontent.com."""
    url = str(raw_url or "").strip()
    if not url or len(url) > 2048 or any(ord(c) < 32 or ord(c) == 127 for c in url):
        raise ValueError("URL GitHub không hợp lệ.")
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").strip().lower()
    if parsed.scheme != "https":
        raise ValueError("Chỉ cho phép HTTPS URL từ github.com hoặc raw.githubusercontent.com.")
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("URL GitHub không được chứa thông tin đăng nhập hoặc cổng tùy biến.")
    if host not in ("github.com", "raw.githubusercontent.com"):
        raise ValueError("Chỉ cho phép tải kỹ năng từ github.com hoặc raw.githubusercontent.com (SSRF guard).")

    parts = [p for p in parsed.path.split("/") if p]
    if any(p in (".", "..") for p in parts):
        raise ValueError("Đường dẫn URL GitHub không hợp lệ.")
    if host == "github.com":
        # Expect /<owner>/<repo>/blob/<ref>/<file...> or /<owner>/<repo>/raw/<ref>/<file...>
        if len(parts) < 5 or parts[2] not in ("blob", "raw"):
            raise ValueError("URL github.com phải trỏ tới tệp cụ thể dạng .../blob/<branch>/<path/SKILL.md>.")
        owner, repo, _, ref = parts[0], parts[1], parts[2], parts[3]
        file_parts = parts[4:]
        raw_path = "/" + "/".join([owner, repo, ref] + file_parts)
        raw_target = f"https://raw.githubusercontent.com{raw_path}"
        source_repo = f"github:{owner}/{repo}"
        return raw_target, source_repo

    # raw.githubusercontent.com/<owner>/<repo>/<ref>/<file...>
    if len(parts) < 4:
        raise ValueError("URL raw.githubusercontent.com thiếu đường dẫn tệp hợp lệ.")
    owner, repo = parts[0], parts[1]
    return urllib.parse.urlunparse(("https", "raw.githubusercontent.com", "/" + "/".join(parts), "", parsed.query, "")), f"github:{owner}/{repo}"


def _resolve_public_github_ips(host: str) -> list[str]:
    ips: list[str] = []
    seen: set[str] = set()
    for fam, _, _, _, sockaddr in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM):
        ip_str = str(sockaddr[0])
        if not _is_public_ip(ip_str):
            raise ValueError(f"Chặn IP không công khai ({ip_str}) theo SSRF guard.")
        if ip_str not in seen:
            seen.add(ip_str)
            ips.append(ip_str)
    if not ips:
        raise ValueError(f"Không phân giải được địa chỉ IP công khai cho {host}.")
    return ips


def _fetch_github_markdown(url: str) -> tuple[str, str, str]:
    cur_url, source_repo = _normalize_github_raw_url(url)
    for _ in range(MAX_REDIRECTS + 1):
        cur_url, source_repo = _normalize_github_raw_url(cur_url)
        parsed = urllib.parse.urlparse(cur_url)
        host = (parsed.hostname or "").lower()
        path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        ips = _resolve_public_github_ips(host)
        last_exc: Exception | None = None
        conn: http.client.HTTPSConnection | None = None
        resp = None
        for ip_str in ips:
            raw_sock = None
            try:
                raw_sock = socket.create_connection((ip_str, 443), GITHUB_FETCH_TIMEOUT_SEC)
                ctx = ssl.create_default_context()
                conn = http.client.HTTPSConnection(ip_str, port=443, timeout=GITHUB_FETCH_TIMEOUT_SEC, context=ctx)
                conn.sock = ctx.wrap_socket(raw_sock, server_hostname=host)
                raw_sock = None
                conn.request(
                    "GET",
                    path,
                    headers={
                        "Host": host,
                        "User-Agent": "LuuVanAI-SkillImporter/1.0",
                        "Accept": "text/markdown,text/plain;q=0.9,*/*;q=0.5",
                        "Connection": "close",
                    },
                )
                resp = conn.getresponse()
                break
            except Exception as exc:
                last_exc = exc
                if raw_sock:
                    raw_sock.close()
                if conn:
                    conn.close()
                    conn = None
        else:
            raise OSError(f"Không kết nối được tới {host}: {last_exc}")

        try:
            if resp.status in (301, 302, 303, 307, 308):
                loc = resp.getheader("Location")
                if not loc:
                    raise ValueError(f"HTTP {resp.status} thiếu Location.")
                cur_url = urllib.parse.urljoin(cur_url, loc.strip())
                continue
            if resp.status >= 400:
                raise ValueError(f"GitHub trả về HTTP {resp.status}.")
            ctype = (resp.getheader("Content-Type") or "text/plain").lower()
            if any(ctype.startswith(p) for p in ("image/", "video/", "audio/", "application/pdf", "application/zip")):
                raise ValueError(f"Không hỗ trợ định dạng tệp nhị phân ({ctype.split(';')[0]}).")
            clen = resp.getheader("Content-Length")
            if clen and clen.isdigit() and int(clen) > MAX_GITHUB_SKILL_BYTES:
                raise ValueError("Tệp kỹ năng vượt quá giới hạn 120 KB.")
            chunks: list[bytes] = []
            total = 0
            while True:
                part = resp.read(min(16384, MAX_GITHUB_SKILL_BYTES + 1 - total))
                if not part:
                    break
                total += len(part)
                if total > MAX_GITHUB_SKILL_BYTES:
                    raise ValueError("Tệp kỹ năng vượt quá giới hạn 120 KB.")
                chunks.append(part)
            raw_bytes = b"".join(chunks)
            if b"\x00" in raw_bytes:
                raise ValueError("Tệp chứa byte nhị phân không hợp lệ.")
            return raw_bytes.decode("utf-8", errors="replace"), cur_url, source_repo
        finally:
            conn.close()
    raise ValueError("Quá nhiều chuyển hướng khi tải kỹ năng từ GitHub.")


def _unquote_yaml_val(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1].strip()
    return s


def _parse_frontmatter(markdown_text: str) -> tuple[dict, str]:
    text = (markdown_text or "").replace("\r\n", "\n").lstrip("\ufeff")
    lines = text.split("\n")
    meta: dict = {}
    body = text
    if lines and lines[0].strip() == "---":
        end_idx = None
        for idx in range(1, min(len(lines), 120)):
            if lines[idx].strip() in ("---", "..."):
                end_idx = idx
                break
        if end_idx is not None:
            fm_lines = lines[1:end_idx]
            body = "\n".join(lines[end_idx + 1 :]).strip()
            cur_list_key: str | None = None
            cur_block_key: str | None = None
            block_buf: list[str] = []
            for ln in fm_lines:
                if cur_block_key is not None:
                    if ln.startswith((" ", "\t")) or not ln.strip():
                        block_buf.append(ln.strip())
                        continue
                    meta[cur_block_key] = " ".join(x for x in block_buf if x).strip()
                    cur_block_key = None
                    block_buf = []
                stripped = ln.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if cur_list_key and stripped.startswith("- "):
                    item = _unquote_yaml_val(stripped[2:])
                    if item:
                        meta.setdefault(cur_list_key, []).append(item)
                    continue
                cur_list_key = None
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    key = k.strip().lower()
                    val = v.strip()
                    if val in ("|", ">", "|-", ">-"):
                        cur_block_key = key
                        block_buf = []
                    elif not val:
                        cur_list_key = key
                        meta.setdefault(key, [])
                    elif val.startswith("[") and val.endswith("]"):
                        inner = val[1:-1].strip()
                        meta[key] = [_unquote_yaml_val(x) for x in inner.split(",") if _unquote_yaml_val(x)]
                    else:
                        meta[key] = _unquote_yaml_val(val)
            if cur_block_key is not None:
                meta[cur_block_key] = " ".join(x for x in block_buf if x).strip()
    return meta, body


def _parse_github_skill_markdown(md_text: str, raw_url: str, source_repo: str) -> dict:
    meta, body = _parse_frontmatter(md_text)
    if not body.strip():
        raise ValueError("Nội dung Markdown của kỹ năng bị trống.")

    parsed = urllib.parse.urlparse(raw_url)
    path_parts = [p for p in parsed.path.split("/") if p]
    stem = Path(path_parts[-1]).stem if path_parts else "skill"
    parent_name = path_parts[-2] if len(path_parts) >= 2 else ""
    fallback_slug = parent_name if stem.lower() in ("skill", "readme", "index") and parent_name else stem

    heading = ""
    first_para = ""
    for ln in body.splitlines():
        s = ln.strip()
        if not heading and s.startswith("#"):
            heading = s.lstrip("#").strip()
        elif not first_para and s and not s.startswith(("#", "```", ">", "---")):
            first_para = re.sub(r"^[-*+]\s+", "", s)
        if heading and first_para:
            break

    name = str(meta.get("name") or meta.get("title") or heading or fallback_slug).strip()[:100]
    raw_slug = str(meta.get("slug") or fallback_slug or name).strip()
    slug = _sanitize_slug(raw_slug, fallback="custom-skill")
    if slug in BUILTIN_BY_SLUG:
        slug = _sanitize_slug(f"custom-{slug}", fallback=f"custom-{slug[:40]}")

    summary = str(meta.get("summary") or meta.get("description") or first_para or name).strip()[:260]
    raw_trigs = meta.get("triggers")
    triggers: list[str] = []
    if isinstance(raw_trigs, list):
        triggers = [str(x).strip().lower() for x in raw_trigs if str(x).strip()]
    elif isinstance(raw_trigs, str) and raw_trigs.strip():
        triggers = [x.strip().lower() for x in raw_trigs.split(",") if x.strip()]
    if not triggers:
        triggers = [w for w in _WORD_RE.findall(_strip_accents(f"{slug} {name}")) if len(w) >= 3][:8]

    return {
        "slug": slug,
        "name": name,
        "source": raw_url,
        "repo": source_repo,
        "category": "custom",
        "summary": summary,
        "triggers": triggers[:24],
        "instructions": body.strip()[:8000],
        "imported_at": _utc_iso(),
    }


def import_github_skill(url: str) -> dict:
    """Validate GitHub URL (SSRF-safe), fetch SKILL.md <= 120 KB, parse & persist custom skill."""
    try:
        md_text, raw_url, source_repo = _fetch_github_markdown(url)
        skill = _parse_github_skill_markdown(md_text, raw_url, source_repo)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

    with _STORE_LOCK:
        target = _custom_skills_dir() / f"{skill['slug']}.json"
        _write_json_atomic(target, skill)

    enriched = dict(skill)
    enriched["mode"] = "auto"
    enriched["builtin"] = False
    return {"ok": True, "skill": enriched}


def delete_custom_skill(slug: str) -> dict:
    """Delete a custom imported GitHub skill (built-in skills cannot be deleted)."""
    clean_slug = str(slug or "").strip()
    if not SLUG_RE.match(clean_slug):
        return {"ok": False, "error": "Mã kỹ năng (slug) không hợp lệ."}
    if clean_slug in BUILTIN_BY_SLUG:
        return {"ok": False, "error": "Không thể xóa kỹ năng tích hợp sẵn; hãy chuyển sang chế độ Tắt ('off')."}

    with _STORE_LOCK:
        cdir = _custom_skills_dir().resolve()
        target = (cdir / f"{clean_slug}.json").resolve()
        if not target.is_relative_to(cdir):
            return {"ok": False, "error": "Đường dẫn kỹ năng không hợp lệ."}
        if not target.is_file():
            return {"ok": False, "error": f"Không tìm thấy kỹ năng tùy chỉnh '{clean_slug}'."}
        target.unlink()
        modes = _load_modes_locked()
        if clean_slug in modes:
            modes.pop(clean_slug, None)
            _write_json_atomic(_state_path(), {"modes": modes, "updated_at": _utc_iso()})

    return {"ok": True, "slug": clean_slug}
