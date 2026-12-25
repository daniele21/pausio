"""Optional native HyperFrames adapter. Trusted, preprovisioned Mac runtime only.

No dependency installation/download by Studio, no external code from recipes,
no source footage. Artifacts are checked, bounded and then imported by Studio.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import tempfile
import time
from contextlib import contextmanager

from . import hyperframes_templates as templates
from .media_library import LibraryError
from .media import probe_broll, probe_image, MediaError

# The local operator provisions a locked npm install and manifest with exact
# version + asset hashes, not a mutable "latest" reference. No credentials in env.
FILES = ("gsap.min.js", "display-800.woff2", "inter-700.woff2", "inter-400.woff2")
MAX_OUTPUT = 8 * 1024**2
MAX_WORK = 256 * 1024**2
TIMEOUT = 120
DEFAULT_RUNTIME = "Library/Application Support/Pausio/HyperFrames/0.10.70"
NOT_READY = "HyperFrames locale non disponibile: prepara runtime, browser e font verificati sul Mac."


def _digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _runtime():
    if platform.system() != "Darwin":
        raise LibraryError(NOT_READY)
    try:
        # Deployment-only setting, not a parameter exposed to either client.
        raw = os.environ.get("PAUSIO_HYPERFRAMES_HOME")
        home = (Path(raw) if raw else Path.home() / DEFAULT_RUNTIME).resolve(strict=True)
        if not home.is_dir():
            raise ValueError()
        manifest = home / "manifest.json"
        if manifest.is_symlink() or manifest.stat().st_size > 8192:
            raise ValueError()
        m = json.loads(manifest.read_text())
        if set(m) != {"version", "files"} or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", m["version"]) or m["version"] != "0.10.70":
            raise ValueError()
        package = home / "node_modules" / "hyperframes"
        meta = package / "package.json"
        if meta.stat().st_size > 128*1024:
            raise ValueError()
        package_json = json.loads(meta.read_text())
        if package_json["name"] != "hyperframes" or package_json["version"] != m["version"]:
            raise ValueError()
        cli = (home / "node_modules" / ".bin" / "hyperframes").resolve(strict=True)
        if not cli.is_file() or not cli.is_relative_to(package.resolve(strict=True)):
            raise ValueError()
        if set(m["files"]) != set(FILES):
            raise ValueError()
        for name in FILES:
            p = home / "assets" / name
            if (p.is_symlink() or not p.is_file() or not 0 < p.stat().st_size <= 4*1024**2
                    or not isinstance(m["files"][name], str)
                    or not re.fullmatch(r"[0-9a-f]{64}", m["files"][name])
                    or _digest(p) != m["files"][name]):
                raise ValueError()
        # Browser installed by the locked CLI under the private runtime.
        candidate = os.environ.get("PAUSIO_HYPERFRAMES_BROWSER")
        if candidate:
            browser = Path(candidate).resolve(strict=True)
        else:
            browser, = (home / "home/.cache/hyperframes/chrome/chrome-headless-shell").glob(
                "mac_arm-158.0.8127.107/chrome-headless-shell-mac-arm64/chrome-headless-shell")
            browser = browser.resolve(strict=True)
            if not browser.is_relative_to(home):
                raise ValueError()
        node = Path(shutil.which("node") or "").resolve(strict=True)
        if not browser.is_file() or not os.access(browser, os.X_OK) or not node.is_file():
            raise ValueError()
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        raise LibraryError(NOT_READY) from None
    return home, cli, node, browser, m


def availability():
    try:
        *_, manifest = _runtime()
        return {"available": True, "version": manifest["version"]}
    except LibraryError:
        return {"available": False, "reason": NOT_READY}


def _process(args, cwd, env, cancelled, *, diagnostic=None):
    """Timed process group; bound scratch usage and both diagnostic streams.

    Do not log stdout/stderr in Studio/MCP (may include private text or paths).
    An internal synthetic CI test may supply a diagnostic callback.
    """
    with tempfile.TemporaryFile(dir=cwd) as output, tempfile.TemporaryFile(dir=cwd) as error:
        process = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                   stdout=output, stderr=error, start_new_session=True)
        started = time.monotonic()
        try:
            while process.poll() is None:
                if cancelled() or time.monotonic() - started > TIMEOUT:
                    raise LibraryError("Render HyperFrames annullato o tempo massimo superato.")
                total = os.fstat(output.fileno()).st_size + os.fstat(error.fileno()).st_size
                for root, dirs, names in os.walk(cwd, followlinks=False):
                    for name in names:
                        p = Path(root) / name
                        if not p.is_symlink():
                            try:
                                total += p.stat().st_size
                            except FileNotFoundError:
                                pass
                if total > MAX_WORK:
                    raise LibraryError("Render HyperFrames oltre il budget disco.")
                time.sleep(0.25)
            if process.returncode != 0:
                # The CLI streams may contain private content. Only the synthetic
                # CI caller can ask for a bounded diagnostic, not Studio/MCP.
                if diagnostic is not None:
                    for label, stream in (("stdout", output), ("stderr", error)):
                        stream.seek(max(0, os.fstat(stream.fileno()).st_size - 8192))
                        diagnostic(args[2], process.returncode, label, stream.read(8192))
                stage = "check" if args[2] == "check" else "render"
                raise LibraryError(f"HyperFrames {stage} non riuscito (exit {process.returncode}); controlla runtime e ricetta.")
            if os.fstat(output.fileno()).st_size > 2*1024**2:
                raise LibraryError("Rapporto HyperFrames oltre il limite.")
            output.seek(0)
            return output.read(2*1024**2)
        finally:
            # Even an exited parent may leave Chrome children. No detached jobs.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()


@contextmanager
def render_asset(recipe, *, cancelled=lambda: False, _synthetic_diagnostic=None):
    """Yield a validated PNG/MP4 plus metadata. Temp files always removed."""
    scene = templates.compile_scene(recipe)
    home, cli, node, browser, manifest = _runtime()
    try:
        # On macOS TMPDIR often resolves to /private/var/folders/...; Chromium
        # appends profile, DevTools and IPC socket names. Keep the per-job 0700
        # directory short to avoid UNIX-domain socket path limits.
        with tempfile.TemporaryDirectory(prefix="pausio-hf-", dir="/tmp") as work:
            folder = Path(work)
            if shutil.disk_usage(folder).free < MAX_WORK:
                raise LibraryError("Spazio insufficiente per HyperFrames.")
            envhome = folder / "home"
            envhome.mkdir(mode=0o700)
            for name in FILES:
                shutil.copyfile(home / "assets" / name, folder / name)
                if _digest(folder / name) != manifest["files"][name]:
                    raise LibraryError(NOT_READY)
            (folder / "index.html").write_text(templates.composition_html(scene), encoding="utf-8")
            env = {"HOME": str(envhome), "XDG_CACHE_HOME": str(envhome / "cache"),
                   "XDG_CONFIG_HOME": str(envhome / "config"), "TMPDIR": str(folder),
                   "PATH": os.pathsep.join((str(node.parent), "/opt/homebrew/bin", "/usr/bin", "/bin")),
                   "CI": "1", "NO_COLOR": "1", "DO_NOT_TRACK": "1",
                   "HYPERFRAMES_TELEMETRY_REGION": "consent", "HYPERFRAMES_NO_WARM_CHECK": "1",
                   "HYPERFRAMES_BROWSER_PATH": str(browser), "PRODUCER_HEADLESS_SHELL_PATH": str(browser),
                   "HYPERFRAMES_CHROME_SANDBOX": "1",
                   "PRODUCER_RESTRICT_PAGE_NETWORK": "1",
                   # Editorial HTML requires no hardware GPU / WebGPU. Keep
                   # deterministic capture and avoid the GPU mode probe on CI.
                   "PRODUCER_BROWSER_GPU_MODE": "software"}
            prefix = [str(node), str(cli)]
            # Browser must really run, no cached/skip/fallback success.
            report = _process(prefix + ["check", "--json", "--strict", "--no-cache", "--safe-zone", "off"],
                              folder, env, cancelled, diagnostic=_synthetic_diagnostic)
            try:
                result = json.loads(report)
            except (ValueError, TypeError):
                if _synthetic_diagnostic is not None:
                    _synthetic_diagnostic("check", 0, "invalid JSON", report[-8192:])
                raise LibraryError("Rapporto JSON HyperFrames non valido.") from None
            if not isinstance(result, dict) or result.get("ok") is not True or result.get("browserSkipped") is not False:
                if _synthetic_diagnostic is not None:
                    _synthetic_diagnostic("check", 0, "strict report", report[-8192:])
                raise LibraryError("Verifica browser HyperFrames non superata.")
            if not all(name in result for name in ("runtime", "layout", "contrast")):
                raise LibraryError("Rapporto HyperFrames incompatibile.")
            image = templates.TEMPLATES[scene["template"]][3] == "image"
            if image:
                # Renderer emits a bounded sequence from a still composition.
                _process(prefix + ["render", "--format", "png-sequence", "--output", "frames",
                                  "--fps", "15", "--workers", "1"], folder, env, cancelled, diagnostic=_synthetic_diagnostic)
                directory = folder / "frames"
                if directory.is_symlink() or not directory.is_dir():
                    raise LibraryError("Sequenza HyperFrames non disponibile.")
                paths = sorted(directory.glob("*.png"))
                if not 1 <= len(paths) <= 80 or any(p.is_symlink() or not p.is_file() for p in paths):
                    raise LibraryError("Sequenza HyperFrames non valida.")
                path = paths[0]
                if not 0 < path.stat().st_size <= MAX_OUTPUT:
                    raise LibraryError("Asset HyperFrames oltre il limite.")
                if probe_image(path, restricted=True) != (scene["width"], scene["height"]):
                    raise LibraryError("Dimensione asset HyperFrames non valida.")
            else:
                path = folder / "output.mp4"
                _process(prefix + ["render", "--format", "mp4", "--output", path.name,
                                  "--fps", "30", "--workers", "1"], folder, env, cancelled, diagnostic=_synthetic_diagnostic)
                if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= MAX_OUTPUT:
                    raise LibraryError("Asset HyperFrames oltre il limite.")
                info = probe_broll(path)
                if (info.has_audio or (info.width, info.height) != (scene["width"], scene["height"])
                        or not scene["duration_ms"] <= info.duration_ms <= scene["duration_ms"] + 100):
                    raise LibraryError("Video HyperFrames non coerente con la ricetta.")
            if cancelled():
                raise LibraryError("Render HyperFrames annullato.")
            yield path, {"renderer": "hyperframes", "renderer_version": manifest["version"],
                         "recipe_sha256": scene["recipe_sha256"], "template": scene["template"],
                         "profile": scene["profile"], "registry_revision": scene["registry_revision"],
                         "registry_components": scene["registry_components"],
                         "role": "image" if image else "video",
                         "duration_ms": scene["duration_ms"], "placement": scene["placement"]}
    except LibraryError:
        # LibraryError subclasses ValueError; never obscure an intentional,
        # bounded user-facing validation or subprocess failure.
        raise
    except (OSError, ValueError, TypeError, MediaError, subprocess.SubprocessError) as exc:
        if _synthetic_diagnostic is not None:
            _synthetic_diagnostic("adapter", None, type(exc).__name__, b"")
        raise LibraryError("Render HyperFrames non riuscito; controlla il runtime locale.") from None
