# -*- coding: utf-8 -*-
"""Deterministic 1080p Keynote video renderer using Playwright + ffmpeg.

Usage:
  python render_video.py --preview   # Render 7 keyframe PNGs for visual QA
  python render_video.py --render    # Render full 2160-frame 1080p30 MP4 with BGM
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

VIDEO_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = VIDEO_DIR.parent
SCENE_HTML = VIDEO_DIR / "scene.html"
BGM_WAV = VIDEO_DIR / "bgm.wav"
PREVIEW_DIR = VIDEO_DIR / "preview_frames"
OUTPUT_MP4 = PROJECT_ROOT / "dist_release" / "AGY-ZH-Intro-1080p.mp4"

WIDTH = 1920
HEIGHT = 1080
FPS = 30
DURATION = 72.0
TOTAL_FRAMES = int(round(DURATION * FPS))  # 2160

PREVIEW_TIMESTAMPS = [6.0, 14.5, 25.5, 38.5, 50.0, 59.5, 68.0]


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def find_browser_executable(default_path: str) -> str | None:
    if default_path and Path(default_path).exists():
        return default_path
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        pw_dir = Path(local_app) / "ms-playwright"
        if pw_dir.exists():
            # Prefer full chrome.exe (accurate font rendering) then headless shell
            for pattern in (
                "chromium-*/chrome-win64/chrome.exe",
                "chromium_headless_shell-*/chrome-headless-shell-win64/chrome-headless-shell.exe",
            ):
                matches = sorted(pw_dir.glob(pattern), reverse=True)
                if matches:
                    return str(matches[0])
    for candidate in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ):
        if Path(candidate).exists():
            return candidate
    return None


def open_scene_page(p):
    launch_kwargs = {
        "headless": True,
        "args": [
            "--disable-gpu-sandbox",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--font-render-hinting=medium",
        ],
    }
    exe_path = find_browser_executable(p.chromium.executable_path)
    if exe_path:
        launch_kwargs["executable_path"] = exe_path
    browser = p.chromium.launch(**launch_kwargs)
    context = browser.new_context(
        viewport={"width": WIDTH, "height": HEIGHT},
        device_scale_factor=1,
        locale="zh-CN",
    )
    page = context.new_page()

    errors: list[str] = []
    console_errors: list[str] = []

    page.on("pageerror", lambda exc: errors.append(f"PAGEERROR: {exc}"))
    page.on(
        "console",
        lambda msg: console_errors.append(f"CONSOLE[{msg.type}]: {msg.text}")
        if msg.type == "error"
        else None,
    )

    # Enforce 100% offline deterministic rendering (block any external fetch)
    def handle_route(route):
        url = route.request.url
        if url.startswith("file://") or url.startswith("data:") or url.startswith("about:"):
            route.continue_()
        else:
            errors.append(f"BLOCKED EXTERNAL REQUEST: {url}")
            route.abort()

    page.route("**/*", handle_route)

    scene_uri = SCENE_HTML.as_uri()
    page.goto(scene_uri, wait_until="load")
    page.wait_for_function("typeof window.renderAt === 'function'", timeout=10_000)
    # Wait briefly for local font metrics to settle
    page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
    return browser, page, errors, console_errors


def assert_no_errors(errors: list[str], console_errors: list[str]) -> None:
    combined = errors + console_errors
    if combined:
        print("ERRORS DETECTED:", file=sys.stderr)
        for item in combined:
            print(f"  - {item}", file=sys.stderr)
        raise RuntimeError(f"Page reported {len(combined)} error(s).")


def run_preview() -> None:
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Rendering {len(PREVIEW_TIMESTAMPS)} preview keyframes from {SCENE_HTML} ...")
    with sync_playwright() as p:
        browser, page, errors, console_errors = open_scene_page(p)
        try:
            saved_paths: list[Path] = []
            for idx, t in enumerate(PREVIEW_TIMESTAMPS, start=1):
                page.evaluate(
                    "t => { window.renderAt(t); }",
                    float(t),
                )
                # Ensure two animation ticks for layout/paint commit
                page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                out_path = PREVIEW_DIR / f"scene_{idx}.png"
                page.screenshot(path=str(out_path), type="png", animations="allow")
                size_kb = out_path.stat().st_size / 1024.0
                print(f"  [{idx}/{len(PREVIEW_TIMESTAMPS)}] t={t:5.1f}s -> {out_path} ({size_kb:.1f} KB)")
                saved_paths.append(out_path)
            assert_no_errors(errors, console_errors)
            print("Preview complete: 0 console errors, 0 page errors, 0 external fetches.")
        finally:
            browser.close()


def ensure_bgm() -> None:
    if BGM_WAV.exists() and BGM_WAV.stat().st_size > 100_000:
        return
    print("bgm.wav missing — running generate_bgm.py ...")
    subprocess.run([sys.executable, str(VIDEO_DIR / "generate_bgm.py")], check=True)


def run_render() -> None:
    ensure_bgm()
    OUTPUT_MP4.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    print(f"Using ffmpeg: {ffmpeg_exe}")
    print(f"Rendering {TOTAL_FRAMES} frames ({DURATION:.1f}s @ {FPS}fps, {WIDTH}x{HEIGHT}) -> {OUTPUT_MP4}")

    cmd = [
        ffmpeg_exe,
        "-y",
        "-f", "image2pipe",
        "-vcodec", "png",
        "-framerate", str(FPS),
        "-i", "-",
        "-i", str(BGM_WAV),
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-crf", "17",
        "-preset", "medium",
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        "-movflags", "+faststart",
        str(OUTPUT_MP4),
    ]

    t0 = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None

    next_pct = 10
    with sync_playwright() as p:
        browser, page, errors, console_errors = open_scene_page(p)
        try:
            for frame_idx in range(TOTAL_FRAMES):
                t = frame_idx / FPS
                page.evaluate("t => { window.renderAt(t); }", t)
                png_bytes = page.screenshot(type="png", animations="allow")
                try:
                    proc.stdin.write(png_bytes)
                except BrokenPipeError:
                    break

                pct = int(((frame_idx + 1) * 100) / TOTAL_FRAMES)
                if pct >= next_pct or frame_idx == TOTAL_FRAMES - 1:
                    elapsed = time.monotonic() - t0
                    fps_eff = (frame_idx + 1) / max(elapsed, 1e-6)
                    eta = (TOTAL_FRAMES - frame_idx - 1) / max(fps_eff, 1e-6)
                    print(f"  Progress: {pct:3d}% ({frame_idx + 1}/{TOTAL_FRAMES}) | {fps_eff:.1f} fps | elapsed {elapsed:.1f}s | ETA {eta:.1f}s", flush=True)
                    while next_pct <= pct:
                        next_pct += 10
            assert_no_errors(errors, console_errors)
        finally:
            browser.close()
            try:
                proc.stdin.close()
            except Exception:
                pass

    stderr_bytes = proc.stderr.read() if proc.stderr is not None else b""
    ret = proc.wait()
    if ret != 0:
        err_text = stderr_bytes.decode("utf-8", errors="replace")[-2000:]
        raise RuntimeError(f"ffmpeg exited with code {ret}:\n{err_text}")

    total_time = time.monotonic() - t0
    size_mb = os.path.getsize(OUTPUT_MP4) / (1024 * 1024)
    print(f"Render complete in {total_time:.1f}s: {OUTPUT_MP4} ({size_mb:.2f} MB)")


def main() -> None:
    configure_stdio()
    parser = argparse.ArgumentParser(description="AGY-ZH Keynote promo renderer")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview", action="store_true", help="Render 7 PNG preview keyframes")
    mode.add_argument("--render", action="store_true", help="Render full 1080p30 MP4 with BGM")
    args = parser.parse_args()

    if args.preview:
        run_preview()
    elif args.render:
        run_render()


if __name__ == "__main__":
    main()
