#!/usr/bin/env python3
"""
Upgrade-resilient dynamic Chinese localization patcher for Antigravity Electron ASAR.

Layers:
  1. dist/main.js  — Loopback-only hot-reload i18n override server (127.0.0.1:0)
                     intercepting /i18n/en.json -> /i18n/zh-CN.json + bundled defaults
                     + live %APPDATA%/Antigravity/agy-zh-overrides.json, plus safe
                     dialog/tray/quit string localization.
  2. dist/preload.js — Slim, zero-misfire <html lang="zh-CN"> lock with MutationObserver
                     recovery, verified multi-word hardcoded fallback + strict anchored
                     regex rules, and full physical immunity for code/editor/prose/inputs.
  3. All 15 local core Electron modules — Resilient anchor-based localization preserving
                     all functional IDs, roles, actions, and MenuUpdateStep enums.
  4. Metadata & defaults — Injects dist/zh_overrides_default.json and
                     dist/.agy_zh_patch_meta.json (patch_schema: 2).

Strictly read-only on the live Antigravity install directory; refuses to write --output
to --source or anywhere inside the live Antigravity install directory.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

BLOCK_SIZE = 4 * 1024 * 1024  # 4 MiB (Electron ASAR integrity spec)
PATCH_SCHEMA = 2

def default_install_dir() -> Path:
    env_dir = os.environ.get("AGY_INSTALL_DIR", "").strip()
    if env_dir:
        return Path(env_dir)
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        return Path(local_app_data) / "Programs" / "antigravity"
    return Path.home() / "AppData" / "Local" / "Programs" / "antigravity"


def default_source() -> Path:
    return default_install_dir() / "resources" / "app.asar"


def default_output() -> Path:
    return Path(tempfile.gettempdir()) / "agy-zh-build" / "app.asar.zh"


def resolve_bundled_data(filename: str) -> Path:
    """Resolve bundled JSON resources for both source repo and PyInstaller frozen EXE."""
    candidates: List[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / filename)
        candidates.append(exe_dir / "data" / filename)
    else:
        candidates.append(Path(__file__).resolve().parent.parent / "data" / filename)
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        mp = Path(meipass)
        candidates.append(mp / "data" / filename)
        candidates.append(mp / filename)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


DEFAULT_SOURCE_ASAR = default_source()
DEFAULT_OUTPUT_ASAR = default_output()
DEFAULT_OVERRIDES_JSON = resolve_bundled_data("default_zh_overrides.json")
DEFAULT_HARDCODED_JSON = resolve_bundled_data("hardcoded_zh.json")

META_REL_PATH = "dist/.agy_zh_patch_meta.json"
BUNDLED_OVERRIDES_REL_PATH = "dist/zh_overrides_default.json"

CORE_15_FILES = (
    "dist/main.js",
    "dist/preload.js",
    "dist/menu.js",
    "dist/tray.js",
    "dist/ipcHandlers.js",
    "dist/customWindowControls.js",
    "dist/updater.js",
    "dist/provisionSplash.js",
    "dist/wsl.js",
    "dist/ideInstall/wizardHtml.js",
    "dist/deviceChooser.js",
    "dist/webviewPopupSecurity.js",
    "dist/computer/computerTray.js",
    "dist/computer/desktopTrayController.js",
    "dist/languageServer.js",
)

# Normalized single tokens / ambiguous terms that must NEVER be placed in the
# global preload DOM exact-match dictionary.
AMBIGUOUS_DENYLIST = frozenset(
    {
        "plan",
        "run",
        "open",
        "close",
        "review",
        "high",
        "low",
        "fast",
        "active",
        "default",
        "clear",
        "back",
        "next",
        "no",
        "yes",
        "ok",
        "cancel",
        "stop",
        "start",
        "undo",
        "redo",
        "cut",
        "copy",
        "paste",
        "delete",
        "remove",
        "edit",
        "view",
        "file",
        "help",
        "save",
        "load",
        "add",
        "new",
        "quit",
        "exit",
        "done",
        "skip",
        "more",
        "less",
        "all",
        "none",
        "auto",
        "off",
        "on",
        "true",
        "false",
        "error",
        "info",
        "warn",
        "warning",
        "debug",
        "log",
        "logs",
        "diff",
        "hub",
        "agent",
        "agents",
        "skill",
        "skills",
        "swarm",
        "mcp",
        "wsl",
        "ssh",
        "code",
        "text",
        "name",
        "type",
        "mode",
        "step",
        "task",
        "tasks",
        "work",
        "working",
        "idle",
        "ready",
        "busy",
        "send",
        "fork",
        "pin",
        "unpin",
        "split",
        "reset",
        "apply",
        "retry",
        "allow",
        "deny",
        "accept",
        "reject",
        "approve",
        "ignore",
        "export",
        "import",
        "search",
        "filter",
        "sort",
        "refresh",
        "reload",
        "rename",
        "archive",
        "resolve",
        "snooze",
        "forward",
        "inspect",
        "print",
        "settings",
        "status",
        "output",
        "input",
        "model",
        "models",
        "branch",
        "commit",
        "merge",
        "push",
        "pull",
        "clone",
        "fetch",
        "test",
        "tests",
        "build",
        "clean",
        "patch",
        "update",
        "updates",
        "install",
        "home",
        "inbox",
        "tools",
        "files",
        "media",
        "notes",
        "share",
    }
)


def configure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def compute_integrity(data: bytes) -> Dict[str, Any]:
    whole_hash = hashlib.sha256(data).hexdigest()
    if len(data) <= BLOCK_SIZE:
        blocks = [whole_hash]
    else:
        blocks = [
            hashlib.sha256(data[i : i + BLOCK_SIZE]).hexdigest()
            for i in range(0, len(data), BLOCK_SIZE)
        ]
    return {
        "algorithm": "SHA256",
        "hash": whole_hash,
        "blockSize": BLOCK_SIZE,
        "blocks": blocks,
    }


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def encode_pickle_header(header: Dict[str, Any]) -> Tuple[bytes, int, int]:
    json_bytes = json.dumps(
        header, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    json_len = len(json_bytes)
    pad_len = (4 - (json_len % 4)) % 4
    header_payload_size = 4 + json_len + pad_len
    header_pickle_size = 4 + header_payload_size
    prefix = struct.pack(
        "<IIII", 4, header_pickle_size, header_payload_size, json_len
    )
    framed = prefix + json_bytes + (b"\x00" * pad_len)
    if len(framed) != 8 + header_pickle_size:
        raise AssertionError("Internal pickle framing length mismatch")
    return framed, json_len, pad_len


def read_asar_header(
    asar_path: Path,
) -> Tuple[Dict[str, Any], int, Dict[str, int]]:
    file_size = asar_path.stat().st_size
    with asar_path.open("rb") as f:
        prefix = f.read(16)
        if len(prefix) != 16:
            raise ValueError(
                f"{asar_path}: file too small ({file_size} bytes) for ASAR header"
            )
        (
            size_pickle_payload_size,
            header_pickle_size,
            header_payload_size,
            json_len,
        ) = struct.unpack("<IIII", prefix)
        if size_pickle_payload_size != 4:
            raise ValueError(
                f"{asar_path}: invalid outer pickle payload size {size_pickle_payload_size}"
            )
        pad_len = (4 - (json_len % 4)) % 4
        expected_payload_size = 4 + json_len + pad_len
        expected_pickle_size = 4 + expected_payload_size
        if header_payload_size != expected_payload_size:
            raise ValueError(
                f"{asar_path}: header_payload_size={header_payload_size} != expected {expected_payload_size}"
            )
        if header_pickle_size != expected_pickle_size:
            raise ValueError(
                f"{asar_path}: header_pickle_size={header_pickle_size} != expected {expected_pickle_size}"
            )
        json_bytes = f.read(json_len)
        if len(json_bytes) != json_len:
            raise ValueError(
                f"{asar_path}: truncated JSON header ({len(json_bytes)}/{json_len})"
            )
        pad_bytes = f.read(pad_len)
        if len(pad_bytes) != pad_len or pad_bytes != (b"\x00" * pad_len):
            raise ValueError(f"{asar_path}: invalid alignment padding {pad_bytes!r}")
        header = json.loads(json_bytes.decode("utf-8"))
        if not isinstance(header, dict) or not isinstance(header.get("files"), dict):
            raise ValueError(f"{asar_path}: header JSON missing top-level 'files'")
        data_start = 8 + header_pickle_size
    return header, data_start, {
        "file_size": file_size,
        "header_pickle_size": header_pickle_size,
        "header_payload_size": header_payload_size,
        "json_len": json_len,
        "pad_len": pad_len,
        "data_start": data_start,
    }


def collect_entries(
    header: Dict[str, Any],
) -> Tuple[
    List[Tuple[str, Dict[str, Any]]],
    Dict[str, Dict[str, Any]],
    Dict[str, Dict[str, Any]],
]:
    packed_files: List[Tuple[str, Dict[str, Any]]] = []
    unpacked_entries: Dict[str, Dict[str, Any]] = {}
    link_entries: Dict[str, Dict[str, Any]] = {}

    def walk(node: Dict[str, Any], prefix: str, parent_unpacked: bool) -> None:
        files_map = node.get("files")
        if not isinstance(files_map, dict):
            return
        for name, entry in files_map.items():
            rel = f"{prefix}/{name}" if prefix else name
            is_unpacked = parent_unpacked or bool(entry.get("unpacked"))
            if "files" in entry:
                walk(entry, rel, is_unpacked)
            elif "link" in entry:
                link_entries[rel] = entry
            elif is_unpacked:
                unpacked_entries[rel] = entry
            else:
                packed_files.append((rel, entry))

    walk(header, "", bool(header.get("unpacked")))
    return packed_files, unpacked_entries, link_entries


def lookup_header_entry(
    header: Dict[str, Any], rel_path: str
) -> Optional[Dict[str, Any]]:
    parts = [p for p in rel_path.split("/") if p]
    node: Any = header
    for part in parts:
        files_map = node.get("files") if isinstance(node, dict) else None
        if not isinstance(files_map, dict) or part not in files_map:
            return None
        node = files_map[part]
    return node if isinstance(node, dict) else None


def ensure_header_entry(header: Dict[str, Any], rel_path: str) -> Dict[str, Any]:
    parts = [p for p in rel_path.split("/") if p]
    node = header
    for part in parts[:-1]:
        files_map = node.setdefault("files", {})
        if part not in files_map or "files" not in files_map[part]:
            files_map[part] = {"files": {}}
        node = files_map[part]
    files_map = node.setdefault("files", {})
    leaf = files_map.get(parts[-1])
    if not isinstance(leaf, dict) or "files" in leaf:
        leaf = {}
        files_map[parts[-1]] = leaf
    return leaf


def read_asar_entry_bytes(
    asar_path: Path, data_start: int, entry: Dict[str, Any]
) -> bytes:
    if entry.get("unpacked") or "files" in entry or "link" in entry:
        raise ValueError("Entry is not a packed file")
    off = int(entry["offset"])
    size = int(entry["size"])
    with asar_path.open("rb") as f:
        f.seek(data_start + off)
        data = f.read(size)
    if len(data) != size:
        raise ValueError(f"Truncated read: expected {size}, got {len(data)}")
    return data


def assert_safe_output_path(source_asar: Path, output_asar: Path) -> None:
    src_resolved = source_asar.resolve()
    out_resolved = output_asar.resolve()
    if out_resolved == src_resolved:
        raise ValueError(f"Refusing to overwrite source ASAR directly: {out_resolved}")

    protected_roots: List[Path] = []
    if src_resolved.parent.name.lower() == "resources":
        protected_roots.append(src_resolved.parent.parent.resolve())
    try:
        protected_roots.append(default_install_dir().resolve())
    except Exception:
        pass

    for root in protected_roots:
        try:
            out_resolved.relative_to(root)
        except ValueError:
            continue
        raise ValueError(
            f"Refusing to write inside live Antigravity install directory ({root}): {out_resolved}"
        )


# ---------------------------------------------------------------------------
# Fast header-only --check-patched
# ---------------------------------------------------------------------------


def check_patched(source_asar: Path) -> int:
    """
    Fast header-only check of source_asar.
    Exit codes:
      0 = patched (dist/.agy_zh_patch_meta.json exists, patch_schema == 2,
          and app_version == package.json.version)
      2 = unpatched / auto-updated / schema mismatch
      1 = error (missing file, corrupt header, etc.)
    """
    if not source_asar.is_file():
        print(f"[check-patched] ERROR: ASAR not found: {source_asar}", file=sys.stderr)
        return 1
    try:
        header, data_start, _ = read_asar_header(source_asar)
        pkg_entry = lookup_header_entry(header, "package.json")
        if pkg_entry is None:
            print("[check-patched] ERROR: package.json missing in ASAR", file=sys.stderr)
            return 1
        meta_entry = lookup_header_entry(header, META_REL_PATH)
        if meta_entry is None:
            print("[check-patched] UNPATCHED: missing patch metadata")
            return 2

        with source_asar.open("rb") as f:
            f.seek(data_start + int(pkg_entry["offset"]))
            pkg_raw = f.read(int(pkg_entry["size"]))
            f.seek(data_start + int(meta_entry["offset"]))
            meta_raw = f.read(int(meta_entry["size"]))

        pkg = json.loads(pkg_raw.decode("utf-8"))
        meta = json.loads(meta_raw.decode("utf-8"))
        app_version = str(pkg.get("version", ""))
        meta_version = str(meta.get("app_version", ""))
        meta_schema = meta.get("patch_schema")

        if meta_schema != PATCH_SCHEMA:
            print(
                f"[check-patched] MISMATCH: patch_schema={meta_schema} != {PATCH_SCHEMA}"
            )
            return 2
        if not app_version or meta_version != app_version:
            print(
                f"[check-patched] MISMATCH: meta app_version={meta_version!r} != package.json version={app_version!r}"
            )
            return 2

        print(
            f"[check-patched] PATCHED: v{app_version} (patch_schema={meta_schema}, "
            f"overrides={meta.get('override_count', 0)}, hardcoded={meta.get('hardcoded_count', 0)})"
        )
        return 0
    except Exception as exc:
        print(f"[check-patched] ERROR: {exc}", file=sys.stderr)
        return 1


# ---------------------------------------------------------------------------
# Override & Hardcoded JSON loaders
# ---------------------------------------------------------------------------


def load_overrides_payload(path: Path) -> Tuple[Dict[str, Any], int]:
    """Load default_zh_overrides.json (gracefully falling back to empty if missing)."""
    if not path.is_file():
        return {"_meta": {"note": "stub defaults (file not yet populated)"}, "overrides": {}}, 0
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError(f"Overrides file must be a JSON object: {path}")
    if "overrides" in raw and isinstance(raw["overrides"], dict):
        count = sum(1 for k in raw["overrides"] if not str(k).startswith("_"))
        return raw, count
    count = sum(1 for k in raw if not str(k).startswith("_"))
    return {"_meta": {}, "overrides": raw}, count


def load_filtered_hardcoded(path: Path) -> Tuple[Dict[str, str], List[str]]:
    """
    Load hardcoded_zh.json and strictly filter out single-word / ambiguous keys.
    Returns (filtered_map, dropped_keys).
    """
    if not path.is_file():
        return {}, []
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError(f"Hardcoded JSON file must be a JSON object: {path}")

    source_map: Dict[str, Any]
    for wrapper in ("entries", "hardcoded", "exact"):
        if wrapper in raw and isinstance(raw[wrapper], dict):
            source_map = raw[wrapper]
            break
    else:
        source_map = raw

    filtered: Dict[str, str] = {}
    dropped: List[str] = []
    for k, v in source_map.items():
        if not isinstance(k, str) or k.startswith("_"):
            continue
        if not isinstance(v, str) or not v.strip():
            continue
        ks = k.strip()
        # Enforce multi-word only & block ambiguous tokens.
        norm_alpha = re.sub(r"[^a-zA-Z]+", "", ks).lower()
        if len(ks) < 4 or (" " not in ks) or (norm_alpha in AMBIGUOUS_DENYLIST):
            dropped.append(ks)
            continue
        filtered[ks] = v
    return filtered, dropped


# ---------------------------------------------------------------------------
# Layer 1: dist/main.js loopback hot-reload override server + safe strings
# ---------------------------------------------------------------------------

MAIN_JS_HOOK_BLOCK = r"""    // __AGY_ZH_OVERRIDE_SERVER_START__
    if (process.env.AGY_ZH_DISABLED !== '1' &&
        electron_1.session?.defaultSession?.webRequest?.onBeforeRequest) {
        (function initAgyZhI18nOverride() {
            const zhHttp = require('http');
            const zhHttps = require('https');
            const zhFs = require('fs');
            const zhPath = require('path');
            const ALLOWED_ORIGINS = new Set([
                'http://127.0.0.1',
                'http://localhost',
                'https://antigravity.static.usercontent.goog',
                'https://www.gstatic.com',
            ]);
            const FILTER_URLS = [
                'http://127.0.0.1:*/i18n/en.json*',
                'http://localhost:*/i18n/en.json*',
                'https://antigravity.static.usercontent.goog/*/i18n/en.json*',
                'https://www.gstatic.com/*/i18n/en.json*',
            ];
            const MAX_UPSTREAM_BYTES = 16 * 1024 * 1024;
            const UPSTREAM_TIMEOUT_MS = 2500;
            function validateAndRewriteSrc(rawSrc) {
                if (typeof rawSrc !== 'string' || !rawSrc) {
                    return null;
                }
                let parsed;
                try {
                    parsed = new URL(rawSrc);
                }
                catch {
                    return null;
                }
                if (parsed.username || parsed.password) {
                    return null;
                }
                const originBase = `${parsed.protocol}//${parsed.hostname}`;
                if (!ALLOWED_ORIGINS.has(originBase)) {
                    return null;
                }
                if (parsed.protocol === 'https:' && parsed.port && parsed.port !== '443') {
                    return null;
                }
                if (!parsed.pathname.endsWith('/i18n/en.json')) {
                    return null;
                }
                parsed.pathname =
                    parsed.pathname.slice(0, -'/i18n/en.json'.length) + '/i18n/zh-CN.json';
                parsed.hash = '';
                return parsed.toString();
            }
            function readJsonFileSafe(filePath) {
                try {
                    if (!filePath || !zhFs.existsSync(filePath)) {
                        return null;
                    }
                    const raw = zhFs.readFileSync(filePath, 'utf8').replace(/^\uFEFF/, '');
                    const parsed = JSON.parse(raw);
                    return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
                        ? parsed
                        : null;
                }
                catch {
                    return null;
                }
            }
            function applyOverrides(catalog, rawOverrides) {
                if (!rawOverrides || typeof rawOverrides !== 'object') {
                    return catalog;
                }
                const map = (rawOverrides.overrides &&
                    typeof rawOverrides.overrides === 'object' &&
                    !Array.isArray(rawOverrides.overrides))
                    ? rawOverrides.overrides
                    : rawOverrides;
                for (const key of Object.keys(map)) {
                    if (key.startsWith('_')) {
                        continue;
                    }
                    const val = map[key];
                    const existing = catalog[key];
                    if (typeof val === 'string') {
                        if (existing && typeof existing === 'object' && !Array.isArray(existing)) {
                            catalog[key] = Object.assign({}, existing, { message: val });
                        }
                        else {
                            catalog[key] = { message: val };
                        }
                    }
                    else if (val && typeof val === 'object' && !Array.isArray(val) && typeof val.message === 'string') {
                        const base = (existing && typeof existing === 'object' && !Array.isArray(existing))
                            ? existing
                            : {};
                        const next = Object.assign({}, base, { message: val.message });
                        if (val.placeholders && typeof val.placeholders === 'object') {
                            next.placeholders = val.placeholders;
                        }
                        catalog[key] = next;
                    }
                }
                return catalog;
            }
            function fetchUpstream(zhUrl, callback) {
                const client = zhUrl.startsWith('https://') ? zhHttps : zhHttp;
                let done = false;
                const finish = (err, text) => {
                    if (done) {
                        return;
                    }
                    done = true;
                    callback(err, text);
                };
                let req;
                try {
                    req = client.get(zhUrl, {
                        headers: {
                            'Accept': 'application/json',
                            'Accept-Encoding': 'identity',
                        },
                        timeout: UPSTREAM_TIMEOUT_MS,
                    }, (upstreamRes) => {
                        const code = upstreamRes.statusCode || 0;
                        if (code < 200 || code >= 300) {
                            upstreamRes.resume();
                            finish(new Error(`upstream status ${code}`));
                            return;
                        }
                        const chunks = [];
                        let total = 0;
                        upstreamRes.on('data', (chunk) => {
                            total += chunk.length;
                            if (total > MAX_UPSTREAM_BYTES) {
                                req.destroy();
                                finish(new Error('upstream payload too large'));
                                return;
                            }
                            chunks.push(chunk);
                        });
                        upstreamRes.on('end', () => {
                            finish(null, Buffer.concat(chunks).toString('utf8'));
                        });
                        upstreamRes.on('error', (err) => finish(err));
                    });
                }
                catch (err) {
                    finish(err);
                    return;
                }
                req.on('timeout', () => {
                    req.destroy();
                    finish(new Error('upstream timeout'));
                });
                req.on('error', (err) => finish(err));
            }
            const bundledDefaultsPath = zhPath.join(__dirname, 'zh_overrides_default.json');
            const getUserOverridesPath = () => {
                try {
                    return zhPath.join(electron_1.app.getPath('userData'), 'agy-zh-overrides.json');
                }
                catch {
                    return '';
                }
            };
            let overridePort = 0;
            const server = zhHttp.createServer((req, res) => {
                if (req.method !== 'GET') {
                    res.writeHead(405, { 'Content-Type': 'application/json; charset=utf-8' });
                    res.end('{"error":"method_not_allowed"}');
                    return;
                }
                let reqUrl;
                try {
                    reqUrl = new URL(req.url || '/', 'http://127.0.0.1');
                }
                catch {
                    res.writeHead(400, { 'Content-Type': 'application/json; charset=utf-8' });
                    res.end('{"error":"bad_request"}');
                    return;
                }
                if (reqUrl.pathname !== '/i18n-zh') {
                    res.writeHead(404, { 'Content-Type': 'application/json; charset=utf-8' });
                    res.end('{"error":"not_found"}');
                    return;
                }
                const zhUrl = validateAndRewriteSrc(reqUrl.searchParams.get('src') || '');
                if (!zhUrl) {
                    res.writeHead(400, { 'Content-Type': 'application/json; charset=utf-8' });
                    res.end('{"error":"invalid_src"}');
                    return;
                }
                fetchUpstream(zhUrl, (err, bodyText) => {
                    if (err || typeof bodyText !== 'string') {
                        res.writeHead(302, {
                            'Location': zhUrl,
                            'Cache-Control': 'no-store',
                            'Access-Control-Allow-Origin': '*',
                        });
                        res.end();
                        return;
                    }
                    let catalog;
                    try {
                        catalog = JSON.parse(bodyText.replace(/^\uFEFF/, ''));
                        if (!catalog || typeof catalog !== 'object' || Array.isArray(catalog)) {
                            throw new Error('catalog not object');
                        }
                    }
                    catch {
                        res.writeHead(302, {
                            'Location': zhUrl,
                            'Cache-Control': 'no-store',
                            'Access-Control-Allow-Origin': '*',
                        });
                        res.end();
                        return;
                    }
                    // Fresh read from disk on every request enables instant hot-reload.
                    applyOverrides(catalog, readJsonFileSafe(bundledDefaultsPath));
                    applyOverrides(catalog, readJsonFileSafe(getUserOverridesPath()));
                    const payload = Buffer.from(JSON.stringify(catalog), 'utf8');
                    res.writeHead(200, {
                        'Content-Type': 'application/json; charset=utf-8',
                        'Content-Length': String(payload.length),
                        'Cache-Control': 'no-store',
                        'Access-Control-Allow-Origin': '*',
                    });
                    res.end(payload);
                });
            });
            server.on('error', () => {
                overridePort = 0;
            });
            server.listen(0, '127.0.0.1', () => {
                const addr = server.address();
                overridePort = addr && typeof addr === 'object' && addr.port ? addr.port : 0;
            });
            if (typeof server.unref === 'function') {
                server.unref();
            }
            electron_1.session.defaultSession.webRequest.onBeforeRequest({ urls: FILTER_URLS }, (details, callback) => {
                const url = typeof details?.url === 'string' ? details.url : '';
                if (!url || url.includes('/i18n-zh?')) {
                    callback({});
                    return;
                }
                if (overridePort > 0) {
                    callback({
                        redirectURL: `http://127.0.0.1:${overridePort}/i18n-zh?src=${encodeURIComponent(url)}`,
                    });
                    return;
                }
                callback({
                    redirectURL: url.replace('/i18n/en.json', '/i18n/zh-CN.json'),
                });
            });
        })();
    }
    // __AGY_ZH_OVERRIDE_SERVER_END__"""


