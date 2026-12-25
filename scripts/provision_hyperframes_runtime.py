"""Owner-invoked or exact-head private CI provisioning, never Studio/MCP.

Install only the checked-in, integrity-locked npm packages (no lifecycle scripts)
and HyperFrames' pinned Chrome for Testing in a new private destination.
No global packages, service changes, user footage, or credentials.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
LOCK_DIR = ROOT / "tools" / "hyperframes-runtime"
CLI_VERSION = "0.10.70"
CHROME_VERSION = "158.0.8127.107"
PINS = {
    "@fontsource/inter": "5.3.2",
    "@fontsource/plus-jakarta-sans": "5.3.1",
    "gsap": "3.14.2",
    "hyperframes": CLI_VERSION,
}
ASSETS = {
    "gsap.min.js": "gsap/dist/gsap.min.js",
    "display-800.woff2": "@fontsource/plus-jakarta-sans/files/plus-jakarta-sans-latin-800-normal.woff2",
    "inter-700.woff2": "@fontsource/inter/files/inter-latin-700-normal.woff2",
    "inter-400.woff2": "@fontsource/inter/files/inter-latin-400-normal.woff2",
}


def validate_lock(package, lock):
    """Reject mutable, non-registry or non-integrity-bound dependencies."""
    if package.get("dependencies") != PINS or package.get("private") is not True:
        raise ValueError("Unexpected top-level runtime packages")
    packages = lock.get("packages", {})
    if lock.get("lockfileVersion") != 3 or packages.get("", {}).get("dependencies") != PINS:
        raise ValueError("Invalid runtime lock")
    for name, version in PINS.items():
        if packages.get("node_modules/" + name, {}).get("version") != version:
            raise ValueError("Runtime pin mismatch")
    for name, entry in packages.items():
        if not name:
            continue
        endpoint = urlparse(entry.get("resolved", ""))
        if (not name.startswith("node_modules/") or ".." in Path(name).parts
                or endpoint.scheme != "https" or endpoint.netloc != "registry.npmjs.org"
                or endpoint.query or endpoint.fragment or not endpoint.path.endswith(".tgz")
                or not re.fullmatch(r"sha512-[A-Za-z0-9+/]+={0,2}", entry.get("integrity", ""))
                or entry.get("link") or not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][\w.-]+)?", entry.get("version", ""))):
            raise ValueError(f"Untrusted package lock entry: {name}")


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def provision(destination):
    package = json.loads((LOCK_DIR / "package.json").read_text())
    lock = json.loads((LOCK_DIR / "package-lock.json").read_text())
    validate_lock(package, lock)
    node = shutil.which("node")
    npm = shutil.which("npm")
    if not node or not npm:
        raise RuntimeError("Node >=22.19 and npm must be installed by the Mac owner")
    version = subprocess.check_output([node, "--version"], text=True).strip()
    match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", version)
    if not match or tuple(map(int, match.groups())) < (22, 19, 0):
        raise RuntimeError("Node >=22.19 is required")
    destination = destination.expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Choose a new runtime directory; existing installations are never overwritten")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.mkdir(mode=0o700)
    try:
        private_home = destination / "home"
        private_home.mkdir(mode=0o700)
        scratch = destination / "tmp"
        scratch.mkdir(mode=0o700)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(private_home),
            "TMPDIR": str(scratch),
            "XDG_CACHE_HOME": str(private_home / "cache"),
            "XDG_CONFIG_HOME": str(private_home / "config"),
            "CI": "1", "NO_COLOR": "1", "DO_NOT_TRACK": "1",
            "HYPERFRAMES_TELEMETRY_REGION": "consent", "HYPERFRAMES_NO_WARM_CHECK": "1",
        }
        # Approved system proxy plumbing only; never inherit GitHub/npm auth tokens.
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy",
                    "no_proxy", "npm_config_http_proxy", "npm_config_https_proxy", "npm_config_proxy",
                    "npm_config_noproxy", "NPM_CONFIG_HTTP_PROXY", "NPM_CONFIG_HTTPS_PROXY",
                    "NPM_CONFIG_PROXY", "NPM_CONFIG_NOPROXY", "NODE_USE_ENV_PROXY", "NODE_EXTRA_CA_CERTS"):
            if key in os.environ:
                env[key] = os.environ[key]
        for filename in ("package.json", "package-lock.json"):
            shutil.copyfile(LOCK_DIR / filename, destination / filename)
        subprocess.run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund",
                        "--registry=https://registry.npmjs.org"], cwd=destination,
                       env=env, check=True, timeout=300)
        modules = destination / "node_modules"
        for name, expected in PINS.items():
            meta = json.loads((modules / name / "package.json").read_text())
            if meta.get("name") != name or meta.get("version") != expected:
                raise RuntimeError(f"Installed package identity mismatch: {name}")
        assets = destination / "assets"
        assets.mkdir()
        for name, source in ASSETS.items():
            shutil.copyfile(modules / source, assets / name)
            if name.endswith(".woff2") and (assets / name).read_bytes()[:4] != b"wOF2":
                raise RuntimeError("Invalid font format")
        cli = (modules / ".bin" / "hyperframes").resolve(strict=True)
        if not cli.is_relative_to((modules / "hyperframes").resolve(strict=True)):
            raise RuntimeError("Invalid HyperFrames executable")
        subprocess.run([node, str(cli), "browser", "ensure", "--force"], cwd=destination, env=env,
                       check=True, timeout=600)
        browser = Path(subprocess.check_output([node, str(cli), "browser", "path"],
                                               cwd=destination, env=env, text=True, timeout=30).strip()).resolve(strict=True)
        if not browser.is_relative_to(destination.resolve()) or not browser.is_file():
            raise RuntimeError("Expected the pinned browser inside the isolated runtime")
        browser_version = subprocess.check_output([str(browser), "--version"], env=env,
                                                  text=True, timeout=30).strip()
        if browser_version.split()[-1] != CHROME_VERSION:
            raise RuntimeError("Unexpected Chrome for Testing version")
        manifest = {"version": CLI_VERSION, "files": {name: digest(assets / name) for name in ASSETS}}
        (destination / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        env_file = destination / "environment.sh"
        env_file.write_text(
            "# Source from the owner shell / private CI only. No credentials.\n"
            f"export PAUSIO_HYPERFRAMES_HOME={shlex.quote(str(destination.resolve()))}\n"
            f"export PAUSIO_HYPERFRAMES_BROWSER={shlex.quote(str(browser))}\n"
        )
        print(f"HyperFrames {CLI_VERSION}; {browser_version}; lock SHA256 {digest(destination / 'package-lock.json')}")
        print(f"source {shlex.quote(str(env_file))}")
        return env_file
    except BaseException:
        # Only the directory created by this invocation is removed.
        shutil.rmtree(destination)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", type=Path, default=Path.home() / "Library/Application Support/Pausio/HyperFrames" / CLI_VERSION)
    args = parser.parse_args()
    provision(args.destination)


if __name__ == "__main__":
    main()
