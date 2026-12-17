#!/usr/bin/env bash
set -euo pipefail

# Luu Van AI — NVIDIA A100-SXM4-80GB Max Power Ollama & Tool Dependencies Setup
# Tuned for huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q8_K_XL (63 GB Q8 MoE) on 80 GB VRAM / 167 GB RAM.

OLLAMA_HOST="${OLLAMA_HOST:-127.0.0.1:11434}"
OLLAMA_KEEP_ALIVE="${OLLAMA_KEEP_ALIVE:--1}"
OLLAMA_FLASH_ATTENTION="${OLLAMA_FLASH_ATTENTION:-1}"
OLLAMA_KV_CACHE_TYPE="${OLLAMA_KV_CACHE_TYPE:-q8_0}"
OLLAMA_CONTEXT_LENGTH="${OLLAMA_CONTEXT_LENGTH:-65536}"
OLLAMA_NUM_PARALLEL="${OLLAMA_NUM_PARALLEL:-4}"
OLLAMA_MAX_QUEUE="${OLLAMA_MAX_QUEUE:-64}"

# 1. Ensure cloudflared binary is installed
if [ ! -x /usr/local/bin/cloudflared ]; then
  curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /tmp/cloudflared.tmp
  install -m 0755 /tmp/cloudflared.tmp /usr/local/bin/cloudflared
fi
/usr/local/bin/cloudflared --version

# 2. Ensure Python agentic tool & Playwright browser automation dependencies are installed
if ! python3 -c "import ddgs, bs4, lxml" >/dev/null 2>&1; then
  python3 -m pip install -q --upgrade ddgs beautifulsoup4 lxml
fi
if ! python3 -c "import markitdown, pypdf, docx, openpyxl, reportlab, pptx, pandas, matplotlib" >/dev/null 2>&1; then
  python3 -m pip install -q --upgrade markitdown pypdf python-docx openpyxl reportlab python-pptx pandas matplotlib
fi
if [ ! -f /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf ] && command -v apt-get >/dev/null 2>&1; then
  DEBIAN_FRONTEND=noninteractive apt-get update -qq && apt-get install -y -qq fonts-dejavu-core >/dev/null 2>&1 || true
fi
if ! python3 -c "import playwright" >/dev/null 2>&1; then
  python3 -m pip install -q --upgrade playwright
fi
if [ ! -d /root/.cache/ms-playwright ] || ! find /root/.cache/ms-playwright -maxdepth 3 -name chrome -type f 2>/dev/null | grep -q chrome; then
  python3 -m playwright install chromium
  python3 -m playwright install-deps chromium
fi

# 3. Detect Ollama models directory cleanly (use /dev/shm tmpfs on G4 235GB disk so 208GB DeepSeek fits on /)
OLLAMA_MODELS_DIR="${OLLAMA_MODELS:-}"
if [ -z "${OLLAMA_MODELS_DIR}" ]; then
  if [ -d /dev/shm/ollama_models/blobs ]; then
    OLLAMA_MODELS_DIR="/dev/shm/ollama_models"
  elif [ -d /content/ollama_models/blobs ] && [ ! -d /root/.ollama/models/blobs ]; then
    OLLAMA_MODELS_DIR="/content/ollama_models"
  elif [ ! -d /mnt/local-scratch ] && [ ! -d /root/.ollama/models/blobs ]; then
    ROOT_AVAIL_KB="$(df -Pk / 2>/dev/null | awk 'NR==2 {print $4}')"
    SHM_AVAIL_KB="$(df -Pk /dev/shm 2>/dev/null | awk 'NR==2 {print $4}')"
    if [ "${ROOT_AVAIL_KB:-0}" -lt 270000000 ] && [ "${SHM_AVAIL_KB:-0}" -ge 50000000 ]; then
      OLLAMA_MODELS_DIR="/dev/shm/ollama_models"
      mkdir -p "${OLLAMA_MODELS_DIR}"
    else
      OLLAMA_MODELS_DIR="/root/.ollama/models"
    fi
  else
    OLLAMA_MODELS_DIR="/root/.ollama/models"
  fi
fi
mkdir -p "${OLLAMA_MODELS_DIR}"

# 4. Stop existing Ollama cleanly so new A100 env takes full effect
pkill -x ollama || true
for _ in $(seq 1 15); do
  if ! pgrep -x ollama >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
if pgrep -x ollama >/dev/null 2>&1; then
  pkill -9 -x ollama || true
  sleep 1
fi
pkill -f '/ollama/llama-server' || true
sleep 1

# 5. Launch Ollama serve detached with A100 80 GB tuned environment
env OLLAMA_HOST="${OLLAMA_HOST}" \
    OLLAMA_MODELS="${OLLAMA_MODELS_DIR}" \
    OLLAMA_KEEP_ALIVE="${OLLAMA_KEEP_ALIVE}" \
    OLLAMA_FLASH_ATTENTION="${OLLAMA_FLASH_ATTENTION}" \
    OLLAMA_KV_CACHE_TYPE="${OLLAMA_KV_CACHE_TYPE}" \
    OLLAMA_CONTEXT_LENGTH="${OLLAMA_CONTEXT_LENGTH}" \
    OLLAMA_NUM_PARALLEL="${OLLAMA_NUM_PARALLEL}" \
    OLLAMA_MAX_QUEUE="${OLLAMA_MAX_QUEUE}" \
    setsid /usr/local/bin/ollama serve </dev/null >/content/ollama.log 2>&1 &

for _ in $(seq 1 30); do
  if curl -fsS "http://${OLLAMA_HOST}/api/tags" >/dev/null 2>&1; then
    echo "OLLAMA_A100_READY host=${OLLAMA_HOST} ctx=${OLLAMA_CONTEXT_LENGTH} parallel=${OLLAMA_NUM_PARALLEL} kv=${OLLAMA_KV_CACHE_TYPE} keep_alive=${OLLAMA_KEEP_ALIVE} max_queue=${OLLAMA_MAX_QUEUE}"
    pgrep -a -x ollama || true
    exit 0
  fi
  sleep 1
done

echo "OLLAMA_FAILED_TO_START" >&2
tail -n 40 /content/ollama.log >&2 || true
exit 1
