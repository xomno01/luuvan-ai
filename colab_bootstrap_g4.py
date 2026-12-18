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
DEEPSEEK_SUBDIR = "IQ2_XXS-Engram-Q3_K"
DEEPSEEK_PREFIX = "DeepSeek-V4.1-Flash-1214-GSQ-RCO-IQ2_XXS-Engram-Q3_K"
DEEPSEEK_PATTERN = f"{DEEPSEEK_PREFIX}-*-of-00007.gguf"
DEEPSEEK_LORA_REPO = "AtomicChat/DeepSeek-V4.1-Flash-1214-Uncensored-GSQ-RCO-GGUF"
DEEPSEEK_LORA_REL = "lora/DeepSeek-V4.1-Flash-1214-Uncensored-LoRA.gguf"
DEEPSEEK_LORA_NAME = "DeepSeek-V4.1-Flash-1214-Uncensored-LoRA.gguf"
QWEN_MODEL_FULL = "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q8_K_XL"
QWEN_MODEL_G4 = "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q4_K_XL"
QWEN_MODEL_L4 = "huihui_ai/Qwen4-abliterated:35b-a3b-UD-Q2_K_XL"
LLAMA_TAG = "b13414"
ENV_FILE = Path("/content/luuvan_secret.env")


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


def _detect_gpu_vram_mb() -> tuple[str, int]:
    """Query active GPU name and total VRAM (MiB) via nvidia-smi."""
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            stdin=subprocess.DEVNULL,
        )
        if r.returncode == 0 and r.stdout.strip():
            parts = [p.strip() for p in r.stdout.strip().splitlines()[0].split(",")]
            name = parts[0] if parts else "NVIDIA GPU"
            vram_mb = int(round(float(parts[1]))) if len(parts) >= 2 else 0
            return name, vram_mb
    except Exception:
        pass
    return "Unknown GPU", 0


def _resolve_qwen_profile(vram_mb: int = 0) -> tuple[str, str, str, str, bool]:
    """Select Qwen 4 quant, Ollama models dir, ctx/parallel tuning & DeepSeek capability per GPU tier."""
    env_model = (os.environ.get("LUUVAN_QWEN_MODEL") or "").strip()
    env_dir = (os.environ.get("OLLAMA_MODELS") or "").strip()

    if 0 < vram_mb < 36000:
        # L4 / T4 16-24 GB tier: Qwen 4 compact Q2_K_XL only (fits VRAM + minimal MoE spill)
        return (
            env_model or QWEN_MODEL_L4,
            env_dir or "/root/.ollama/models",
            "16384",
            "2",
            False,
        )
    if 36000 <= vram_mb < 76000:
        # A100 40 GB / 48 GB tier: Qwen 4 Q4_K_XL only
        return (
            env_model or QWEN_MODEL_G4,
            env_dir or "/root/.ollama/models",
            "32768",
            "2",
            False,
        )

    # High-VRAM >= 76 GB tier (G4 96 GB, H100 80 GB, A100 80 GB): supports DeepSeek-V4.1 + Qwen 4
    if env_model and env_dir:
        return env_model, env_dir, "65536", "4", True

    root_free_gib = shutil.disk_usage("/").free / (1024**3)
    nvme_free_gib = (shutil.disk_usage("/mnt/local-scratch").free / (1024**3)) if Path("/mnt/local-scratch").is_dir() else 0.0
    shm_free_gib = (shutil.disk_usage("/dev/shm").free / (1024**3)) if Path("/dev/shm").is_dir() else 0.0
    if nvme_free_gib >= 230:
        return env_model or QWEN_MODEL_FULL, env_dir or "/root/.ollama/models", "65536", "4", True
    if root_free_gib < 260 and shm_free_gib >= 48:
        return env_model or QWEN_MODEL_G4, env_dir or "/dev/shm/ollama_models", "65536", "4", True
    return env_model or QWEN_MODEL_G4, env_dir or "/root/.ollama/models", "65536", "4", True


