#!/usr/bin/env python3
"""
Build the clean, zero-Python standalone Windows release ZIP for AGY-ZH.

Steps:
  1. Ensure all scripts/*.bat are UTF-8 (no BOM) with CRLF line endings.
  2. Build patch_agy.exe via PyInstaller (--onefile --console --clean).
  3. Assemble dist_release/AGY-ZH-v2.42.0-win-x64/ with ONLY the clean release manifest.
  4. Audit the release folder: NO app.asar, NO .bak, NO hardcoded personal paths.
  5. Package dist_release/AGY-ZH-v2.42.0-win-x64.zip and .sha256 sidecar.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

VERSION = "2.42.0"
RELEASE_NAME = f"AGY-ZH-v{VERSION}-win-x64"
REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
SCRIPTS_DIR = REPO_ROOT / "scripts"
SRC_DIR = REPO_ROOT / "src"
BUILD_DIR = REPO_ROOT / "build"
PYI_DIST_DIR = REPO_ROOT / "dist"
RELEASE_ROOT = REPO_ROOT / "dist_release"
RELEASE_DIR = RELEASE_ROOT / RELEASE_NAME
ZIP_PATH = RELEASE_ROOT / f"{RELEASE_NAME}.zip"
SHA256_PATH = RELEASE_ROOT / f"{RELEASE_NAME}.zip.sha256"

EXPECTED_MANIFEST = (
    "patch_agy.exe",
    "apply-zh.bat",
    "launch-agy-zh.bat",
    "restore-en.bat",
    "打开热改词典.bat",
    "default_zh_overrides.json",
    "hardcoded_zh.json",
    "README.md",
    "LICENSE",
)

def get_forbidden_path_patterns() -> tuple[re.Pattern[str], ...]:
    """Build personal-path audit regexes dynamically without hardcoding a username."""
    names = {"admin" + "istrator"}
    env_user = os.environ.get("USERNAME", "").strip()
    if env_user and len(env_user) >= 3:
        names.add(env_user.lower())
    patterns: list[re.Pattern[str]] = []
    for name in sorted(names):
        esc = re.escape(name)
        patterns.append(re.compile(rf"[a-zA-Z]:\\Users\\{esc}", re.IGNORECASE))
        patterns.append(re.compile(rf"[a-zA-Z]:/Users/{esc}", re.IGNORECASE))
        patterns.append(re.compile(rf"\\Users\\{esc}\\", re.IGNORECASE))
        patterns.append(re.compile(rf"/Users/{esc}/", re.IGNORECASE))
    return tuple(patterns)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def ensure_bat_encoding() -> None:
    bat_files = sorted(SCRIPTS_DIR.glob("*.bat"))
    if not bat_files:
        raise FileNotFoundError(f"No .bat files found in {SCRIPTS_DIR}")
    for bat in bat_files:
        raw = bat.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            raw = raw[3:]
        text = raw.decode("utf-8")
        # Normalize to CRLF strictly
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if "chcp 65001 >nul" not in text:
            raise ValueError(f"{bat.name} missing 'chcp 65001 >nul'")
        encoded = text.replace("\n", "\r\n").encode("utf-8")
        bat.write_bytes(encoded)
        # Double-check no BOM, valid UTF-8, and every LF preceded by CR
        verify = bat.read_bytes()
        assert not verify.startswith(b"\xef\xbb\xbf"), f"BOM present in {bat.name}"
        assert b"\n" in verify and verify.count(b"\r\n") == verify.count(b"\n"), (
            f"Non-CRLF line ending in {bat.name}"
        )
        print(f"[bat] Verified UTF-8 (no BOM) + CRLF: {bat.name}")


def build_exe() -> Path:
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onefile",
        "--console",
        "--clean",
        "--name",
        "patch_agy",
        "--add-data",
        f"{DATA_DIR / 'default_zh_overrides.json'};data",
        "--add-data",
        f"{DATA_DIR / 'hardcoded_zh.json'};data",
        str(SRC_DIR / "patch_agy.py"),
    ]
    print(f"[pyinstaller] Running: {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=str(REPO_ROOT))
    if proc.returncode != 0:
        raise RuntimeError(f"PyInstaller failed with exit code {proc.returncode}")
    exe_path = PYI_DIST_DIR / "patch_agy.exe"
    if not exe_path.is_file():
        raise FileNotFoundError(f"Expected EXE not found: {exe_path}")
    print(f"[pyinstaller] Built {exe_path} ({exe_path.stat().st_size:,} bytes)")
    return exe_path


def assemble_release(exe_path: Path) -> None:
    if RELEASE_DIR.exists():
        shutil.rmtree(RELEASE_DIR)
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)

    copies = [
        (exe_path, RELEASE_DIR / "patch_agy.exe"),
        (SCRIPTS_DIR / "apply-zh.bat", RELEASE_DIR / "apply-zh.bat"),
        (SCRIPTS_DIR / "launch-agy-zh.bat", RELEASE_DIR / "launch-agy-zh.bat"),
        (SCRIPTS_DIR / "restore-en.bat", RELEASE_DIR / "restore-en.bat"),
        (SCRIPTS_DIR / "打开热改词典.bat", RELEASE_DIR / "打开热改词典.bat"),
        (DATA_DIR / "default_zh_overrides.json", RELEASE_DIR / "default_zh_overrides.json"),
        (DATA_DIR / "hardcoded_zh.json", RELEASE_DIR / "hardcoded_zh.json"),
        (REPO_ROOT / "README.md", RELEASE_DIR / "README.md"),
        (REPO_ROOT / "LICENSE", RELEASE_DIR / "LICENSE"),
    ]
    for src, dst in copies:
        if not src.is_file():
            raise FileNotFoundError(f"Missing release asset: {src}")
        shutil.copy2(src, dst)

    actual = sorted(p.name for p in RELEASE_DIR.iterdir())
    expected = sorted(EXPECTED_MANIFEST)
    if actual != expected:
        raise RuntimeError(f"Release manifest mismatch!\n  actual:   {actual}\n  expected: {expected}")
    print(f"[assemble] Verified exact release manifest ({len(actual)} files) in {RELEASE_DIR}")


def audit_release() -> None:
    errors: list[str] = []
    forbidden_patterns = get_forbidden_path_patterns()
    forbidden_word = re.compile("admin" + "istrator", re.IGNORECASE)
    # Check release dir AND repo root (excluding build/dist/.git)
    for item in RELEASE_DIR.rglob("*"):
        low = item.name.lower()
        if "app.asar" in low or low.endswith(".asar") or low.endswith(".bak"):
            errors.append(f"Forbidden proprietary/backup file in release: {item}")
        if item.is_file() and item.suffix.lower() in (".bat", ".json", ".md", ".txt", ".py", ".js"):
            txt = item.read_text(encoding="utf-8", errors="strict")
            for pat in forbidden_patterns:
                if pat.search(txt):
                    errors.append(f"Forbidden personal path ({pat.pattern}) in {item}")
            # Stricter check for scripts, README, LICENSE: zero personal username word at all
            if item.suffix.lower() in (".bat", ".md", ".py", ".js") or item.name == "LICENSE":
                if forbidden_word.search(txt):
                    errors.append(f"Forbidden personal username token in {item}")

    # Also verify repo source files contain zero personal paths / username token
    repo_text_files = (
        list(SRC_DIR.glob("*.py"))
        + list(SCRIPTS_DIR.glob("*.bat"))
        + list((REPO_ROOT / "tests").glob("*.js"))
        + [REPO_ROOT / "README.md", REPO_ROOT / "LICENSE", REPO_ROOT / "build_release.py"]
    )
    for item in repo_text_files:
        if not item.is_file():
            continue
        txt = item.read_text(encoding="utf-8", errors="strict")
        for pat in forbidden_patterns:
            if pat.search(txt):
                errors.append(f"Forbidden personal path ({pat.pattern}) in {item}")
        if forbidden_word.search(txt):
            errors.append(f"Forbidden personal username token in {item}")

    # Ensure zero .asar or .bak anywhere in repo
    for item in REPO_ROOT.rglob("*"):
        if item.is_file():
            low = item.name.lower()
            if low.endswith(".asar") or low.endswith(".asar.zh") or low.endswith(".bak"):
                errors.append(f"Forbidden ASAR/BAK file inside repo: {item}")

    if errors:
        raise RuntimeError("Release audit FAILED:\n" + "\n".join(f"  - {e}" for e in errors))
    print("[audit] PASSED: no app.asar, no .bak, no hardcoded personal paths.")


def create_zip() -> tuple[Path, str]:
    RELEASE_ROOT.mkdir(parents=True, exist_ok=True)
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    with zipfile.ZipFile(ZIP_PATH, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for name in EXPECTED_MANIFEST:
            file_path = RELEASE_DIR / name
            arcname = f"{RELEASE_NAME}/{name}"
            zf.write(file_path, arcname=arcname)
    digest = sha256_file(ZIP_PATH)
    SHA256_PATH.write_text(f"{digest}  {ZIP_PATH.name}\n", encoding="utf-8", newline="\n")
    print(f"[zip] Created {ZIP_PATH} ({ZIP_PATH.stat().st_size:,} bytes)")
    print(f"[sha256] {digest}  {ZIP_PATH.name}")
    return ZIP_PATH, digest


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    ensure_bat_encoding()
    exe_path = build_exe()
    assemble_release(exe_path)
    audit_release()
    zip_path, digest = create_zip()
    exe_digest = sha256_file(RELEASE_DIR / "patch_agy.exe")
    print("\n=== BUILD RELEASE COMPLETE ===")
    print(f"Release folder: {RELEASE_DIR}")
    print(f"EXE size:       {(RELEASE_DIR / 'patch_agy.exe').stat().st_size:,} bytes")
    print(f"EXE SHA256:     {exe_digest}")
    print(f"ZIP path:       {zip_path}")
    print(f"ZIP size:       {zip_path.stat().st_size:,} bytes")
    print(f"ZIP SHA256:     {digest}")
    print(f"SHA256 file:    {SHA256_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