# ---------------------------------------------------------------------------
# Layer 2: dist/preload.js slim zero-misfire localization + immunity
# ---------------------------------------------------------------------------

def build_preload_block(hardcoded_map: Dict[str, str]) -> str:
    entries_json = json.dumps(hardcoded_map, ensure_ascii=False, indent=2)
    return f"""
// __AGY_ZH_PRELOAD_START__
(function installZhLocalization() {{
    if (globalThis.__AGY_ZH_PRELOAD_INSTALLED__) {{
        return;
    }}
    globalThis.__AGY_ZH_PRELOAD_INSTALLED__ = true;
    const isDisabled = () => {{
        try {{
            if (typeof process !== 'undefined' && process?.env?.AGY_ZH_DISABLED === '1') {{
                return true;
            }}
        }}
        catch {{}}
        try {{
            if (typeof localStorage !== 'undefined' && localStorage.getItem('agy_zh_disabled') === '1') {{
                return true;
            }}
        }}
        catch {{}}
        return false;
    }};
    if (typeof document === 'undefined' || isDisabled()) {{
        return;
    }}
    const EXACT_MAP = Object.assign(Object.create(null), {entries_json});
    const REGEX_RULES = [
        [/^Thought for (\\d+(?:\\.\\d+)?)s$/, '已思考 $1 秒'],
        [/^Thought for (\\d+(?:\\.\\d+)?)m (\\d+(?:\\.\\d+)?)s$/, '已思考 $1 分 $2 秒'],
        [/^Thought for (\\d+)m$/, '已思考 $1 分钟'],
        [/^Thought for less than a second$/, '思考耗时不足 1 秒'],
        [/^Thinking(?:\\.\\.\\.|…)$/, '思考中…'],
        [/^Running (\\d+) agents?$/, '正在运行 $1 个 Agent'],
        [/^(\\d+) agents? running$/, '$1 个 Agent 运行中'],
        [/^No agents running$/, '暂无运行中的 Agent'],
    ];
    const IMMUNE_TAGS = new Set([
        'CODE', 'PRE', 'KBD', 'SAMP', 'VAR',
        'SCRIPT', 'STYLE', 'NOSCRIPT',
        'TEXTAREA', 'INPUT',
        'SVG', 'MATH', 'CANVAS', 'IFRAME', 'WEBVIEW',
        'OBJECT', 'EMBED', 'SELECT', 'OPTION',
    ]);
    const IMMUNE_CLASSES = [
        'xterm', 'monaco-editor', 'cm-editor', 'cm-content',
        'hljs', 'shiki', 'prism',
    ];
    const PROSE_CLASSES = ['markdown-body', 'prose'];
    const SAFE_ATTRS = ['placeholder', 'title', 'aria-label'];
    function hasClass(el, names) {{
        if (!el) {{
            return false;
        }}
        const cl = el.classList;
        if (cl && typeof cl.contains === 'function') {{
            for (let i = 0; i < names.length; i++) {{
                if (cl.contains(names[i])) {{
                    return true;
                }}
            }}
        }}
        const cn = typeof el.className === 'string' ? el.className : '';
        if (cn) {{
            const tokens = cn.split(/\\s+/);
            for (let i = 0; i < names.length; i++) {{
                if (tokens.indexOf(names[i]) !== -1) {{
                    return true;
                }}
            }}
        }}
        return false;
    }}
    function isExplicitUiControl(el) {{
        if (!el) {{
            return false;
        }}
        const tag = String(el.tagName || '').toUpperCase();
        if (tag === 'BUTTON') {{
            return true;
        }}
        const getAttr = typeof el.getAttribute === 'function' ? (n) => el.getAttribute(n) : () => null;
        if (getAttr('role') === 'button' || getAttr('data-ui-control') !== null) {{
            return true;
        }}
        return false;
    }}
    function isHardImmuneNode(el) {{
        if (!el || el.nodeType !== 1) {{
            return false;
        }}
        const tag = String(el.tagName || '').toUpperCase();
        if (IMMUNE_TAGS.has(tag)) {{
            return true;
        }}
        if (el.isContentEditable) {{
            return true;
        }}
        if (typeof el.getAttribute === 'function') {{
            const ce = el.getAttribute('contenteditable');
            if (ce !== null && ce !== 'false') {{
                return true;
            }}
        }}
        if (hasClass(el, IMMUNE_CLASSES)) {{
            return true;
        }}
        return false;
    }}
    function isImmuneElement(el) {{
        let cur = el;
        let sawUiControlBeforeProse = false;
        while (cur && cur.nodeType === 1) {{
            if (isHardImmuneNode(cur)) {{
                return true;
            }}
            if (hasClass(cur, PROSE_CLASSES)) {{
                if (!sawUiControlBeforeProse) {{
                    return true;
                }}
            }}
            if (isExplicitUiControl(cur)) {{
                sawUiControlBeforeProse = true;
            }}
            cur = cur.parentElement || cur.parentNode;
        }}
        return false;
    }}
    function translateText(raw) {{
        if (typeof raw !== 'string') {{
            return null;
        }}
        const trimmed = raw.trim();
        if (!trimmed || trimmed.length < 4 || /[\\u4e00-\\u9fff]/.test(trimmed)) {{
            return null;
        }}
        let replaced = Object.prototype.hasOwnProperty.call(EXACT_MAP, trimmed)
            ? EXACT_MAP[trimmed]
            : null;
        if (replaced === null) {{
            for (let i = 0; i < REGEX_RULES.length; i++) {{
                const [re, target] = REGEX_RULES[i];
                if (re.test(trimmed)) {{
                    replaced = trimmed.replace(re, target);
                    break;
                }}
            }}
        }}
        if (replaced === null || replaced === trimmed) {{
            return null;
        }}
        const startIdx = raw.indexOf(trimmed);
        return raw.slice(0, startIdx) + replaced + raw.slice(startIdx + trimmed.length);
    }}
    function lockHtmlLang() {{
        const html = document.documentElement;
        if (!html || typeof html.getAttribute !== 'function' || typeof html.setAttribute !== 'function') {{
            return;
        }}
        if (isDisabled()) {{
            return;
        }}
        if (html.getAttribute('lang') !== 'zh-CN') {{
            html.setAttribute('lang', 'zh-CN');
        }}
    }}
    function processTextNode(node) {{
        if (!node || node.nodeType !== 3) {{
            return;
        }}
        const parent = node.parentElement || node.parentNode;
        if (!parent || isImmuneElement(parent)) {{
            return;
        }}
        const next = translateText(node.nodeValue);
        if (next !== null && next !== node.nodeValue) {{
            node.nodeValue = next;
        }}
    }}
    function processElementAttrs(el) {{
        if (!el || el.nodeType !== 1 || isImmuneElement(el)) {{
            return;
        }}
        if (typeof el.getAttribute !== 'function' || typeof el.setAttribute !== 'function') {{
            return;
        }}
        for (let i = 0; i < SAFE_ATTRS.length; i++) {{
            const attr = SAFE_ATTRS[i];
            const val = el.getAttribute(attr);
            if (typeof val === 'string' && val) {{
                const next = translateText(val);
                if (next !== null && next !== val) {{
                    el.setAttribute(attr, next);
                }}
            }}
        }}
    }}
    function walkSubtree(root) {{
        if (!root || isDisabled()) {{
            return;
        }}
        if (root.nodeType === 3) {{
            processTextNode(root);
            return;
        }}
        if (root.nodeType !== 1 && root.nodeType !== 9) {{
            return;
        }}
        if (root.nodeType === 1) {{
            if (isHardImmuneNode(root)) {{
                return;
            }}
            if (!isImmuneElement(root)) {{
                processElementAttrs(root);
            }}
        }}
        const children = root.childNodes;
        if (!children) {{
            return;
        }}
        for (let i = 0; i < children.length; i++) {{
            walkSubtree(children[i]);
        }}
    }}
    function start() {{
        if (isDisabled()) {{
            return;
        }}
        lockHtmlLang();
        if (document.body) {{
            walkSubtree(document.body);
        }}
        const Obs = typeof MutationObserver === 'function' ? MutationObserver : null;
        if (!Obs) {{
            return;
        }}
        const html = document.documentElement;
        if (html) {{
            const langObs = new Obs((mutations) => {{
                if (isDisabled()) {{
                    return;
                }}
                for (let i = 0; i < mutations.length; i++) {{
                    if (mutations[i].attributeName === 'lang') {{
                        lockHtmlLang();
                    }}
                }}
            }});
            langObs.observe(html, {{ attributes: true, attributeFilter: ['lang'] }});
        }}
        const domObs = new Obs((mutations) => {{
            if (isDisabled()) {{
                return;
            }}
            for (let i = 0; i < mutations.length; i++) {{
                const m = mutations[i];
                if (m.type === 'characterData' && m.target) {{
                    processTextNode(m.target);
                }}
                else if (m.type === 'attributes' && m.target && m.target.nodeType === 1) {{
                    if (!isImmuneElement(m.target)) {{
                        const attr = m.attributeName;
                        if (attr && SAFE_ATTRS.indexOf(attr) !== -1) {{
                            const val = m.target.getAttribute(attr);
                            const next = translateText(val);
                            if (next !== null && next !== val) {{
                                m.target.setAttribute(attr, next);
                            }}
                        }}
                    }}
                }}
                else if (m.type === 'childList' && m.addedNodes) {{
                    for (let j = 0; j < m.addedNodes.length; j++) {{
                        walkSubtree(m.addedNodes[j]);
                    }}
                }}
            }}
        }});
        const target = document.body || document.documentElement;
        if (target) {{
            domObs.observe(target, {{
                childList: true,
                subtree: true,
                characterData: true,
                attributes: true,
                attributeFilter: SAFE_ATTRS,
            }});
        }}
    }}
    if (document.readyState === 'loading' && typeof document.addEventListener === 'function') {{
        document.addEventListener('DOMContentLoaded', start, {{ once: true }});
    }}
    else {{
        start();
    }}
}})();
// __AGY_ZH_PRELOAD_END__
"""