def _sync_runtime_env_file(
    qwen_model: str,
    ollama_models_dir: str,
    ollama_ctx: str,
    ollama_parallel: str,
    default_engine: str,
) -> None:
    if not ENV_FILE.is_file():
        return
    pairs: dict[str, str] = {}
    for line in ENV_FILE.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        pairs[k.strip()] = v.strip()
    pairs["LUUVAN_QWEN_MODEL"] = qwen_model
    pairs["OLLAMA_MODELS"] = ollama_models_dir
    pairs["OLLAMA_CONTEXT_LENGTH"] = ollama_ctx
    pairs["OLLAMA_NUM_PARALLEL"] = ollama_parallel
    pairs["LUUVAN_DEFAULT_ENGINE"] = default_engine
    ENV_FILE.write_text("\n".join(f"{k}={v}" for k, v in pairs.items() if v) + "\n", encoding="utf-8")
    os.chmod(ENV_FILE, 0o600)


def ensure_ollama_and_deps(
    qwen_model: str,
    ollama_models_dir: str,
    ollama_ctx: str = "65536",
    ollama_parallel: str = "4",
) -> None:
    Path(ollama_models_dir).mkdir(parents=True, exist_ok=True)
    if not Path("/usr/local/bin/ollama").is_file():
        if not shutil.which("zstd") and shutil.which("apt-get"):
            _run("DEBIAN_FRONTEND=noninteractive apt-get update -qq && apt-get install -y -qq zstd pciutils >/dev/null", shell=True)
        _run("curl -fsSL https://ollama.com/install.sh | sh", shell=True)
    deploy_sh = Path("/content/deploy_luuvan_deps.sh")
    src_sh = Path("/content/luuvan-ai/colab_deploy_deps.sh")
    if src_sh.is_file():
        raw_sh = src_sh.read_bytes().replace(b"\r\n", b"\n")
        deploy_sh.write_bytes(raw_sh)
        deploy_sh.chmod(0o755)
    elif deploy_sh.is_file():
        deploy_sh.write_bytes(deploy_sh.read_bytes().replace(b"\r\n", b"\n"))
        deploy_sh.chmod(0o755)

    env = os.environ.copy()
    env["OLLAMA_MODELS"] = ollama_models_dir
    env["LUUVAN_QWEN_MODEL"] = qwen_model
    env["OLLAMA_CONTEXT_LENGTH"] = ollama_ctx
    env["OLLAMA_NUM_PARALLEL"] = ollama_parallel
    if deploy_sh.is_file():
        _run(["bash", str(deploy_sh)], env=env)

    tags = json.loads(urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=10).read().decode("utf-8"))
    have = {str(m.get("name") or "") for m in (tags.get("models") or [])}
    if qwen_model not in have:
        _run(["/usr/local/bin/ollama", "pull", qwen_model], env=env)
    else:
        print(f"OLLAMA_MODEL_PRESENT: {qwen_model}", flush=True)


def _extract_release_tarball(arc_path: Path, dest_dir: Path, fallback_subdir: str) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tarfile.open(arc_path, "r:gz") as tf:
        top_levels = {
            seg for m in tf.getmembers()
            if (clean := m.name.lstrip("./")) and (seg := clean.split("/", 1)[0])
        }
        has_single_dir = len(top_levels) == 1 and any(
            "/" in m.name.lstrip("./") for m in tf.getmembers()
        )
        out_dir = dest_dir if has_single_dir else (dest_dir / fallback_subdir)
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            tf.extractall(out_dir, filter="data")
        except TypeError:
            tf.extractall(out_dir)
        if has_single_dir:
            actual_top = next(iter(top_levels))
            expected_path = dest_dir / fallback_subdir
            actual_path = dest_dir / actual_top
            if actual_top != fallback_subdir and actual_path.is_dir() and not expected_path.exists():
                expected_path.symlink_to(actual_path)


