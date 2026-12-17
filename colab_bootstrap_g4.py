"""Turnkey Colab G4 (RTX PRO 6000 96 GB) / A100 Bootstrap Installer for Luu Van AI v7.0."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import urllib.request

DEEPSEEK_REPO = "AtomicChat/DeepSeek-V4.1-Flash-1214-GSQ-RCO-GGUF"
DEEPSEEK_PATTERN = "DeepSeek-V4.1-Flash-1214-GSQ-RCO-IQ2_XXS-Engram-Q3_K-*-of-00007.gguf"
QWEN_MODEL = "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q8_K_XL"
LLAMA_TAG = "b13414"


def _run(cmd: list[str] | str, *, shell: bool = False, env: dict | None = None, check: bool = True) -> subprocess.CompletedProcess:
    print(f"$ {cmd if isinstance(cmd, str) else ' '.join(cmd)}", flush=True)
    return subprocess.run(cmd, shell=shell, env=env, check=check)


def _pick_storage_base() -> Path:
    nvme = Path("/mnt/local-scratch")
    if nvme.is_dir():
        free_gb = shutil.disk_usage(nvme).free / (1024**3)
        if free_gb >= 230:
            return nvme
    return Path("/content")


def ensure_ollama_and_deps() -> None:
    if not Path("/usr/local/bin/ollama").is_file():
        _run("curl -fsSL https://ollama.com/install.sh | sh", shell=True)
    deploy_sh = Path("/content/deploy_luuvan_deps.sh")
    if not deploy_sh.is_file() and Path("/content/luuvan-ai/colab_deploy_deps.sh").is_file():
        shutil.copy2("/content/luuvan-ai/colab_deploy_deps.sh", deploy_sh)
    if deploy_sh.is_file():
        _run(["bash", str(deploy_sh)])

    # Ensure Qwen 4 35B UD-Q8_K_XL is pulled
    tags = json.loads(urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=10).read().decode("utf-8"))
    have = {str(m.get("name") or "") for m in (tags.get("models") or [])}
    if QWEN_MODEL not in have:
        _run(["/usr/local/bin/ollama", "pull", QWEN_MODEL])
    else:
        print(f"OLLAMA_MODEL_PRESENT: {QWEN_MODEL}", flush=True)


def ensure_llama_cpp(base: Path) -> Path:
    target_dir = base / "llama-cpp"
    bin_path = target_dir / f"llama-{LLAMA_TAG}" / "llama-server"
    if bin_path.is_file():
        print(f"LLAMA_CPP_PRESENT: {bin_path}", flush=True)
        return bin_path

    target_dir.mkdir(parents=True, exist_ok=True)
    api_url = f"https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/{LLAMA_TAG}"
    req = urllib.request.Request(api_url, headers={"User-Agent": "LuuVanAI-Bootstrap/1.0"})
    release = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
    assets = {str(a.get("name") or ""): str(a.get("browser_download_url") or "") for a in (release.get("assets") or [])}

    wanted_bins = [
        name for name in assets
        if ("ubuntu-x64" in name or "ubuntu" in name) and f"llama-{LLAMA_TAG}" in name and name.endswith(".tar.gz")
    ]
    wanted_cuda = [
        name for name in assets
        if "cudart-llama-" in name and "cuda-12.8" in name and "ubuntu" in name and name.endswith(".tar.gz")
    ]
    if not wanted_bins:
        raise RuntimeError(f"Could not find Linux binary tarball in llama.cpp {LLAMA_TAG} release assets.")

    for asset_name in wanted_bins[:1] + wanted_cuda[:1]:
        arc_path = target_dir / asset_name
        if not arc_path.is_file():
            urllib.request.urlretrieve(assets[asset_name], str(arc_path))
        with tarfile.open(arc_path, "r:gz") as tf:
            tf.extractall(target_dir)
    if not bin_path.is_file():
        found = list(target_dir.rglob("llama-server"))
        if not found:
            raise RuntimeError(f"llama-server missing after extracting {wanted_bins}")
        bin_path = found[0]
    bin_path.chmod(0o755)
    print(f"LLAMA_CPP_READY: {bin_path}", flush=True)
    return bin_path


def ensure_deepseek_shards(base: Path) -> Path:
    ds_dir = base / "deepseek-v41"
    ds_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(ds_dir.glob(DEEPSEEK_PATTERN))
    if len(existing) >= 7:
        print(f"DEEPSEEK_SHARDS_PRESENT: {len(existing)} files in {ds_dir}", flush=True)
        return ds_dir

    _run(["python3", "-m", "pip", "install", "-q", "--upgrade", "huggingface_hub", "hf_transfer"])
    env = os.environ.copy()
    env["HF_HUB_ENABLE_HF_TRANSFER"] = "1"
    dl_code = (
        "import os; os.environ['HF_HUB_ENABLE_HF_TRANSFER']='1'; "
        "from huggingface_hub import snapshot_download; "
        f"snapshot_download(repo_id={DEEPSEEK_REPO!r}, local_dir={str(ds_dir)!r}, "
        f"allow_patterns=[{DEEPSEEK_PATTERN!r}])"
    )
    _run(["python3", "-c", dl_code], env=env)
    shards = sorted(ds_dir.glob(DEEPSEEK_PATTERN))
    if len(shards) < 7:
        raise RuntimeError(f"Expected 7 DeepSeek shards in {ds_dir}, got {len(shards)}")
    print(f"DEEPSEEK_SHARDS_READY: {len(shards)} shards in {ds_dir}", flush=True)
    return ds_dir


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap Luu Van AI v7.0 on Colab G4 / A100.")
    parser.add_argument("--skip-deepseek", action="store_true", help="Install Ollama + Qwen 4 only without downloading 208 GiB DeepSeek shards.")
    parser.add_argument("--start", action="store_true", help="Run /content/luuvan-ai/colab_start_luuvan.py at the end.")
    args = parser.parse_args()

    base = _pick_storage_base()
    free_gb = shutil.disk_usage(base).free / (1024**3)
    print(f"STORAGE_BASE={base} (free={free_gb:.1f} GB)", flush=True)

    ensure_ollama_and_deps()
    if not args.skip_deepseek:
        ensure_llama_cpp(base)
        ensure_deepseek_shards(base)

    if args.start:
        start_py = Path("/content/luuvan-ai/colab_start_luuvan.py")
        if start_py.is_file():
            _run(["python3", str(start_py)])

    print("G4_BOOTSTRAP_DONE", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