# ---------------------------------------------------------------------------
# Layer 3: ipcHandlers.js context menu labels dictionary & helper
# ---------------------------------------------------------------------------

CONTEXT_MENU_LABELS_BLOCK = """const CONTEXT_MENU_LABELS = Object.assign(Object.create(null), {
    // Editing
    'Undo': '撤销',
    'Redo': '重做',
    'Cut': '剪切',
    'Copy': '复制',
    'Paste': '粘贴',
    'Paste and Match Style': '粘贴并匹配样式',
    'Paste as Plain Text': '粘贴为纯文本',
    'Delete': '删除',
    'Select All': '全选',
    'Select all': '全选',
    // Conversation & Sidebar Actions
    'Rename': '重命名',
    'Rename Conversation': '重命名对话',
    'Pin': '置顶',
    'Unpin': '取消置顶',
    'Pin Conversation': '置顶对话',
    'Pin conversation': '置顶对话',
    'Unpin Conversation': '取消置顶对话',
    'Unpin conversation': '取消置顶对话',
    'Archive': '归档',
    'Unarchive': '取消归档',
    'Archive Conversation': '归档对话',
    'Archive conversation': '归档对话',
    'Unarchive Conversation': '取消归档对话',
    'Restore Conversation': '恢复对话',
    'Delete Conversation': '删除对话',
    'Delete Permanently': '永久删除',
    'Delete Project': '删除项目',
    'Delete Workspace': '删除工作区',
    'Remove': '移除',
    'Remove Project': '移除项目',
    'Duplicate': '创建副本',
    'Fork': '创建分支对话',
    'Mark Read': '标为已读',
    'Mark Unread': '标为未读',
    'Mark as Read': '标为已读',
    'Mark as Unread': '标为未读',
    'Mark All as Read': '全部标为已读',
    'Resolve': '标记已解决',
    'Resolve conversation': '标记对话已解决',
    'Return to Inbox': '移回收件箱',
    'Snooze': '稍后处理',
    'Snooze conversation': '稍后处理对话',
    'Wake now': '立即唤醒',
    'Move to Group': '移动到分组',
    'New Group': '新建分组',
    'Hide from Sidebar': '从侧边栏隐藏',
    'New Conversation': '新建对话',
    'New Project': '新建项目',
    'New Window': '新建窗口',
    'Project Settings': '项目设置',
    'Workspace Settings': '工作区设置',
    'Settings': '设置',
    'Open Settings': '打开设置',
    // Files, Paths & External Open
    'Open': '打开',
    'Open File': '打开文件',
    'Open Folder': '打开文件夹',
    'Open Workspace': '打开工作区',
    'Open in...': '打开方式...',
    'Open in…': '打开方式…',
    'Open with': '打开方式',
    'Open with...': '打开方式...',
    'Open with…': '打开方式…',
    'Open in Editor': '在编辑器中打开',
    'Open in editor': '在编辑器中打开',
    'Open in IDE': '在 IDE 中打开',
    'Open in VS Code': '在 VS Code 中打开',
    'Open in Terminal': '在终端中打开',
    'Open in Side Panel': '在侧边面板中打开',
    'Open in External Browser': '在外部浏览器中打开',
    'Open in Browser': '在浏览器中打开',
    'Open in New Tab': '在新标签页中打开',
    'Open in New Window': '在新窗口中打开',
    'Open in Tab': '在标签页中打开',
    'Open in tab': '在标签页中打开',
    'Open in full conversation': '在完整对话中打开',
    'Open in Remote Control': '在远程控制中打开',
    'Open Externally': '在外部打开',
    'Open externally': '在外部打开',
    'Reveal in File Explorer': '在文件资源管理器中显示',
    'Reveal in Explorer': '在资源管理器中显示',
    'Show in Explorer': '在资源管理器中显示',
    'Reveal in Finder': '在访达中显示',
    'Open in Finder': '在访达中显示',
    'Copy Path': '复制路径',
    'Copy path': '复制路径',
    'Copy Relative Path': '复制相对路径',
    'Copy relative path': '复制相对路径',
    'Copy Name': '复制名称',
    'Copy File Name': '复制文件名',
    'Copy Code': '复制代码',
    'Copy code': '复制代码',
    'Copy as Markdown': '复制为 Markdown',
    'Copy Link': '复制链接',
    'Copy link': '复制链接',
    'Copy Link Address': '复制链接地址',
    'Copy Image': '复制图片',
    'Copy Image Address': '复制图片地址',
    'Save Image As...': '图片另存为...',
    'Save Image As…': '图片另存为…',
    'Download Image': '下载图片',
    'Open Link in Browser': '在浏览器中打开链接',
    'Open Link in External Browser': '在外部浏览器中打开链接',
    'Open Link in New Tab': '在新标签页中打开链接',
    'Open Link in New Window': '在新窗口中打开链接',
    // Tabs, Panes, Terminal & Diff
    'Close': '关闭',
    'Close Tab': '关闭标签页',
    'Close Others': '关闭其他',
    'Close Other Tabs': '关闭其他标签页',
    'Close Tabs to the Right': '关闭右侧标签页',
    'Close All': '全部关闭',
    'Close All Tabs': '关闭全部标签页',
    'Close Panel': '关闭面板',
    'Split': '分栏',
    'Split Right': '向右分栏',
    'Split Down': '向下分栏',
    'Split Left': '向左分栏',
    'Split Up': '向上分栏',
    'New Terminal': '新建终端',
    'Split Terminal': '拆分终端',
    'Kill Terminal': '终止终端',
    'Clear': '清除',
    'Clear Terminal': '清空终端',
    'Clear All': '全部清除',
    'Add to Chat': '添加到对话',
    'Quote Selection': '引用所选内容',
    'Insert in terminal': '插入到终端',
    'View Diff': '查看 Diff',
    'View Stacked Diff': '堆叠 Diff 视图',
    'View Split Diff': '并排 Diff 视图',
    'Enable Word Wrap': '启用自动换行',
    'Disable Word Wrap': '禁用自动换行',
    'Export': '导出',
    'Export Artifact': '导出产出物',
    'Export as PDF': '导出为 PDF',
    'Export GIF': '导出 GIF',
    // Browser Navigation & DevTools
    'Back': '后退',
    'Forward': '前进',
    'Reload': '重新加载',
    'Force Reload': '强制重新加载',
    'Refresh': '刷新',
    'Stop': '停止',
    'Inspect': '检查',
    'Inspect Element': '检查元素',
    'Inspect element': '检查元素',
    'View Page Source': '查看页面源代码',
    'Print...': '打印...',
    'Print…': '打印…',
    'Zoom In': '放大',
    'Zoom Out': '缩小',
    'Actual Size': '实际大小',
    'Reset Zoom': '重置缩放',
    'Toggle Developer Tools': '切换开发者工具',
    'Take control': '接管控制',
    'Release control': '释放控制',
});
function translateContextMenuLabel(label) {
    if (typeof label !== 'string' || !label) {
        return '';
    }
    if (process.env.AGY_ZH_DISABLED === '1' || /[\\u4e00-\\u9fff]/.test(label)) {
        return label;
    }
    const trimmed = label.trim();
    const translated = CONTEXT_MENU_LABELS[trimmed];
    return translated ?? label;
}
function buildContextMenuTemplate(items, onSelect) {"""


