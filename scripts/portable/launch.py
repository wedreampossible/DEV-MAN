#!/usr/bin/env python3
"""Start or install a DEV-MAN Linux build using the current user's profile."""
import argparse
import ctypes
import fcntl
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

FILES = (
    "devman-desktop", "devman.png", "launch.py", "THIRD-PARTY.txt",
    "tools/ai-workspace/api-chat.mjs", "tools/ai-workspace/navigation.py",
    "tools/ai-workspace/paired_cli.py", "tools/ai-workspace/pair_windows.py",
    "tools/ai-workspace/share_bridge.py", "tools/ai-workspace/shared_browser.mjs", "tools/ai-workspace/capture_dom.mjs",
    "tools/ai-workspace/pair_clipboard.py", "tools/ai-workspace/lumo_package.py", "tools/ai-workspace/server.mjs", "tools/ai-workspace/coding-server.mjs", "tools/ai-workspace/coding-files.py",
)


def digest(path):
    with path.open("rb") as stream:
        checksum = hashlib.sha256()
        for chunk in iter(lambda: stream.read(256 * 1024), b""):
            checksum.update(chunk)
        return checksum.hexdigest()


def check_package(root):
    manifest = root / "SHA256SUMS"
    content = manifest.read_bytes()
    expected = {}
    for line in content.decode("ascii").splitlines():
        checksum, path = line.split("  ", 1)
        if path not in FILES or path in expected:
            raise ValueError("The DEV-MAN file list is invalid.")
        expected[path] = checksum
    if set(expected) != set(FILES):
        raise ValueError("The DEV-MAN package is incomplete. Extract the entire archive.")
    for name, checksum in expected.items():
        path = root / name
        if path.resolve() != path or not path.is_file() or digest(path) != checksum:
            raise ValueError(f"Integrity check failed for {name}. Extract a fresh copy.")
    return hashlib.sha256(content).hexdigest()


def check_host():
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        raise ValueError("This build requires a 64-bit x86 Linux desktop.")
    libc_version = platform.libc_ver()
    if libc_version[0] != "glibc" or tuple(map(int, libc_version[1].split(".")[:2])) < (2, 39):
        raise ValueError("This build requires glibc 2.39 or newer.")
    for library in ("libgtk-3.so.0", "libsoup-3.0.so.0", "libwebkit2gtk-4.1.so.0"):
        try:
            shared_library = ctypes.CDLL(library)
        except OSError as error:
            raise ValueError(f"Install the Linux runtime for {library} before opening DEV-MAN.") from error
        if library.startswith("libwebkit"):
            version = tuple(getattr(shared_library, f"webkit_get_{part}_version")() for part in ("major", "minor", "micro"))
            if version < (2, 41, 90):
                raise ValueError("Install WebKitGTK 4.1 version 2.42 or newer before opening DEV-MAN.")


def xdg_root(variable, fallback):
    value = Path(os.environ.get(variable) or fallback).expanduser()
    if not value.is_absolute():
        raise ValueError(f"{variable} must be an absolute path.")
    return value.resolve()


def stage(source, parent, build):
    for directory in (parent.parent, parent):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = directory.lstat()
        if directory.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError(f"A private user-owned application directory is required at {directory}.")
    destination = parent / build
    with (parent / ".stage.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if destination.exists():
            if destination.is_symlink() or check_package(destination) != build:
                raise ValueError(f"Damaged runtime in {destination}. Remove that runtime and reopen DEV-MAN.")
            return destination
        with tempfile.TemporaryDirectory(prefix=".staging-", dir=parent) as temp:
            staged = Path(temp) / "runtime"
            staged.mkdir(mode=0o700)
            for name in (*FILES, "SHA256SUMS"):
                target = staged / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / name, target)
                target.chmod(0o700 if name == "devman-desktop" else 0o600)
            if check_package(staged) != build:
                raise ValueError("The source package changed while copying. Try again.")
            staged.rename(destination)
    return destination


def desktop_arg(path):
    # Desktop Entry values first undergo string unescaping, then Exec quoting.
    if any(ord(char) < 32 for char in str(path)):
        raise ValueError("The launcher path must not contain control characters.")
    quoted = str(path).replace("%", "%%")
    for special in ('\\', '"', chr(36), chr(96)):
        quoted = quoted.replace(special, '\\' + special)
    return '"' + quoted.replace('\\', '\\\\') + '"'


def install_entry(data, runtime, workspace):
    apps = data / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    args = [desktop_arg(sys.executable), "-I", desktop_arg(runtime / "launch.py")]
    if workspace:
        args.extend(["--workspace", desktop_arg(workspace)])
    icon = str(runtime / "devman.png").replace("\\", "\\\\")
    entry = "\n".join([
        "[Desktop Entry]", "Type=Application", "Name=DEV-MAN",
        "Comment=Plan and build projects with your tools and AI assistants",
        "Exec=" + " ".join(args), "Icon=" + icon, "Terminal=false",
        "Categories=Development;", "",
    ])
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=apps, delete=False) as temp:
        temp.write(entry)
    os.replace(temp.name, apps / "app.devman.studio.desktop")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--install", action="store_true", help="install into this user's Applications menu")
    actions.add_argument("--check", action="store_true", help="verify the package and native runtime dependencies")
    parser.add_argument("--workspace", type=Path, help="existing folder for project coding sessions")
    args = parser.parse_args()
    os.umask(0o077)
    root = Path(__file__).resolve().parent
    build = check_package(root)
    check_host()
    if args.check:
        print("Verified DEV-MAN runtime files, x86-64 architecture and required desktop libraries.")
        return
    workspace_arg = args.workspace or os.environ.get("DEVMAN_WORKSPACE")
    workspace = Path(workspace_arg).expanduser().resolve() if workspace_arg else None
    if workspace and not workspace.is_dir():
        raise ValueError("Choose an existing directory for --workspace.")
    data = xdg_root("XDG_DATA_HOME", Path.home() / ".local/share")
    installed = data / "devman-studio" / "releases"
    if args.install:
        runtime = stage(root, installed, build)
        install_entry(data, runtime, workspace)
        print("Installed DEV-MAN. Open it from your Applications menu.")
        return
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise ValueError("Open DEV-MAN from a graphical Linux desktop session.")
    cache = xdg_root("XDG_CACHE_HOME", Path.home() / ".cache")
    if root in (installed / build, Path("/usr/lib/devman-studio")):
        runtime = root
    else:
        runtime = stage(root, cache / "devman-studio" / "releases", build)
    if workspace is None:
        workspace = Path.home() / "DEV-MAN Projects"
        workspace.mkdir(mode=0o700, exist_ok=True)
    os.environ["DEVMAN_WORKSPACE"] = str(workspace)
    os.chdir(workspace)
    os.execv(runtime / "devman-desktop", ["devman-desktop"])


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, UnicodeError) as problem:
        message = f"DEV-MAN — {problem}"
        print(message, file=sys.stderr)
        if not sys.stderr.isatty() and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            if shutil.which("notify-send"):
                subprocess.run(["notify-send", "DEV-MAN", str(problem)], check=False)
        sys.exit(1)
