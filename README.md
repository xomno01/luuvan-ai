# Lưu Vân AI (v7.1)

Bàn làm việc AI toàn năng tự host trên GPU riêng (tối ưu cho **Google Colab G4 RTX PRO 6000 96 GB** & **A100 80 GB** + Cloudflare Pages Edge Proxy),
tích hợp IDE đa tệp (`ide_multi_edit`, `ws_git`, `ws_find_files`), bộ **Văn phòng & Doanh nghiệp** (`office_create_docx`, `office_create_xlsx` công thức thật,
`office_create_pdf` Unicode, `office_create_slides` 16:9, `data_analyze_file`), **36 kỹ năng đa vai trò** (Dev, CEO, Marketing, Copywriting, Excel, HR, PM),
**5 mức tốc độ / độ kỹ** (`Nhanh`, `Vừa`, `Đợi chút`, `Hơi lâu á`, `Ngủ 1 giấc đi`) kết hợp **1 / 2 / 3 Agent** (`/swarm`), nạp sẵn **DeepSeek-V4.1-Flash 748B Turbo ↔ Qwen 4 35B**, Trình duyệt Playwright, Lập lịch Dot 24/7 và lõi **Google Harness²**.

## Nâng cấp nổi bật ở v7.1
- **5 chế độ tốc độ & độ sâu (`multi_agent_engine.py`, `tools_engine.py`, `server.py`):**
  - `Nhanh` (`fast`): trả lời trực tiếp 1 lượt, tắt thinking, bỏ danh mục skill/lesson dài, tối ưu schema công cụ gọn.
  - `Vừa` (`balanced`): cân bằng tốc độ và độ chuẩn cho tác vụ hằng ngày (1 Agent, tối đa 6 vòng công cụ).
  - `Đợi chút` (`deep`): bật chuỗi suy luận sâu (`think=true`), nạp đủ kỹ năng và bài học Harness² (tối đa 12 vòng).
  - `Hơi lâu á` (`thorough`): 2 Agents phối hợp (Thực thi → Phản biện & Kiểm chứng → Tổng hợp).
  - `Ngủ 1 giấc đi` (`max`): Hội đồng 3 chuyên gia (`multi_3`, tối đa 18 vòng công cụ) + Harness² đầy đủ.
- **Khung soạn thảo 1 hàng hiện đại (`public/index.html`, `public/styles.css`, `public/harness_ui.js`):**
  - Thanh công cụ gọn trên 1 hàng ngang duy nhất cho cả Desktop và Mobile (`375px`), kèm popover chọn 5 mức xử lý đồng bộ trạng thái suy luận.
- **Giữ DeepSeek-V4.1 luôn nạp sẵn (`engine_manager.py`, `colab_start_luuvan.py`, `colab_watchdog.py`):**
  - Hỗ trợ `LUUVAN_DEFAULT_ENGINE=deepseek`, self-healing watchdog có busy-guard bảo vệ `llama-server` đang chạy, hot-reload không khởi động lại model.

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