def ensure_llama_cpp(base: Path) -> Path:
    target_dir = base / "llama-cpp"
    bin_subdir = f"llama-{LLAMA_TAG}"
    cudart_subdir = f"cudart-llama-{LLAMA_TAG}-bin-ubuntu-cuda-12.8-x64"
    bin_path = target_dir / bin_subdir / "llama-server"
    cudart_dir = target_dir / cudart_subdir

    def _smoke_test(svr: Path, cu_dir: Path) -> bool:
        if not svr.is_file():
            return False
        env = os.environ.copy()
        libs = f"{cu_dir}:{svr.parent}" if cu_dir.is_dir() else str(svr.parent)
        env["LD_LIBRARY_PATH"] = f"{libs}:{env.get('LD_LIBRARY_PATH', '')}".strip(":")
        r = subprocess.run([str(svr), "--version"], env=env, capture_output=True, text=True)
        return r.returncode == 0

    if _smoke_test(bin_path, cudart_dir):
        print(f"LLAMA_CPP_PRESENT: {bin_path}", flush=True)
        return bin_path

    target_dir.mkdir(parents=True, exist_ok=True)
    api_url = f"https://api.github.com/repos/ggml-org/llama.cpp/releases/tags/{LLAMA_TAG}"
    req = urllib.request.Request(api_url, headers={"User-Agent": "LuuVanAI-Bootstrap/1.0"})
    release = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
    assets = {str(a.get("name") or ""): str(a.get("browser_download_url") or "") for a in (release.get("assets") or [])}

    bin_name = f"llama-{LLAMA_TAG}-bin-ubuntu-cuda-12.8-x64.tar.gz"
    if bin_name not in assets:
        bin_name = next((n for n in assets if "bin-ubuntu-cuda-12.8-x64.tar.gz" in n and n.startswith("llama-")), "")
    cudart_name = f"cudart-llama-{LLAMA_TAG}-bin-ubuntu-cuda-12.8-x64.tar.gz"
    if cudart_name not in assets:
        cudart_name = next((n for n in assets if n.startswith("cudart-llama-") and "ubuntu-cuda-12.8-x64.tar.gz" in n), "")
    if not bin_name or not cudart_name:
        raise RuntimeError(f"Could not find CUDA 12.8 x64 assets in llama.cpp {LLAMA_TAG}: bin={bin_name!r}, cudart={cudart_name!r}")

    for asset_name, sub_hint in ((bin_name, bin_subdir), (cudart_name, cudart_subdir)):
        arc_path = target_dir / asset_name
        if not arc_path.is_file():
            print(f"DOWNLOADING_ASSET: {asset_name}", flush=True)
            urllib.request.urlretrieve(assets[asset_name], str(arc_path))
        _extract_release_tarball(arc_path, target_dir, sub_hint)

    if not bin_path.is_file():
        found = list(target_dir.rglob("llama-server"))
        if not found:
            raise RuntimeError(f"llama-server missing after extracting {bin_name}")
        bin_path = found[0]
    bin_path.chmod(0o755)
    if not _smoke_test(bin_path, cudart_dir):
        raise RuntimeError(f"llama-server --version failed with LD_LIBRARY_PATH={cudart_dir}:{bin_path.parent}")
    print(f"LLAMA_CPP_READY: {bin_path}", flush=True)
    return bin_path


def _fetch_expected_shard_sizes() -> dict[str, int]:
    """Fetch exact per-shard byte sizes from HuggingFace API (shard 1 is only 5.78 MB metadata)."""
    api_url = f"https://huggingface.co/api/models/{DEEPSEEK_REPO}?blobs=true"
    req = urllib.request.Request(api_url, headers={"User-Agent": "LuuVanAI-Bootstrap/1.0"})
    try:
        data = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
        sizes: dict[str, int] = {}
        for item in data.get("siblings") or []:
            rfn = str(item.get("rfilename") or "")
            if rfn.startswith(f"{DEEPSEEK_SUBDIR}/") and rfn.endswith(".gguf"):
                sizes[Path(rfn).name] = int(item.get("size") or 0)
        return sizes
    except Exception:
        return {}


def _hf_fast_env() -> dict:
    """Build HuggingFace download environment with Xet/transfer acceleration."""
    env = os.environ.copy()
    env["HF_XET_HIGH_PERFORMANCE"] = "1"
    env["HF_HUB_ENABLE_HF_TRANSFER"] = "1"
    if Path("/dev/shm").is_dir() and (shutil.disk_usage("/dev/shm").free / (1024**3)) >= 8:
        xet_dir = Path("/dev/shm/xet_cache")
        xet_dir.mkdir(parents=True, exist_ok=True)
        env["HF_XET_CACHE"] = str(xet_dir)
        env["HF_XET_CHUNK_CACHE_SIZE_BYTES"] = "2147483648"
    return env


