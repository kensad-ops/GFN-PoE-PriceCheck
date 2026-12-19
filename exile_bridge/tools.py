"""Managing Awakened PoE Trade and Exiled Exchange 2.

Managed tools are AppImages downloaded from their GitHub releases into
~/.local/share/exile-bridge/tools/<id>/<version>/, with a `current` symlink
pointing at the version to launch. Downloads are checked against the sha512
that electron-builder publishes in latest-linux.yml.

A tool can also use a custom command instead (for example an AUR package).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import paths
from .config import UserError
from .logs import log


@dataclass(frozen=True)
class Tool:
    id: str
    name: str
    game: str
    repo: str          # GitHub owner/name
    asset: str         # regex for the AppImage asset name; group 1 = version
    exe: str           # executable name inside the AppImage / package


TOOLS: dict[str, Tool] = {
    "apt": Tool("apt", "Awakened PoE Trade", "Path of Exile", "SnosMe/awakened-poe-trade",
                r"^Awakened-PoE-Trade-(.+)\.AppImage$", "awakened-poe-trade"),
    "ee2": Tool("ee2", "Exiled Exchange 2", "Path of Exile 2", "Kvan7/Exiled-Exchange-2",
                r"^Exiled-Exchange-2-(.+)\.AppImage$", "exiled-exchange-2"),
}


def get(tool_id: str) -> Tool:
    try:
        return TOOLS[tool_id]
    except KeyError:
        raise UserError(f"Unknown tool {tool_id!r} (known: {', '.join(TOOLS)}).") from None


@dataclass
class Release:
    version: str
    url: str
    size: int
    sha512: str | None
    published: str
    notes_url: str


# --------------------------------------------------------------------------- versions

def _version_key(v: str):
    return [int(p) if p.isdigit() else p for p in re.split(r"[.\-+]", v)]


def tool_dir(tool: Tool) -> Path:
    return paths.TOOLS_DIR / tool.id


def installed_versions(tool: Tool) -> list[str]:
    """Installed versions, newest first."""
    d = tool_dir(tool)
    if not d.is_dir():
        return []
    found = [p.name for p in d.iterdir() if p.is_dir() and not p.is_symlink() and any(p.glob("*.AppImage"))]
    return sorted(found, key=_version_key, reverse=True)


def current_version(tool: Tool) -> str | None:
    link = tool_dir(tool) / "current"
    if link.is_symlink() and link.resolve().is_dir():
        return link.resolve().name
    versions = installed_versions(tool)
    return versions[0] if versions else None


def appimage_path(tool: Tool, version: str | None = None) -> Path | None:
    version = version or current_version(tool)
    if not version:
        return None
    return next((tool_dir(tool) / version).glob("*.AppImage"), None)


def set_current(tool: Tool, version: str) -> None:
    if version not in installed_versions(tool):
        raise UserError(f"{tool.name} {version} isn't installed.")
    link = tool_dir(tool) / "current"
    tmp = link.with_name("current.tmp")
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    tmp.symlink_to(version)
    os.replace(tmp, link)
    log.info("%s: current version is now %s", tool.id, version)


def remove_version(tool: Tool, version: str) -> None:
    d = tool_dir(tool) / version
    if not d.is_dir():
        return
    if version == current_version(tool) and is_running(tool):
        raise UserError(f"Stop {tool.name} before removing the version it's running.")
    shutil.rmtree(d)
    link = tool_dir(tool) / "current"
    if link.is_symlink() and not link.exists():
        link.unlink()
        rest = installed_versions(tool)
        if rest:
            set_current(tool, rest[0])
    log.info("%s: removed %s", tool.id, version)


def prune(tool: Tool, keep: int) -> list[str]:
    """Delete old versions, keeping the newest `keep` and the current one."""
    current = current_version(tool)
    removed = []
    for v in installed_versions(tool)[max(keep, 1):]:
        if v != current:
            remove_version(tool, v)
            removed.append(v)
    return removed


# --------------------------------------------------------------------------- github

def _get_json(url: str):
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "exile-bridge"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise UserError("GitHub's rate limit for anonymous requests was reached. Try again in an hour.") from e
        raise UserError(f"GitHub request failed: HTTP {e.code}") from e
    except urllib.error.URLError as e:
        raise UserError(f"Can't reach GitHub: {e.reason}") from e


def _get_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "exile-bridge"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode()


def latest_release(tool: Tool) -> Release:
    data = _get_json(f"https://api.github.com/repos/{tool.repo}/releases/latest")
    assets = {a["name"]: a for a in data.get("assets", [])}
    for name, asset in assets.items():
        m = re.match(tool.asset, name)
        if not m:
            continue
        sha = None
        manifest = assets.get("latest-linux.yml")
        if manifest:
            try:
                text = _get_text(manifest["browser_download_url"])
                if name in text:
                    sha_m = re.search(r"^sha512:\s*(\S+)", text, re.M)
                    sha = sha_m.group(1) if sha_m else None
            except (urllib.error.URLError, OSError):
                log.warning("%s: couldn't read latest-linux.yml, the download won't be verified", tool.id)
        return Release(m.group(1), asset["browser_download_url"], asset["size"], sha,
                       data.get("published_at", ""), data.get("html_url", ""))
    raise UserError(f"The latest {tool.name} release has no Linux AppImage.")


def update_available(tool: Tool, release: Release) -> bool:
    current = current_version(tool)
    return current is None or _version_key(release.version) > _version_key(current)


def install(tool: Tool, release: Release, progress: Callable[[int, int], None] | None = None,
            cancelled: Callable[[], bool] | None = None) -> Path:
    """Download and verify a release, and make it the current version."""
    dest_dir = tool_dir(tool) / release.version
    filename = release.url.rsplit("/", 1)[-1]
    dest = dest_dir / filename
    if dest.exists():
        set_current(tool, release.version)
        return dest
    dest_dir.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(".part")
    digest = hashlib.sha512()
    log.info("%s: downloading %s", tool.id, release.url)
    req = urllib.request.Request(release.url, headers={"User-Agent": "exile-bridge"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp, part.open("wb") as out:
            total = int(resp.headers.get("Content-Length") or release.size or 0)
            done = 0
            while chunk := resp.read(1 << 16):
                if cancelled and cancelled():
                    raise UserError("Download cancelled.")
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        if release.sha512:
            got = base64.b64encode(digest.digest()).decode()
            if got != release.sha512:
                raise UserError(f"The {tool.name} download is corrupt (sha512 mismatch). Try again.")
        else:
            log.warning("%s: no checksum published, download not verified", tool.id)
        part.chmod(0o755)
        os.replace(part, dest)
    except BaseException:
        part.unlink(missing_ok=True)
        if not any(dest_dir.iterdir()):
            dest_dir.rmdir()
        raise
    set_current(tool, release.version)
    log.info("%s: installed %s", tool.id, release.version)
    return dest


# --------------------------------------------------------------------------- launching

def launch_command(cfg: dict, tool: Tool) -> list[str]:
    tc = cfg["tools"][tool.id]
    args = list(tc.get("args", []))
    if tc.get("source") == "custom":
        command = (tc.get("command") or "").strip()
        if not command:
            raise UserError(f"{tool.name} is set to a custom command, but the command is empty.")
        exe = shutil.which(command) or command
        if not os.access(exe, os.X_OK):
            raise UserError(f"{tool.name}: {command} isn't an executable.")
        return [exe, *args]
    image = appimage_path(tool)
    if image is None:
        raise UserError(f"{tool.name} isn't installed yet: install it from Settings > Trade tools.")
    return [str(image), *args]


def _processes(tool: Tool) -> list[int]:
    """PIDs of running instances, however they were started."""
    pids = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            exe = os.readlink(entry / "exe")
            argv0 = (entry / "cmdline").read_bytes().split(b"\0", 1)[0].decode(errors="replace")
        except OSError:
            continue
        # argv[0] covers packages that run the app through a shared electron binary.
        # Skip Electron's helper processes (zygote, renderer, ...): they go with the main one.
        if tool.exe in (os.path.basename(exe), os.path.basename(argv0)):
            try:
                cmdline = (entry / "cmdline").read_bytes()
            except OSError:
                continue
            if b"--type=" not in cmdline:
                pids.append(int(entry.name))
    return pids


def is_running(tool: Tool) -> bool:
    return bool(_processes(tool))


def launch(cfg: dict, tool: Tool) -> None:
    if is_running(tool):
        log.info("%s: already running", tool.id)
        return
    cmd = launch_command(cfg, tool)
    env = dict(os.environ)
    if not shutil.which("fusermount") and not shutil.which("fusermount3"):
        env["APPIMAGE_EXTRACT_AND_RUN"] = "1"  # no FUSE: unpack to /tmp instead of mounting
    paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
    logfile = paths.tool_log(tool.id).open("ab")
    logfile.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} starting: {' '.join(cmd)}\n".encode())
    logfile.flush()
    subprocess.Popen(cmd, stdout=logfile, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                     env=env, start_new_session=True, cwd=str(Path.home()))
    logfile.close()
    log.info("%s: launched %s", tool.id, cmd[0])


def stop(tool: Tool, timeout: float = 5.0) -> None:
    pids = _processes(tool)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and is_running(tool):
        time.sleep(0.1)
    for pid in _processes(tool):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if pids:
        log.info("%s: stopped", tool.id)


def status(cfg: dict, tool: Tool) -> str:
    tc = cfg["tools"][tool.id]
    if tc.get("source") == "custom":
        where = f"custom: {tc.get('command') or '(not set)'}"
    else:
        where = current_version(tool) or "not installed"
    return f"{'running' if is_running(tool) else 'stopped'}, {where}"
