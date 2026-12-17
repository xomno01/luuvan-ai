# Lưu Vân AI (v6.0)

Bàn làm việc AI tự host trên GPU riêng (hỗ trợ Google Colab NVIDIA A100 80 GB + Cloudflare Pages Edge Proxy), tích hợp IDE CodeMirror, Canvas Sandbox, Trình duyệt tự động Playwright, Lập lịch Dot 24/7, hoán đổi VRAM trực tiếp **Qwen 4 35B ↔ DeepSeek-V4.1-Flash 748B** và lõi tự tối ưu **Google Harness²**.

## Kiến trúc chính
- **Frontend & Edge Proxy (`public/`, `edge/`, `functions/`):** Giao diện web Responsive (Desktop 1280+ & Mobile 375), hiệu ứng 3D LiDAR tương tác chuột, Studio IDE/Canvas/Browser/Dot, và Pages Functions proxy giữ nguyên SSE stream không đệm tới backend GPU thông qua KV binding `LUUVAN_CONFIG`.
- **Engine Manager (`engine_manager.py`, `colab_watchdog.py`):** Điều phối hoán đổi an toàn VRAM giữa Ollama (`Qwen 4 35B UD-Q8_K_XL`, 100% GPU) và `llama-server` (`DeepSeek-V4.1-Flash` Hybrid A100 + NVMe mmap) với file khóa `active_engine.json` để watchdog không nạp đè model khi chuyển đổi.
- **Google Harness² Core (`harness_engine.py`, `public/harness_ui.js`):**
  - `PostToolUse` hooks: kiểm tra cú pháp tức thì `.py`/`.json`/`.js`/`.mjs`/`.html`, ngắt vòng lặp lỗi lặp lại, và rút gọn đầu/cuối log vượt ngưỡng bảo toàn ngữ cảnh 64K.
  - Per-domain Experience Library (`harness_library.json`): lọc bài học sáo rỗng, nạp kinh nghiệm theo lĩnh vực và trích xuất bài học mới qua `/reflect`.
  - Lệnh `/harness <tác vụ>`: quy trình `Propose–Probe–Compose`, chấm chọn ẩn danh đối xứng `POOL_MIXED_SELECT` (`Alpha/Beta`) và lưu bài học có bằng chứng thực thi.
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
5. Trên máy chủ GPU (Ubuntu / Colab A100):
   ```bash
   bash colab_deploy_deps.sh
   python3 colab_start_luuvan.py
   ```