def ensure_deepseek_shards(base: Path) -> Path:
    ds_dir = base / "deepseek-v41"
    ds_dir.mkdir(parents=True, exist_ok=True)
    expected_sizes = _fetch_expected_shard_sizes()

    def _shard_ok(fp: Path, fname: str) -> bool:
        if not fp.is_file():
            return False
        exp = expected_sizes.get(fname, 0)
        return fp.stat().st_size == exp if exp > 0 else fp.stat().st_size > 1_000_000

    existing = [
        ds_dir / f"{DEEPSEEK_PREFIX}-{i:05d}-of-00007.gguf"
        for i in range(1, 8)
        if _shard_ok(ds_dir / f"{DEEPSEEK_PREFIX}-{i:05d}-of-00007.gguf", f"{DEEPSEEK_PREFIX}-{i:05d}-of-00007.gguf")
    ]
    if len(existing) >= 7:
        print(f"DEEPSEEK_SHARDS_PRESENT: {len(existing)} files in {ds_dir}", flush=True)
        return ds_dir

    _run(["python3", "-m", "pip", "install", "-q", "--upgrade", "huggingface_hub", "hf_transfer"])
    env = _hf_fast_env()

    for idx in range(1, 8):
        fname = f"{DEEPSEEK_PREFIX}-{idx:05d}-of-00007.gguf"
        final_fp = ds_dir / fname
        if _shard_ok(final_fp, fname):
            sz_gb = final_fp.stat().st_size / (1024**3)
            print(f"SHARD_PRESENT {idx}/7: {fname} ({sz_gb:.3f} GiB)", flush=True)
            continue
        hf_rel = f"{DEEPSEEK_SUBDIR}/{fname}"
        exp_sz = expected_sizes.get(fname, 0)
        print(f"DOWNLOADING_SHARD {idx}/7: {fname} (expected={exp_sz/(1024**3):.3f} GiB)...", flush=True)
        dl_code = (
            "from huggingface_hub import hf_hub_download; "
            f"p = hf_hub_download(repo_id={DEEPSEEK_REPO!r}, filename={hf_rel!r}, local_dir={str(ds_dir)!r}); "
            "print('DL_OK:', p, flush=True)"
        )
        _run(["python3", "-c", dl_code], env=env)
        nested_fp = ds_dir / DEEPSEEK_SUBDIR / fname
        if nested_fp.is_file() and (not final_fp.is_file() or not _shard_ok(final_fp, fname)):
            os.replace(nested_fp, final_fp)
        if not _shard_ok(final_fp, fname):
            actual = final_fp.stat().st_size if final_fp.is_file() else -1
            raise RuntimeError(f"Shard {idx}/7 missing or size mismatch: actual={actual} expected={exp_sz} at {final_fp}")
        sz_gb = final_fp.stat().st_size / (1024**3)
        free_gb = shutil.disk_usage(ds_dir).free / (1024**3)
        print(f"SHARD_READY {idx}/7: {fname} ({sz_gb:.3f} GiB), disk_free={free_gb:.1f} GiB", flush=True)

    shards = sorted(ds_dir.glob(DEEPSEEK_PATTERN))
    if len(shards) < 7:
        raise RuntimeError(f"Expected 7 DeepSeek shards in {ds_dir}, got {len(shards)}")
    print(f"DEEPSEEK_SHARDS_READY: {len(shards)} shards in {ds_dir}", flush=True)
    return ds_dir


def _fetch_expected_lora_size() -> int:
    """Query HuggingFace API for the exact byte size of DeepSeek-V4.1 Uncensored LoRA GGUF."""
    api_url = f"https://huggingface.co/api/models/{DEEPSEEK_LORA_REPO}?blobs=true"
    req = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        data = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
        for item in data.get("siblings") or []:
            if str(item.get("rfilename") or "") == DEEPSEEK_LORA_REL:
                return int(item.get("size") or 0)
    except Exception:
        pass
    return 0