# ---------------------------------------------------------------------------
# Anchor engine
# ---------------------------------------------------------------------------

class PatchTracker:
    def __init__(self) -> None:
        self.files: Dict[str, Dict[str, Any]] = {}

    def record(self, rel_path: str, name: str, status: str, detail: str = "") -> None:
        bucket = self.files.setdefault(
            rel_path, {"applied": [], "skipped": [], "missing": [], "errors": []}
        )
        entry = f"{name}: {detail}" if detail else name
        bucket[status].append(entry)

    def has_hard_errors(self) -> bool:
        return any(bool(v["errors"]) for v in self.files.values())


def replace_anchor(
    text: str,
    old: str,
    new: str,
    tracker: PatchTracker,
    rel_path: str,
    name: str,
    required: bool = False,
    already_marker: Optional[str] = None,
) -> str:
    if already_marker and already_marker in text:
        tracker.record(rel_path, name, "skipped", "already patched")
        return text
    if old not in text:
        if new in text:
            tracker.record(rel_path, name, "skipped", "already localized")
            return text
        if required:
            tracker.record(rel_path, name, "errors", f"REQUIRED anchor missing: {old[:80]!r}")
        else:
            tracker.record(rel_path, name, "missing", f"optional anchor changed: {old[:80]!r}")
        return text
    count = text.count(old)
    if count != 1:
        if required:
            tracker.record(rel_path, name, "errors", f"REQUIRED anchor matched {count} times")
            return text
        tracker.record(rel_path, name, "missing", f"ambiguous anchor matched {count} times")
        return text
    tracker.record(rel_path, name, "applied")
    return text.replace(old, new, 1)


def replace_regex_anchor(
    text: str,
    pattern: str,
    repl: str,
    tracker: PatchTracker,
    rel_path: str,
    name: str,
    required: bool = False,
    already_marker: Optional[str] = None,
) -> str:
    if already_marker and already_marker in text:
        tracker.record(rel_path, name, "skipped", "already patched")
        return text
    matches = list(re.finditer(pattern, text, flags=re.DOTALL))
    if len(matches) == 0:
        if required:
            tracker.record(rel_path, name, "errors", f"REQUIRED regex anchor missing")
        else:
            tracker.record(rel_path, name, "missing", f"optional regex anchor not found")
        return text
    if len(matches) > 1:
        if required:
            tracker.record(rel_path, name, "errors", f"REQUIRED regex anchor matched {len(matches)} times")
        else:
            tracker.record(rel_path, name, "missing", f"ambiguous regex anchor matched {len(matches)} times")
        return text
    m = matches[0]
    tracker.record(rel_path, name, "applied")
    return text[: m.start()] + re.sub(pattern, repl, m.group(0), count=1, flags=re.DOTALL) + text[m.end() :]


# ---------------------------------------------------------------------------
# Per-file patchers (all 15 local core Electron modules)
# ---------------------------------------------------------------------------

