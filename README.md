# Roloc AI (v7.3)

Bàn làm việc AI, API Gateway đa giao thức và **Roloc Context Shield** (chống tràn ngữ cảnh + SQLite FTS5 chạy trực tiếp ở tầng server) tự host trên GPU riêng (tối ưu cho **Google Colab G4 RTX PRO 6000 96 GB** & **A100 80 GB** + Cloudflare Pages Edge Proxy),
tích hợp IDE đa tệp (`ide_multi_edit`, `ws_git`, `ws_find_files`), bộ **Văn phòng & Doanh nghiệp** (`office_create_docx`, `office_create_xlsx` công thức thật,
`office_create_pdf` Unicode, `office_create_slides` 16:9, `data_analyze_file`), **36 kỹ năng đa vai trò** (Dev, CEO, Marketing, Copywriting, Excel, HR, PM),
**5 mức tốc độ / độ kỹ** (`Nhanh`, `Vừa`, `Đợi chút`, `Hơi lâu á`, `Ngủ 1 giấc đi`) kết hợp **1 / 2 / 3 Agent** (`/swarm`), chuyển đổi 2 chiều **DeepSeek-V4.1-Flash 748B ↔ Qwen 4 35B**, Trình duyệt Playwright, Lập lịch Dot 24/7 và lõi **Google Harness²**.

## Nâng cấp nổi bật ở v7.3 (Roloc AI + Server-Side Roloc Context Shield)
- **Server-Side Roloc Context Shield (`shield_bridge.py`, `luuvan_context_shield/`, `/shield/`, `/api/shield/*`):** Tự động dò giới hạn ngữ cảnh GPU đang chạy (`24,576` DeepSeek ↔ `65,536` Qwen 4), khử trùng lặp đọc tệp, gập log dài giữ dòng lỗi vào SQLite WAL+FTS5 (`/content/luuvan_data/context_shield.sqlite3`), giữ nguyên nhóm `tool_calls` và tự bắt lỗi HTTP `400 exceed_context_size_error` để nén lại và thử lại cho mọi client (OpenCode, Codex, Claude Code, Web UI) mà không cần chạy proxy cục bộ.

## Tính năng API Pro từ v7.2 (Pro Multi-Protocol API Gateway)
- **Đa giao thức chuẩn công nghiệp (`api_gateway.py`, `functions/v1beta/[[path]].js`, `edge/proxy.js`):**
  - **OpenAI Chat / Completions / Embeddings** (`/v1/models`, `/v1/chat/completions`, `/v1/completions`, `/v1/embeddings`): tự định tuyến alias client ngoài (`gpt-*`, `claude-*`, `codex*`, `gemini-*`, `auto`) về engine đang chạy trên GPU, bảo vệ chống va chạm VRAM (`409 Conflict`), hỗ trợ `reasoning_effort`, tool calling và `stream_options.include_usage`.
  - **OpenAI Responses API** (`/v1/responses` stream & non-stream + `function_call` / `function_call_output`): cắm thẳng vào **Codex CLI** và OpenAI Agents SDK.
  - **Anthropic Messages API** (`/v1/messages`, `/v1/messages/count_tokens` + `tool_use` / `tool_result` / `thinking`): cắm thẳng vào **Claude Code CLI** và Anthropic SDK.
  - **Google Gemini API** (`/v1beta/models`, `:generateContent`, `:streamGenerateContent`, hỗ trợ header `x-goog-api-key`, query `?key=`, `functionDeclarations` và `thinkingConfig`).
- **Server-Side 47 Tools Agentic API:** Bất kỳ client `/v1/*` hay `/v1beta/*` nào cũng có thể gọi 47 công cụ server-side, 36 Skills, `effort_mode`, `agent_mode` và Harness² thông qua `roloc_tools: "auto" | "all" | [...]` (`luuvan_tools` vẫn tương thích) hoặc `roloc_agent: true`.
- **Quản lý Multi-Key RBAC, Rate Limit & Telemetry (`api_keys_engine.py`, `GET/POST/DELETE /api/keys`):**
  - Cấp khóa phụ `lv-ak-...` chỉ hiện 1 lần, lưu bằng mã băm SHA-256 + tiền tố ẩn trong `api_keys.json`.
  - **Least Privilege:** Khóa phụ chỉ gọi được `/v1/*` và `/v1beta/*` (chặn `401` mọi route quản trị `/api/*`), có giới hạn RPM sliding-window (`429 Retry-After`) và thống kê token theo từng khóa ngay trong ngăn **API & Chia sẻ**.

## Tính năng cốt lõi từ v7.1
- **5 chế độ tốc độ & độ sâu (`multi_agent_engine.py`, `tools_engine.py`, `server.py`):** `Nhanh` (`fast`), `Vừa` (`balanced`), `Đợi chút` (`deep`), `Hơi lâu á` (`thorough`, 2 Agents), `Ngủ 1 giấc đi` (`max`, 3 Agents).
- **Khung soạn thảo 1 hàng hiện đại (`public/index.html`, `public/styles.css`, `public/harness_ui.js`):** tối ưu cho Desktop và Mobile (`375px`).
- **Giữ DeepSeek-V4.1 luôn nạp sẵn (`engine_manager.py`, `colab_start_luuvan.py`, `colab_watchdog.py`).**

## Thiết lập nhanh (Bản sạch / Open Source)
1. Sao chép mẫu biến môi trường và tự điền key/secret của riêng bạn:
   ```bash
   cp .env.example /content/luuvan_secret.env
   chmod 600 /content/luuvan_secret.env
   ```
2. Tạo KV namespace trên Cloudflare cho Pages (`LUUVAN_CONFIG`) và điền ID vào `wrangler.jsonc`:
   ```bash
   npx wrangler kv namespace create LUUVAN_CONFIG
   ```
3. Đặt secret `LUUVAN_ADMIN_TOKEN` trên Cloudflare Pages (khớp với giá trị trong `luuvan_secret.env`):
   ```bash
   npx wrangler pages secret put LUUVAN_ADMIN_TOKEN --project-name luuvan-ai
   ```
4. Đóng gói thư mục `dist/` và triển khai lên Cloudflare Pages:
   ```bash
   python build_pages.py
   npx wrangler pages deploy dist --project-name luuvan-ai
   ```
5. Trên máy chủ GPU (Ubuntu / Colab G4 / A100):
   ```bash
   python3 colab_bootstrap_g4.py --start
   ```