def ensure_deepseek_lora(ds_dir: Path) -> Path:
    """Download DeepSeek-V4.1-Flash-1214 Uncensored rank-1 LoRA (~428 MB) alongside base shards."""
    ds_dir.mkdir(parents=True, exist_ok=True)
    final_fp = ds_dir / DEEPSEEK_LORA_NAME
    exp_sz = _fetch_expected_lora_size()

    def _lora_ok(fp: Path) -> bool:
        if not fp.is_file():
            return False
        return fp.stat().st_size == exp_sz if exp_sz > 0 else fp.stat().st_size > 100_000_000

    if _lora_ok(final_fp):
        print(f"DEEPSEEK_LORA_PRESENT: {final_fp} ({final_fp.stat().st_size} bytes)", flush=True)
        return final_fp

    _run(["python3", "-m", "pip", "install", "-q", "--upgrade", "huggingface_hub", "hf_transfer"])
    env = _hf_fast_env()
    dl_code = (
        "from huggingface_hub import hf_hub_download; "
        f"p = hf_hub_download(repo_id={DEEPSEEK_LORA_REPO!r}, filename={DEEPSEEK_LORA_REL!r}, local_dir={str(ds_dir)!r}); "
        "print('DL_LORA_OK:', p, flush=True)"
    )
    _run(["python3", "-c", dl_code], env=env)
    nested_fp = ds_dir / DEEPSEEK_LORA_REL
    if nested_fp.is_file() and not _lora_ok(final_fp):
        os.replace(nested_fp, final_fp)
    if not _lora_ok(final_fp):
        actual = final_fp.stat().st_size if final_fp.is_file() else -1
        raise RuntimeError(f"Uncensored LoRA missing or size mismatch: actual={actual} expected={exp_sz} at {final_fp}")
    print(f"DEEPSEEK_LORA_READY: {final_fp} ({final_fp.stat().st_size} bytes)", flush=True)
    return final_fp


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap Luu Van AI v7.0 on Colab G4 / A100.")
    parser.add_argument("--skip-deepseek", action="store_true", help="Install Ollama + Qwen 4 only without downloading 208 GiB DeepSeek shards.")
    parser.add_argument("--start", action="store_true", help="Run /content/luuvan-ai/colab_start_luuvan.py at the end.")
    args = parser.parse_args()

    base = _pick_storage_base()
    gpu_name, vram_mb = _detect_gpu_vram_mb()
    qwen_model, ollama_models_dir, ollama_ctx, ollama_parallel, can_run_ds = _resolve_qwen_profile(vram_mb)
    free_gb = shutil.disk_usage(base).free / (1024**3)
    existing_ds_gb = sum(
        p.stat().st_size for p in (base / "deepseek-v41").glob(DEEPSEEK_PATTERN) if p.is_file()
    ) / (1024**3) if (base / "deepseek-v41").is_dir() else 0.0
    reserved_qwen_gb = (
        36.0
        if (not ollama_models_dir.startswith("/dev/shm") and str(base) != "/mnt/local-scratch")
        else 0.0
    )
    disk_ok_for_ds = (free_gb + existing_ds_gb - reserved_qwen_gb) >= 209.0
    use_deepseek = can_run_ds and (not args.skip_deepseek) and disk_ok_for_ds
    default_engine = "deepseek" if use_deepseek else "ollama"
    if can_run_ds and (not args.skip_deepseek) and (not disk_ok_for_ds):
        print(
            f"DEEPSEEK_SKIPPED_INSUFFICIENT_DISK: base={base} avail={free_gb:.1f} GiB + existing={existing_ds_gb:.1f} GiB < 209 GiB; using Qwen 4 only.",
            flush=True,
        )
    print(
        f"GPU={gpu_name} ({vram_mb} MiB), STORAGE_BASE={base} (free={free_gb:.1f} GiB), "
        f"QWEN={qwen_model}, CTX={ollama_ctx}, PAR={ollama_parallel}, ENGINE={default_engine}",
        flush=True,
    )

    _sync_runtime_env_file(qwen_model, ollama_models_dir, ollama_ctx, ollama_parallel, default_engine)
    os.environ["LUUVAN_QWEN_MODEL"] = qwen_model
    os.environ["OLLAMA_MODELS"] = ollama_models_dir
    os.environ["OLLAMA_CONTEXT_LENGTH"] = ollama_ctx
    os.environ["OLLAMA_NUM_PARALLEL"] = ollama_parallel
    os.environ["LUUVAN_DEFAULT_ENGINE"] = default_engine

    ensure_ollama_and_deps(qwen_model, ollama_models_dir, ollama_ctx, ollama_parallel)
    if use_deepseek:
        ensure_llama_cpp(base)
        ds_dir = ensure_deepseek_shards(base)
        ensure_deepseek_lora(ds_dir)

    if args.start:
        start_py = Path("/content/luuvan-ai/colab_start_luuvan.py")
        if start_py.is_file():
            env = os.environ.copy()
            env["LUUVAN_QWEN_MODEL"] = qwen_model
            env["OLLAMA_MODELS"] = ollama_models_dir
            env["OLLAMA_CONTEXT_LENGTH"] = ollama_ctx
            env["OLLAMA_NUM_PARALLEL"] = ollama_parallel
            env["LUUVAN_DEFAULT_ENGINE"] = default_engine
            _run(["python3", str(start_py), "--engine", default_engine], env=env)

    print("G4_BOOTSTRAP_DONE", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