def patch_main_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/main.js"
    # Required anchor: loopback override server hook
    anchor = "(0, webauthn_1.configureSessionWebAuthn)(electron_1.session.defaultSession);"
    text = replace_anchor(
        text,
        anchor,
        anchor + "\n" + MAIN_JS_HOOK_BLOCK,
        tracker,
        rel,
        "loopback_override_server",
        required=True,
        already_marker="__AGY_ZH_OVERRIDE_SERVER_START__",
    )
    # 9 safe dialog / tray / quit translations
    replacements = [
        (
            "ls_binary_msg",
            "const msg = `language_server binary not found at:\\n${languageServer_1.LS_BINARY}\\n\\nPlease build set a valid location.`;",
            "const msg = `未在以下路径找到 language_server 二进制文件：\\n${languageServer_1.LS_BINARY}\\n\\n请构建或设置有效路径。`;",
        ),
        (
            "ls_binary_title",
            "await electron_1.dialog.showErrorBox('Binary not found', msg);",
            "await electron_1.dialog.showErrorBox('未找到二进制文件', msg);",
        ),
        (
            "wsl_missing_dialog",
            "title: 'WSL distro not found',\n                message: `The WSL distro \"${WSL_DISTRO}\" is no longer installed.`,\n                detail: 'Antigravity opened on Windows instead.',",
            "title: '未找到 WSL 发行版',\n                message: `WSL 发行版“${WSL_DISTRO}”已不再安装。`,\n                detail: 'Antigravity 已改为在 Windows 本地打开。',",
        ),
        (
            "wsl_setup_msg",
            "const msg = `Failed to install the server into WSL distro \"${WSL_DISTRO}\":\\n${err.message}`;",
            "const msg = `无法将服务端安装到 WSL 发行版“${WSL_DISTRO}”：\\n${err.message}`;",
        ),
        (
            "wsl_setup_title",
            "await electron_1.dialog.showErrorBox('WSL setup failed', msg);",
            "await electron_1.dialog.showErrorBox('WSL 配置失败', msg);",
        ),
        (
            "startup_failed_title",
            "await electron_1.dialog.showErrorBox('Startup failed', msg);",
            "await electron_1.dialog.showErrorBox('启动失败', msg);",
        ),
        (
            "dock_new_window",
            "const dockMenu = electron_1.Menu.buildFromTemplate([\n                {\n                    label: 'New Window',",
            "const dockMenu = electron_1.Menu.buildFromTemplate([\n                {\n                    label: '新建窗口',",
        ),
        (
            "tray_items",
            "id: 'running-agents',\n                        label: 'No agents running',\n                        enabled: false,\n                    },\n                    { type: 'separator' },\n                    {\n                        label: `Open ${electron_1.app.getName()}`,\n                        click: () => (0, utils_1.showOrCreateWindow)((0, languageServer_1.getLsPort)()),\n                    },\n                    {\n                        label: 'Quit',",
            "id: 'running-agents',\n                        label: '暂无运行中的 Agent',\n                        enabled: false,\n                    },\n                    { type: 'separator' },\n                    {\n                        label: `打开 ${electron_1.app.getName()}`,\n                        click: () => (0, utils_1.showOrCreateWindow)((0, languageServer_1.getLsPort)()),\n                    },\n                    {\n                        label: '退出',",
        ),
        (
            "quit_confirm_dialog",
            "buttons: ['Cancel', 'Quit'],\n        defaultId: 1,\n        cancelId: 0,\n        title: 'Confirm Quit',\n        message: 'Are you sure you want to quit?',\n        detail: 'There may be agents or background tasks running.',",
            "buttons: ['取消', '退出'],\n        defaultId: 1,\n        cancelId: 0,\n        title: '确认退出',\n        message: '确定要退出 Antigravity 吗？',\n        detail: '当前可能仍有 Agent 或后台任务正在运行。',",
        ),
    ]
    for name, old, new in replacements:
        text = replace_anchor(text, old, new, tracker, rel, name, required=False)
    return text


def patch_preload_js(text: str, tracker: PatchTracker, hardcoded_map: Dict[str, str]) -> str:
    rel = "dist/preload.js"
    if "__AGY_ZH_PRELOAD_START__" in text:
        tracker.record(rel, "slim_preload_i18n", "skipped", "already patched")
        return text
    block = build_preload_block(hardcoded_map)
    tracker.record(rel, "slim_preload_i18n", "applied", f"{len(hardcoded_map)} multi-word entries")
    return text.rstrip() + "\n" + block


def patch_menu_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/menu.js"
    # Never rename top-level 'File'/'Edit'/'View'/'Help' labels!
    text = replace_anchor(
        text,
        "label: item.label || 'Toggle Developer Tools',",
        "label: '切换开发者工具',",
        tracker,
        rel,
        "devtools_label",
    )
    page_labels_block = """const PAGE_COMMAND_LABELS = {
    undo: '撤销',
    redo: '重做',
    cut: '剪切',
    copy: '复制',
    paste: '粘贴',
    pasteAndMatchStyle: '粘贴并匹配样式',
    delete: '删除',
    selectAll: '全选',
    reload: '重新加载',
    reloadIgnoringCache: '强制重新加载',
};
function createPageCommandMenuItem(item, command) {"""
    text = replace_anchor(
        text,
        "function createPageCommandMenuItem(item, command) {",
        page_labels_block,
        tracker,
        rel,
        "page_command_labels_map",
        already_marker="const PAGE_COMMAND_LABELS",
    )
    text = replace_anchor(
        text,
        "function createPageCommandMenuItem(item, command) {\n    return new electron_1.MenuItem({\n        ...(item.id ? { id: item.id } : {}),\n        label: item.label,",
        "function createPageCommandMenuItem(item, command) {\n    return new electron_1.MenuItem({\n        ...(item.id ? { id: item.id } : {}),\n        label: PAGE_COMMAND_LABELS[command] || item.label,",
        tracker,
        rel,
        "page_command_label_use",
    )
    replacements = [
        ("zoom_reset", "label: item.label || 'Actual Size',", "label: '实际大小',"),
        ("zoom_in", "label: item.label || 'Zoom In',", "label: '放大',"),
        ("zoom_out", "label: item.label || 'Zoom Out',", "label: '缩小',"),
        ("file_new_window", "addItemToSubmenu(menu, 'File', 0, new electron_1.MenuItem({\n        label: 'New Window',", "addItemToSubmenu(menu, 'File', 0, new electron_1.MenuItem({\n        label: '新建窗口',"),
        ("help_docs", "addItemToSubmenu(menu, 'Help', 0, new electron_1.MenuItem({\n        label: 'Docs',", "addItemToSubmenu(menu, 'Help', 0, new electron_1.MenuItem({\n        label: '官方文档',"),
        ("wsl_connect", "return { label: 'Connect to WSL', submenu };", "return { label: '连接到 WSL', submenu };"),
        ("wsl_reopen_locally", "return { label: 'Reopen Locally', click: () => relaunchWithWslDistro('') };", "return { label: '在本地重新打开', click: () => relaunchWithWslDistro('') };"),
    ]
    for name, old, new in replacements:
        text = replace_anchor(text, old, new, tracker, rel, name)
    return text


def patch_tray_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/tray.js"
    old_v242 = (
        "function formatRunningAgentsLabel(count) {\n"
        "    return ((count > 0 ? `${count}` : 'No') +\n"
        "        ' agent' +\n"
        "        (count === 1 ? '' : 's') +\n"
        "        ' running');\n"
        "}"
    )
    new_zh = (
        "function formatRunningAgentsLabel(count) {\n"
        "    return count > 0 ? `正在运行 ${count} 个 Agent` : '暂无运行中的 Agent';\n"
        "}"
    )
    return replace_anchor(text, old_v242, new_zh, tracker, rel, "formatRunningAgentsLabel")


def patch_ipc_handlers_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/ipcHandlers.js"
    # Inject CONTEXT_MENU_LABELS + translateContextMenuLabel preserving item.id & onSelect(item.id)
    text = replace_anchor(
        text,
        "function buildContextMenuTemplate(items, onSelect) {",
        CONTEXT_MENU_LABELS_BLOCK,
        tracker,
        rel,
        "context_menu_labels_map",
        already_marker="const CONTEXT_MENU_LABELS",
    )
    text = replace_anchor(
        text,
        "            return {\n                id: item.id,\n                label: item.label ?? '',\n                type: 'submenu',",
        "            return {\n                id: item.id,\n                label: translateContextMenuLabel(item.label ?? ''),\n                type: 'submenu',",
        tracker,
        rel,
        "context_menu_submenu_label",
    )
    text = replace_anchor(
        text,
        "        return {\n            id: item.id,\n            label: item.label ?? '',\n            type: item.type ?? 'normal',",
        "        return {\n            id: item.id,\n            label: translateContextMenuLabel(item.label ?? ''),\n            type: item.type ?? 'normal',",
        tracker,
        rel,
        "context_menu_item_label",
    )
    replacements = [
        ("cannot_open_folder", "electron_1.dialog.showErrorBox('Cannot open folder', t.error);", "electron_1.dialog.showErrorBox('无法打开文件夹', t.error);"),
        ("folder_windows_fs", "message: 'Folder is on the Windows filesystem',", "message: '该文件夹位于 Windows 文件系统中',"),
        ("open_workspace_title", "title: 'Open workspace',", "title: '打开工作区',"),
        ("open_workspaces_title", "title: 'Open workspaces',", "title: '打开工作区',"),
        ("failed_read_logs", "return `Failed to read logs: ${String(err)}`;", "return `读取日志失败：${String(err)}`;"),
        ("select_download_folder", "title: 'Select Download Folder',", "title: '选择下载文件夹',"),
    ]
    for name, old, new in replacements:
        text = replace_anchor(text, old, new, tracker, rel, name)
    return text


def patch_custom_window_controls_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/customWindowControls.js"
    # NEVER touch WINDOW_CONTROL_ACTIONS! Only WINDOW_CONTROL_LABELS.
    return replace_anchor(
        text,
        "const WINDOW_CONTROL_LABELS = {\n    minimize: 'Minimize',\n    maximize: 'Maximize',\n    close: 'Close',\n};",
        "const WINDOW_CONTROL_LABELS = {\n    minimize: '最小化',\n    maximize: '最大化',\n    close: '关闭',\n};",
        tracker,
        rel,
        "window_control_labels",
    )


def patch_updater_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/updater.js"
    # NEVER touch MenuUpdateStep / updateActions keys! Only showMessageBox strings.
    return replace_anchor(
        text,
        "title: 'Check for Updates',\n                message: 'No updates available',\n                buttons: ['OK'],",
        "title: '检查更新',\n                message: '当前已是最新版本，暂无可用更新',\n                buttons: ['确定'],",
        tracker,
        rel,
        "no_updates_dialog",
    )


def patch_provision_splash_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/provisionSplash.js"
    return replace_anchor(
        text,
        "<div>Setting up WSL: ${escapeHtml(distro)}</div>",
        "<div>正在配置 WSL：${escapeHtml(distro)}</div>",
        tracker,
        rel,
        "wsl_splash_title",
    )


