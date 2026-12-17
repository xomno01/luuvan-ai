# Lưu Vân AI (v7.0)

Bàn làm việc AI toàn năng tự host trên GPU riêng (tối ưu cho **Google Colab G4 RTX PRO 6000 96 GB** & **A100 80 GB** + Cloudflare Pages Edge Proxy),
tích hợp IDE đa tệp (`ide_multi_edit`, `ws_git`, `ws_find_files`), bộ **Văn phòng & Doanh nghiệp** (`office_create_docx`, `office_create_xlsx` công thức thật,
`office_create_pdf` Unicode, `office_create_slides` 16:9, `data_analyze_file`), **36 kỹ năng đa vai trò** (Dev, CEO, Marketing, Copywriting, Excel, HR, PM),
**chế độ cộng tác 1 / 2 / 3 Agent** (`/swarm`), hoán đổi VRAM trực tiếp **Qwen 4 35B ↔ DeepSeek-V4.1-Flash 748B Turbo**, Trình duyệt Playwright, Lập lịch Dot 24/7 và lõi **Google Harness²**.

## Nâng cấp nổi bật ở v7.0
- **Tối ưu DeepSeek-V4.1-Flash Turbo & G4 Auto-Tuner (`engine_manager.py`, `tools_engine.py`, `colab_bootstrap_g4.py`):**
  - Tự động phát hiện GPU (`nvidia-smi`), tối ưu tham số cho `G4 96 GB` (`-ncmoe 10 --moe-cache-mib 6144 -c 24576 -np 1 -ub 1024 --cache-reuse 256 --no-reasoning-preserve`) và `A100 80 GB` (`-ncmoe 17 --moe-cache-mib 4096 -c 16384 -np 1`).
  - Rút gọn động schema công cụ (`_compact_schema` giảm >50% kích thước JSON cho DeepSeek) và cố định tiền tố System Prompt theo khung giờ để tái sử dụng KV-cache tối đa.
- **Bộ công cụ Văn phòng & Lập trình viên toàn diện (`office_engine.py`, `ide_engine.py`, `skills_engine.py`):**
  - Xuất `.docx`, `.xlsx` (hỗ trợ công thức sống `=SUM`, `=AVERAGE`), `.pdf` tiếng Việt có dấu (ReportLab TTF / Playwright fallback), bài thuyết trình Canvas 16:9 (`.html` + `.pptx`) và phân tích bảng `.csv`/`.xlsx`/`.json`.
  - Bổ sung `ide_multi_edit` nguyên tử nhiều vùng, `ws_find_files`, `ws_git` offline an toàn và 7 slash command mới (`/ceo`, `/marketing`, `/copy`, `/office`, `/excel`, `/slides`, `/swarm`).
- **Chế độ Multi-Agent 1 / 2 / 3 chuyên gia (`multi_agent_engine.py`, `public/harness_ui.js`):**
  - Chọn trực tiếp trên thanh công cụ: `1 Agent` (nhanh nhất), `2 Agents` (Thực thi → Phản biện → Tổng hợp), hoặc `3 Agents` (Hội đồng 3 chuyên gia theo lĩnh vực + Tổng hợp trưởng qua SSE trực tiếp).
- **API chuẩn OpenAI (`/v1/models`, `/v1/chat/completions`):** Cho phép kết nối từ client/IDE bên ngoài bằng `LUUVAN_API_KEY`.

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
