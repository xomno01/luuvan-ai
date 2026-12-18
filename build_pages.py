"""Stage clean Cloudflare Pages assets into dist/ without touching .hallmark/."""

from __future__ import annotations

from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent
PUBLIC_DIR = ROOT / "public"
DIST_DIR = ROOT / "dist"

ALLOWED_FILES = (
    "index.html",
    "styles.css",
    "studio.css",
    "tokens.css",
    "base.css",
    "app.js",
    "vantage_lidar.js",
    "motion.js",
    "markdown.js",
    "ide.js",
    "browser_panel.js",
    "dot_panel.js",
    "harness_ui.js",
    "shield/index.html",
    "shield/tokens.css",
    "shield/dashboard.css",
    "shield/dashboard.js",
    "vendor/codemirror.bundle.js",
    "vendor/codemirror.bundle.css",
    "_headers",
)


def main() -> None:
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    for name in ALLOWED_FILES:
        src = PUBLIC_DIR / name
        if not src.is_file():
            raise FileNotFoundError(f"Missing required asset: {src}")
        dst = DIST_DIR / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    if (DIST_DIR / ".hallmark").exists():
        raise RuntimeError("Refusing to leave .hallmark inside dist/")

    staged = sorted(
        p.relative_to(DIST_DIR).as_posix()
        for p in DIST_DIR.rglob("*")
        if p.is_file()
    )
    if set(staged) != set(ALLOWED_FILES):
        raise RuntimeError(f"Unexpected entries in dist/: {staged}")

    for name in ALLOWED_FILES:
        size = (DIST_DIR / name).stat().st_size
        print(f"STAGED dist/{name}: {size} bytes")


if __name__ == "__main__":
    main()