def patch_wsl_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/wsl.js"
    replacements = [
        (
            "wrong_distro",
            "error: `This folder belongs to the WSL distro \"${unc[1]}\", but this window is connected to \"${distro}\".`,",
            "error: `该文件夹属于 WSL 发行版“${unc[1]}”，但当前窗口连接到的是“${distro}”。`,",
        ),
        (
            "windows_fs_warning",
            "warning: 'This folder is on the Windows filesystem. Accessing it from WSL (via /mnt) can be slow — for best performance keep projects inside the WSL filesystem.',",
            "warning: '该文件夹位于 Windows 文件系统中。从 WSL（通过 /mnt）访问可能会较慢——为获得最佳性能，建议将项目保存在 WSL 文件系统内。',",
        ),
        (
            "cannot_open_wsl",
            "return { error: `This location cannot be opened in WSL: ${winPath}` };",
            "return { error: `无法在 WSL 中打开此位置：${winPath}` };",
        ),
        (
            "downloading_binary",
            "onStatus?.('Downloading the Antigravity binary\\u2026');",
            "onStatus?.('正在下载 Antigravity 服务端程序\\u2026');",
        ),
        (
            "installing_distro",
            "onStatus?.(`Installing into ${distro}\\u2026`);",
            "onStatus?.(`正在安装到 ${distro}\\u2026`);",
        ),
    ]
    for name, old, new in replacements:
        text = replace_anchor(text, old, new, tracker, rel, name)
    return text


def patch_wizard_html_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/ideInstall/wizardHtml.js"
    replacements = [
        ("html_lang", '<html lang="en">', '<html lang="zh-CN">'),
        ("title", "<title>Welcome to Antigravity</title>", "<title>欢迎使用 Antigravity</title>"),
        ("setting_up", "Setting up…</div>", "正在初始化…</div>"),
        ("icon_alt", 'alt="Antigravity Icon"', 'alt="Antigravity 图标"'),
        ("heading", "<h1>Welcome to the new Antigravity!</h1>", "<h1>欢迎使用全新 Antigravity！</h1>"),
        (
            "body_copy",
            "<p>Antigravity has been redesigned to put agents first with new capabilities. If you'd still like a code editor, you can download it as a separate app named <b>Antigravity IDE</b>.</p>",
            "<p>Antigravity 已重新设计，以 Agent 为核心并带来了全新能力。如果你仍需要代码编辑器，可以单独下载名为 <b>Antigravity IDE</b> 的独立应用。</p>",
        ),
        ("download_label", "<span>Download the Antigravity IDE</span>", "<span>下载 Antigravity IDE</span>"),
        ("explore_btn", '<button class="btn-primary" id="btn-skip">Explore the new Antigravity</button>', '<button class="btn-primary" id="btn-skip">探索全新 Antigravity</button>'),
    ]
    for name, old, new in replacements:
        text = replace_anchor(text, old, new, tracker, rel, name)
    return text


def patch_device_chooser_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/deviceChooser.js"
    replacements = [
        (
            "kind_nouns",
            "const KIND_NOUNS = {\n    hid: 'HID device',\n    usb: 'USB device',\n    serial: 'serial port',\n};",
            "const KIND_NOUNS = {\n    hid: 'HID 设备',\n    usb: 'USB 设备',\n    serial: '串口设备',\n};",
        ),
        (
            "hid_unknown",
            "label: `${d.name?.trim() || 'Unknown device'} (${hex4(d.vendorId)}:${hex4(d.productId)})`,",
            "label: `${d.name?.trim() || '未知设备'} (${hex4(d.vendorId)}:${hex4(d.productId)})`,",
        ),
        (
            "usb_unknown",
            "label: `${d.productName ?? 'Unknown device'} (${hex4(d.vendorId)}:${hex4(d.productId)})`,",
            "label: `${d.productName ?? '未知设备'} (${hex4(d.vendorId)}:${hex4(d.productId)})`,",
        ),
        (
            "chooser_dialog",
            "title: 'Connect a device',\n                        message: `${origin} wants to connect to a ${KIND_NOUNS[kind]}`,\n                        detail: cancelId\n                            ? 'Select a device:'\n                            : 'No compatible devices found.',\n                        buttons: [...snapshot.map(({ label }) => label), 'Cancel'],",
            "title: '连接设备',\n                        message: `${origin} 请求连接到${KIND_NOUNS[kind]}`,\n                        detail: cancelId\n                            ? '请选择设备：'\n                            : '未找到兼容设备。',\n                        buttons: [...snapshot.map(({ label }) => label), '取消'],",
        ),
    ]
    for name, old, new in replacements:
        text = replace_anchor(text, old, new, tracker, rel, name)
    return text


def patch_webview_popup_security_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/webviewPopupSecurity.js"
    replacements = [
        (
            "popup_title_labels",
            "insecure: 'Not secure',\n    dangerous: '⚠ Not secure',",
            "insecure: '不安全',\n    dangerous: '⚠ 不安全',",
        ),
        (
            "not_secure_summary",
            "const NOT_SECURE_SUMMARY = [\n    'Your connection to this site is not secure',\n    'You should not enter any sensitive information on this site (for ' +\n        'example, passwords or credit cards), because it could be stolen by ' +\n        'attackers.',\n];",
            "const NOT_SECURE_SUMMARY = [\n    '你与此网站的连接不安全',\n    '请勿在此网站上输入任何敏感信息（例如密码或信用卡号），因为这些信息可能会被攻击者窃取。',\n];",
        ),
        (
            "secure_summary",
            "secure: [\n        'Connection is secure',\n        'Your information (for example, passwords or credit card numbers) is ' +\n            'private when it is sent to this site.',\n    ],",
            "secure: [\n        '连接是安全的',\n        '你的信息（例如密码或信用卡号）在发送到此网站时会受到私密保护。',\n    ],",
        ),
        (
            "neutral_summary",
            "neutral: ['Connection security information is not available for this page'],",
            "neutral: ['此页面没有可用的连接安全信息'],",
        ),
        (
            "unknown_date",
            "return ms > 0 ? new Date(ms).toLocaleString() : 'unknown';",
            "return ms > 0 ? new Date(ms).toLocaleString() : '未知';",
        ),
        (
            "cert_validity",
            "lines.push('', state.level === 'secure' ? 'Certificate is valid' : 'Certificate details');",
            "lines.push('', state.level === 'secure' ? '证书有效' : '证书详情');",
        ),
        (
            "cert_error",
            "lines.push(`Error: ${state.certificateError}`);",
            "lines.push(`错误：${state.certificateError}`);",
        ),
        (
            "cert_fields",
            "lines.push(`Issued to: ${certificate.subjectName}`, `Issued by: ${certificate.issuer}`, `Valid from: ${formatDate(certificate.validFromMs)}`, `Valid until: ${formatDate(certificate.validToMs)}`);",
            "lines.push(`颁发给：${certificate.subjectName}`, `颁发者：${certificate.issuer}`, `生效时间：${formatDate(certificate.validFromMs)}`, `过期时间：${formatDate(certificate.validToMs)}`);",
        ),
        (
            "cert_protocol",
            "lines.push(`Protocol: ${certificate.protocol}`);",
            "lines.push(`协议：${certificate.protocol}`);",
        ),
        (
            "this_page",
            "message: extractOrigin(state.url) ?? (state.url || 'This page'),",
            "message: extractOrigin(state.url) ?? (state.url || '此页面'),",
        ),
        # Preserve `role` on cut/copy/paste/selectAll while adding localized `label`!
        (
            "role_cut",
            "{ role: 'cut', enabled: canCut },",
            "{ role: 'cut', label: '剪切', enabled: canCut },",
        ),
        (
            "role_copy",
            "{ role: 'copy', enabled: canCopy },",
            "{ role: 'copy', label: '复制', enabled: canCopy },",
        ),
        (
            "role_paste",
            "{ role: 'paste', enabled: canPaste },",
            "{ role: 'paste', label: '粘贴', enabled: canPaste },",
        ),
        (
            "role_select_all",
            "{ role: 'selectAll', enabled: canSelectAll },",
            "{ role: 'selectAll', label: '全选', enabled: canSelectAll },",
        ),
        (
            "connection_info_menu",
            "label: 'Connection info…',",
            "label: '连接信息…',",
        ),
        (
            "connection_info_dialog",
            "title: 'Connection info',\n                        message,\n                        detail,\n                        buttons: ['OK'],",
            "title: '连接信息',\n                        message,\n                        detail,\n                        buttons: ['确定'],",
        ),
    ]
    for name, old, new in replacements:
        text = replace_anchor(text, old, new, tracker, rel, name)
    return text


def patch_computer_tray_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/computer/computerTray.js"
    return replace_anchor(
        text,
        "title: row.status === 'needs_confirmation'\n                    ? 'An agent needs your confirmation'\n                    : 'An agent needs your permission',",
        "title: row.status === 'needs_confirmation'\n                    ? 'Agent 需要你的确认'\n                    : 'Agent 需要你的权限',",
        tracker,
        rel,
        "notification_title",
    )


def patch_desktop_tray_controller_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/computer/desktopTrayController.js"
    replacements = [
        (
            "status_text",
            "const STATUS_TEXT = {\n    needs_confirmation: 'Needs confirmation',\n    needs_permission: 'Needs permission',\n    in_control: \"You're in control\",\n    working: 'Working',\n};",
            "const STATUS_TEXT = {\n    needs_confirmation: '需要确认',\n    needs_permission: '需要权限',\n    in_control: '已由你接管控制',\n    working: '运行中',\n};",
        ),
        (
            "fallback_label_actor",
            "label: sanitizeTrayLabel(a.actor.label) || 'Agent',",
            "label: sanitizeTrayLabel(a.actor.label) || 'Agent',",
        ),
        (
            "review_in_hub",
            "items.push({ label: 'Review in Hub', click: () => a.review(r) });",
            "items.push({ label: '在 Hub 中查看', click: () => a.review(r) });",
        ),
        (
            "deny_and_stop",
            "label: r.status === 'needs_confirmation' ? 'Deny && Stop' : 'Stop',",
            "label: r.status === 'needs_confirmation' ? '拒绝并停止' : '停止',",
        ),
        (
            "stop_all_agents",
            "label: 'Stop all desktop agents',",
            "label: '停止所有桌面 Agent',",
        ),
    ]
    for name, old, new in replacements:
        if name == "fallback_label_actor":
            # Keep 'Agent' in English per developer glossary!
            tracker.record(rel, name, "skipped", "kept English 'Agent' per glossary")
            continue
        text = replace_anchor(text, old, new, tracker, rel, name)
    return text


def patch_language_server_js(text: str, tracker: PatchTracker) -> str:
    rel = "dist/languageServer.js"
    replacements = [
        (
            "timeout_error",
            "reject(new Error(`Timeout: language server did not report its port within ${LS_STARTUP_TIMEOUT_MS / 1000}s`));",
            "reject(new Error(`超时：语言服务器未在 ${LS_STARTUP_TIMEOUT_MS / 1000} 秒内报告端口`));",
        ),
        (
            "exit_error",
            "reject(new Error(`Language server exited unexpectedly (code=${code}, signal=${signal})`));",
            "reject(new Error(`语言服务器意外退出（code=${code}，signal=${signal}）`));",
        ),
    ]
    for name, old, new in replacements:
        text = replace_anchor(text, old, new, tracker, rel, name)
    return text


# ---------------------------------------------------------------------------
# Pre-pack syntax check
# ---------------------------------------------------------------------------

def _is_regex_allowed(prev_kind: str, prev_val: str) -> bool:
    if prev_kind in ("start", "punct"):
        return prev_val not in (")", "]", "}", "++", "--")
    if prev_kind == "word":
        return prev_val in (
            "return", "throw", "case", "delete", "void", "typeof", "yield",
            "await", "in", "instanceof", "new", "of", "else", "do",
        )
    return False


def python_js_structural_check(js_path: Path) -> None:
    """Pure-Python best-effort JS structural sanity check when Node.js is absent."""
    text = js_path.read_text(encoding="utf-8")
    if not text.strip():
        raise RuntimeError(f"JS structural check FAILED: empty file {js_path}")

    n = len(text)
    i = 0
    stack: List[Tuple[str, int]] = []
    tpl_brace_depths: List[int] = []
    prev_kind = "start"
    prev_val = ""
    matching = {"}": "{", ")": "(", "]": "["}
    in_template = False

    def scan_template(pos: int) -> Tuple[int, bool]:
        """Advance inside a template literal; returns (new_pos, entered_expr)."""
        while pos < n:
            ch = text[pos]
            if ch == "\\":
                pos += 2
                continue
            if ch == "`":
                return pos + 1, False
            if ch == "$" and pos + 1 < n and text[pos + 1] == "{":
                return pos + 2, True
            pos += 1
        raise RuntimeError(f"JS structural check FAILED: unterminated template literal in {js_path}")

    while i < n:
        if in_template:
            i, entered_expr = scan_template(i)
            if entered_expr:
                tpl_brace_depths.append(len(stack))
                stack.append(("{", i))
                in_template = False
                prev_kind = "punct"
                prev_val = "{"
            else:
                in_template = False
                prev_kind = "literal"
                prev_val = "`"
            continue

        ch = text[i]
        if ch.isspace():
            i += 1
            continue

        # Line comment
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            nl = text.find("\n", i + 2)
            i = n if nl == -1 else nl + 1
            continue

        # Block comment
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            if end == -1:
                raise RuntimeError(f"JS structural check FAILED: unterminated block comment in {js_path}")
            i = end + 2
            continue

        # String literals
        if ch in ("'", '"'):
            quote = ch
            i += 1
            while i < n:
                c = text[i]
                if c == "\\":
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    break
                if c == "\n":
                    raise RuntimeError(f"JS structural check FAILED: unterminated string literal in {js_path}")
                i += 1
            else:
                raise RuntimeError(f"JS structural check FAILED: unterminated string literal in {js_path}")
            prev_kind = "literal"
            prev_val = quote
            continue

        # Template literal start
        if ch == "`":
            i += 1
            in_template = True
            continue

        # Best-effort regex literal
        if ch == "/" and _is_regex_allowed(prev_kind, prev_val):
            i += 1
            in_class = False
            while i < n:
                c = text[i]
                if c == "\\":
                    i += 2
                    continue
                if c == "[":
                    in_class = True
                    i += 1
                    continue
                if c == "]":
                    in_class = False
                    i += 1
                    continue
                if c == "/" and not in_class:
                    i += 1
                    while i < n and text[i].isalpha():
                        i += 1
                    break
                if c == "\n":
                    raise RuntimeError(f"JS structural check FAILED: unterminated regex literal in {js_path}")
                i += 1
            else:
                raise RuntimeError(f"JS structural check FAILED: unterminated regex literal in {js_path}")
            prev_kind = "literal"
            prev_val = "/"
            continue

        # Brackets
        if ch in ("{", "(", "["):
            stack.append((ch, i))
            i += 1
            prev_kind = "punct"
            prev_val = ch
            continue

        if ch in ("}", ")", "]"):
            if not stack or stack[-1][0] != matching[ch]:
                found = stack[-1][0] if stack else "EOF"
                raise RuntimeError(
                    f"JS structural check FAILED: mismatched {ch!r} (expected match for {found!r}) at offset {i} in {js_path}"
                )
            stack.pop()
            if ch == "}" and tpl_brace_depths and len(stack) == tpl_brace_depths[-1]:
                tpl_brace_depths.pop()
                in_template = True
                i += 1
                continue
            i += 1
            prev_kind = "punct"
            prev_val = ch
            continue

        # Identifiers / keywords
        if ch.isalpha() or ch in ("_", "$"):
            start = i
            i += 1
            while i < n and (text[i].isalnum() or text[i] in ("_", "$")):
                i += 1
            prev_kind = "word"
            prev_val = text[start:i]
            continue

        # Numbers
        if ch.isdigit():
            i += 1
            while i < n and (text[i].isalnum() or text[i] in (".", "_")):
                i += 1
            prev_kind = "number"
            prev_val = "0"
            continue

        # Two-char punctuators relevant to regex heuristic
        two = text[i : i + 2]
        if two in ("++", "--"):
            prev_kind = "punct"
            prev_val = two
            i += 2
            continue

        prev_kind = "punct"
        prev_val = ch
        i += 1

    if stack:
        unclosed, pos = stack[-1]
        raise RuntimeError(
            f"JS structural check FAILED: unclosed {unclosed!r} at offset {pos} in {js_path}"
        )

    # Key marker checks on core injected modules
    name = js_path.name.lower()
    if js_path.parent.name.lower() == "dist":
        if name == "main.js":
            if "__AGY_ZH_OVERRIDE_SERVER_START__" not in text or "__AGY_ZH_OVERRIDE_SERVER_END__" not in text:
                raise RuntimeError(f"JS structural check FAILED: missing override server markers in {js_path}")
        elif name == "preload.js":
            if "__AGY_ZH_PRELOAD_START__" not in text or "__AGY_ZH_PRELOAD_END__" not in text:
                raise RuntimeError(f"JS structural check FAILED: missing preload markers in {js_path}")


def run_node_check(js_files: List[Path]) -> str:
    node = shutil.which("node")
    if not node:
        print(
            "[警告] 未检测到 Node.js，将跳过 node --check，改为执行纯 Python JS 结构完整性校验。",
            file=sys.stderr,
        )
        for p in js_files:
            python_js_structural_check(p)
        return "python-fallback"
    for p in js_files:
        proc = subprocess.run(
            [node, "--check", str(p)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"node --check FAILED on {p}:\n{proc.stderr.strip() or proc.stdout.strip()}"
            )
    return "node"


# ---------------------------------------------------------------------------
# Lossless ASAR verify & build
# ---------------------------------------------------------------------------

def verify_asar_against_source(
    output_asar: Path,
    source_asar: Path,
    expected_injected: Optional[set[str]] = None,
    expected_modified: Optional[set[str]] = None,
) -> Dict[str, Any]:
    if not output_asar.is_file():
        raise FileNotFoundError(f"Output ASAR not found: {output_asar}")
    if not source_asar.is_file():
        raise FileNotFoundError(f"Source ASAR not found: {source_asar}")

    out_header, out_data_start, out_meta = read_asar_header(output_asar)
    src_header, src_data_start, src_meta = read_asar_header(source_asar)

    out_packed, out_unpacked, out_links = collect_entries(out_header)
    src_packed, src_unpacked, src_links = collect_entries(src_header)

    out_map = dict(out_packed)
    src_map = dict(src_packed)
    errors: List[str] = []

    injected_allowed = expected_injected or {META_REL_PATH, BUNDLED_OVERRIDES_REL_PATH}

    # Check unpacked / link / executable parity
    if out_unpacked != src_unpacked:
        errors.append(
            f"Unpacked entries mismatch: out={len(out_unpacked)} vs src={len(src_unpacked)}"
        )
    if out_links != src_links:
        errors.append(
            f"Symlink entries mismatch: out={len(out_links)} vs src={len(src_links)}"
        )
    out_execs = sorted(p for p, e in out_packed if e.get("executable"))
    src_execs = sorted(p for p, e in src_packed if e.get("executable"))
    if out_execs != src_execs:
        errors.append(f"Executable flags mismatch: out={out_execs} vs src={src_execs}")

    missing_from_out = sorted(set(src_map) - set(out_map))
    extra_in_out = sorted(set(out_map) - set(src_map))
    if missing_from_out:
        errors.append(f"Missing entries from output: {missing_from_out[:10]}")
    unexpected_extra = sorted(set(extra_in_out) - injected_allowed)
    if unexpected_extra:
        errors.append(f"Unexpected extra entries in output: {unexpected_extra[:10]}")

    # Verify contiguous offsets, SHA256 integrity, and untouched byte parity
    expected_offset = 0
    modified_list: List[str] = []
    injected_list: List[str] = []
    with output_asar.open("rb") as out_f, source_asar.open("rb") as src_f:
        for rel_path, entry in out_packed:
            raw_off = entry.get("offset")
            if not isinstance(raw_off, str):
                errors.append(f"{rel_path}: offset is not string ({raw_off!r})")
                continue
            off = int(raw_off)
            size = entry.get("size")
            if not isinstance(size, int) or size < 0:
                errors.append(f"{rel_path}: invalid size {size!r}")
                continue
            if off != expected_offset:
                errors.append(
                    f"{rel_path}: non-contiguous offset {off} != {expected_offset}"
                )
            expected_offset = off + size

            out_f.seek(out_data_start + off)
            data = out_f.read(size)
            if len(data) != size:
                errors.append(f"{rel_path}: truncated payload ({len(data)}/{size})")
                continue
            if entry.get("integrity") != compute_integrity(data):
                errors.append(f"{rel_path}: SHA256 integrity mismatch")
                continue

            if rel_path in src_map:
                se = src_map[rel_path]
                src_f.seek(src_data_start + int(se["offset"]))
                orig_data = src_f.read(int(se["size"]))
                if data != orig_data:
                    modified_list.append(rel_path)
                    if expected_modified is not None and rel_path not in expected_modified:
                        errors.append(f"{rel_path}: unexpected modification vs source")
            else:
                injected_list.append(rel_path)

    expected_file_size = out_data_start + expected_offset
    if out_meta["file_size"] != expected_file_size:
        errors.append(
            f"Total file size mismatch: disk={out_meta['file_size']} != expected={expected_file_size}"
        )

    # Marker checks
    pkg_entry = lookup_header_entry(out_header, "package.json")
    meta_entry = lookup_header_entry(out_header, META_REL_PATH)
    def_entry = lookup_header_entry(out_header, BUNDLED_OVERRIDES_REL_PATH)
    main_entry = lookup_header_entry(out_header, "dist/main.js")
    preload_entry = lookup_header_entry(out_header, "dist/preload.js")

    meta_obj: Dict[str, Any] = {}
    if meta_entry is None:
        errors.append(f"Missing marker file: {META_REL_PATH}")
    else:
        try:
            meta_obj = json.loads(
                read_asar_entry_bytes(output_asar, out_data_start, meta_entry).decode("utf-8")
            )
            if meta_obj.get("patch_schema") != PATCH_SCHEMA:
                errors.append(f"Invalid patch_schema in metadata: {meta_obj.get('patch_schema')}")
            if pkg_entry is not None:
                pkg_obj = json.loads(
                    read_asar_entry_bytes(output_asar, out_data_start, pkg_entry).decode("utf-8")
                )
                if meta_obj.get("app_version") != pkg_obj.get("version"):
                    errors.append(
                        f"Metadata app_version={meta_obj.get('app_version')!r} != package.json={pkg_obj.get('version')!r}"
                    )
        except Exception as exc:
            errors.append(f"Failed to parse {META_REL_PATH}: {exc}")

    if def_entry is None:
        errors.append(f"Missing defaults file: {BUNDLED_OVERRIDES_REL_PATH}")
    else:
        try:
            json.loads(
                read_asar_entry_bytes(output_asar, out_data_start, def_entry).decode("utf-8")
            )
        except Exception as exc:
            errors.append(f"Failed to parse {BUNDLED_OVERRIDES_REL_PATH}: {exc}")

    if main_entry is None:
        errors.append("Missing dist/main.js")
    else:
        main_txt = read_asar_entry_bytes(output_asar, out_data_start, main_entry).decode("utf-8")
        if "__AGY_ZH_OVERRIDE_SERVER_START__" not in main_txt or "__AGY_ZH_OVERRIDE_SERVER_END__" not in main_txt:
            errors.append("Missing Layer 1 override server markers in dist/main.js")

    if preload_entry is None:
        errors.append("Missing dist/preload.js")
    else:
        preload_txt = read_asar_entry_bytes(output_asar, out_data_start, preload_entry).decode("utf-8")
        if "__AGY_ZH_PRELOAD_START__" not in preload_txt or "__AGY_ZH_PRELOAD_END__" not in preload_txt:
            errors.append("Missing Layer 2 preload markers in dist/preload.js")

    if errors:
        raise ValueError(
            f"ASAR verify FAILED ({len(errors)} error(s)):\n"
            + "\n".join(f"  - {e}" for e in errors[:30])
        )

    return {
        "output_asar": str(output_asar),
        "output_sha256": sha256_file(output_asar),
        "output_size": out_meta["file_size"],
        "source_size": src_meta["file_size"],
        "packed_files": len(out_packed),
        "unpacked_entries": len(out_unpacked),
        "executable_entries": out_execs,
        "modified_files": sorted(modified_list),
        "injected_files": sorted(injected_list),
        "meta": meta_obj,
    }


def build_patched_asar(
    source_asar: Path,
    output_asar: Path,
    overrides_path: Path,
    hardcoded_path: Path,
    staging_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    if not source_asar.is_file():
        raise FileNotFoundError(f"Source ASAR not found: {source_asar}")
    assert_safe_output_path(source_asar, output_asar)

    src_sha256 = sha256_file(source_asar)
    src_header, src_data_start, src_meta = read_asar_header(source_asar)
    new_header = copy.deepcopy(src_header)

    # Read package.json version
    pkg_entry = lookup_header_entry(src_header, "package.json")
    if pkg_entry is None:
        raise ValueError("Source ASAR missing package.json")
    pkg_obj = json.loads(
        read_asar_entry_bytes(source_asar, src_data_start, pkg_entry).decode("utf-8")
    )
    app_version = str(pkg_obj.get("version", ""))
    if not app_version:
        raise ValueError("Source package.json missing version")

    # Load overrides & hardcoded fallback
    overrides_obj, override_count = load_overrides_payload(overrides_path)
    hardcoded_map, dropped_hardcoded = load_filtered_hardcoded(hardcoded_path)

    tracker = PatchTracker()
    patchers: Dict[str, Callable[[str, PatchTracker], str]] = {
        "dist/main.js": patch_main_js,
        "dist/preload.js": lambda t, tr: patch_preload_js(t, tr, hardcoded_map),
        "dist/menu.js": patch_menu_js,
        "dist/tray.js": patch_tray_js,
        "dist/ipcHandlers.js": patch_ipc_handlers_js,
        "dist/customWindowControls.js": patch_custom_window_controls_js,
        "dist/updater.js": patch_updater_js,
        "dist/provisionSplash.js": patch_provision_splash_js,
        "dist/wsl.js": patch_wsl_js,
        "dist/ideInstall/wizardHtml.js": patch_wizard_html_js,
        "dist/deviceChooser.js": patch_device_chooser_js,
        "dist/webviewPopupSecurity.js": patch_webview_popup_security_js,
        "dist/computer/computerTray.js": patch_computer_tray_js,
        "dist/computer/desktopTrayController.js": patch_desktop_tray_controller_js,
        "dist/languageServer.js": patch_language_server_js,
    }

    # Prepare clean staging directory (auto-cleaned temp dir unless explicitly provided)
    cleanup_staging = staging_dir is None
    active_staging = Path(tempfile.mkdtemp(prefix="agy_zh_stage_")) if staging_dir is None else staging_dir
    if not cleanup_staging:
        if active_staging.exists():
            shutil.rmtree(active_staging)
        active_staging.mkdir(parents=True, exist_ok=True)
    try:

        replacements_bytes: Dict[str, bytes] = {}
        js_to_check: List[Path] = []
        src_packed_entries, _, _ = collect_entries(src_header)
        src_packed_map = dict(src_packed_entries)

        for rel_path, fn in patchers.items():
            if rel_path not in src_packed_map:
                tracker.record(rel_path, "file_exists", "missing", "not present in source ASAR")
                continue
            orig_bytes = read_asar_entry_bytes(
                source_asar, src_data_start, src_packed_map[rel_path]
            )
            orig_text = orig_bytes.decode("utf-8")
            # Normalize CRLF -> LF only if the file uses LF? Actually preserve original line endings!
            uses_crlf = "\r\n" in orig_text
            work_text = orig_text.replace("\r\n", "\n") if uses_crlf else orig_text
            patched_text = fn(work_text, tracker)
            if uses_crlf:
                patched_text = patched_text.replace("\n", "\r\n")
            patched_bytes = patched_text.encode("utf-8")

            stage_file = active_staging.joinpath(*rel_path.split("/"))
            stage_file.parent.mkdir(parents=True, exist_ok=True)
            stage_file.write_bytes(patched_bytes)
            js_to_check.append(stage_file)
            replacements_bytes[rel_path] = patched_bytes

        if tracker.has_hard_errors():
            raise RuntimeError(
                "Required anchor(s) failed:\n"
                + json.dumps(tracker.files, ensure_ascii=False, indent=2)
            )

        # Pre-pack syntax check on all modified JS modules
        syntax_check_mode = run_node_check(js_to_check)

        # Inject bundled defaults + patch metadata
        overrides_bytes = json.dumps(
            overrides_obj, ensure_ascii=False, indent=2
        ).encode("utf-8")
        meta_obj = {
            "patch_schema": PATCH_SCHEMA,
            "app_version": app_version,
            "source_sha256": src_sha256,
            "patched_at": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
            "override_count": override_count,
            "hardcoded_count": len(hardcoded_map),
        }
        meta_bytes = json.dumps(meta_obj, ensure_ascii=False, indent=2).encode("utf-8")

        for rel_path, blob in (
            (BUNDLED_OVERRIDES_REL_PATH, overrides_bytes),
            (META_REL_PATH, meta_bytes),
        ):
            ensure_header_entry(new_header, rel_path)
            replacements_bytes[rel_path] = blob
            stage_file = active_staging.joinpath(*rel_path.split("/"))
            stage_file.parent.mkdir(parents=True, exist_ok=True)
            stage_file.write_bytes(blob)

        # Collect entries from updated header (preserves DFS order + flags + unpacked/links)
        new_packed, new_unpacked, new_links = collect_entries(new_header)
        payload_chunks: List[bytes] = []
        current_offset = 0
        modified_files: List[str] = []
        injected_files: List[str] = []

        with source_asar.open("rb") as src_f:
            for rel_path, entry in new_packed:
                if rel_path in src_packed_map:
                    se = src_packed_map[rel_path]
                    src_f.seek(src_data_start + int(se["offset"]))
                    orig_bytes = src_f.read(int(se["size"]))
                    if rel_path in replacements_bytes:
                        data = replacements_bytes[rel_path]
                        if data != orig_bytes:
                            modified_files.append(rel_path)
                    else:
                        data = orig_bytes
                else:
                    data = replacements_bytes[rel_path]
                    injected_files.append(rel_path)

                entry["size"] = len(data)
                entry["offset"] = str(current_offset)
                entry["integrity"] = compute_integrity(data)
                payload_chunks.append(data)
                current_offset += len(data)

        framed_header, json_len, pad_len = encode_pickle_header(new_header)
        output_asar.parent.mkdir(parents=True, exist_ok=True)
        tmp_output = output_asar.with_name(output_asar.name + ".tmp")
        try:
            with tmp_output.open("wb") as out_f:
                out_f.write(framed_header)
                for chunk in payload_chunks:
                    if chunk:
                        out_f.write(chunk)
            # Verify temp file strictly BEFORE atomic replace
            verify_info = verify_asar_against_source(
                tmp_output,
                source_asar,
                expected_injected=set(injected_files),
                expected_modified=set(modified_files),
            )
            os.replace(tmp_output, output_asar)
        except Exception:
            if tmp_output.exists():
                try:
                    tmp_output.unlink()
                except OSError:
                    pass
            raise

        return {
            "ok": True,
            "app_version": app_version,
            "patch_schema": PATCH_SCHEMA,
            "source": str(source_asar),
            "source_sha256": src_sha256,
            "output": str(output_asar),
            "output_sha256": verify_info["output_sha256"],
            "output_size": verify_info["output_size"],
            "source_size": src_meta["file_size"],
            "header_json_len": json_len,
            "header_pad_len": pad_len,
            "packed_count": len(new_packed),
            "unpacked_count": len(new_unpacked),
            "link_count": len(new_links),
            "override_count": override_count,
            "hardcoded_count": len(hardcoded_map),
            "hardcoded_dropped_count": len(dropped_hardcoded),
            "modified_files": sorted(modified_files),
            "injected_files": sorted(injected_files),
            "syntax_check": syntax_check_mode,
            "staging_dir": None if cleanup_staging else str(active_staging),
            "anchors": tracker.files,
        }
    finally:
        if cleanup_staging and active_staging.exists():
            shutil.rmtree(active_staging, ignore_errors=True)


def main(argv: Optional[List[str]] = None) -> int:
    configure_utf8_stdio()
    parser = argparse.ArgumentParser(
        description="Upgrade-resilient dynamic Chinese patcher for Antigravity ASAR"
    )
    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_SOURCE_ASAR,
        help=f"Source read-only ASAR path (default: {DEFAULT_SOURCE_ASAR})",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_ASAR,
        help=f"Output patched ASAR path (default: {DEFAULT_OUTPUT_ASAR})",
    )
    parser.add_argument(
        "--overrides",
        type=Path,
        default=DEFAULT_OVERRIDES_JSON,
        help=f"Bundled overrides JSON (default: {DEFAULT_OVERRIDES_JSON})",
    )
    parser.add_argument(
        "--hardcoded",
        type=Path,
        default=DEFAULT_HARDCODED_JSON,
        help=f"Hardcoded multi-word JSON (default: {DEFAULT_HARDCODED_JSON})",
    )
    parser.add_argument(
        "--staging",
        type=Path,
        default=None,
        help="Optional staging directory to keep after build (default: auto-cleaned temp dir)",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify --output against --source without repacking",
    )
    parser.add_argument(
        "--check-patched",
        action="store_true",
        help="Fast header-only check of --source ASAR (exit 0=patched, 2=unpatched/mismatch, 1=error)",
    )
    args = parser.parse_args(argv)

    if args.check_patched:
        return check_patched(args.source)

    try:
        if args.verify:
            info = verify_asar_against_source(args.output, args.source)
            print(json.dumps({"ok": True, "verify": info}, ensure_ascii=False, indent=2))
            return 0

        summary = build_patched_asar(
            source_asar=args.source,
            output_asar=args.output,
            overrides_path=args.overrides,
            hardcoded_path=args.hardcoded,
            staging_dir=args.staging,
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
