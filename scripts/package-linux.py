#!/usr/bin/env python3
"""Prepare a runtime-only Linux x86-64 distribution using the pinned local dependencies."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PORTABLE = ROOT / "scripts/portable"
HELPERS = ROOT / "tools/ai-workspace"
DESKTOP = ROOT / "apps/desktop"
VERSION = json.loads((DESKTOP / "package.json").read_text())["version"]


def run(command, **kwargs):
    return subprocess.run(command, cwd=ROOT, check=True, **kwargs)


def output(command):
    return run(command, capture_output=True, text=True).stdout


def linux_binary(build_dir):
    run(["pnpm", "--dir", str(DESKTOP), "run", "build"])
    flags = [f"--remap-path-prefix={path}={alias}" for path, alias in
             ((Path.home(), "/build"), (ROOT, "/build/devman"), (build_dir, "/build/target"))]
    env = dict(os.environ, CARGO_TARGET_DIR=str(build_dir), CARGO_INCREMENTAL="0", CARGO_PROFILE_DEV_DEBUG="0",
               CARGO_ENCODED_RUSTFLAGS="\x1f".join(flags))
    run(["cargo", "build", "--offline", "--locked", "-p", "devman-desktop"], env=env)
    return build_dir / "debug/devman-desktop"


def third_party():
    metadata = json.loads(output(["cargo", "metadata", "--offline", "--locked", "--format-version", "1",
                                 "--filter-platform", "x86_64-unknown-linux-gnu"]))
    packages = {}
    for package in metadata["packages"]:
        if package["source"]:
            packages[("Rust", package["name"], package["version"])] = (
                Path(package["manifest_path"]).parent, package.get("license") or "",
                f"https://crates.io/crates/{package['name']}/{package['version']}",
            )

    def visit(dependencies):
        for name, package in dependencies.items():
            key = ("JavaScript", name, package["version"])
            if key in packages:
                continue
            directory = Path(package["path"])
            info = json.loads((directory / "package.json").read_text())
            license_name = info.get("license") or ""
            if isinstance(license_name, dict):
                license_name = license_name.get("type", "")
            packages[key] = (directory, license_name, f"https://www.npmjs.com/package/{name}/v/{package['version']}")
            visit(package.get("dependencies", {}))

    for app in (DESKTOP, HELPERS):
        for workspace in json.loads(output(["pnpm", "--dir", str(app), "list", "--prod", "--depth", "Infinity", "--json"])):
            visit(workspace.get("dependencies", {}))
    parts = ["DEV-MAN • Third-party dependency notices\n",
             "This inventory covers the locked Rust workspace and production JavaScript dependencies. "
             "Individual packages retain their respective licenses.\n"]
    license_texts = {}
    for (kind, name, version), (path, license_name, repository) in sorted(packages.items()):
        notices = [f"{kind} • {name} {version} • {license_name}", repository]
        entries = sorted(path.iterdir())
        for child in list(entries):
            if child.is_dir() and child.name.lower() in ("license", "licenses"):
                entries.extend(sorted(child.glob("*")))
        for file in entries:
            if not file.is_file() or file.is_symlink():
                continue
            if file.parent == path and not re.match(r"^(?:licen[sc]e|copying|notice|copyright|unlicense)(?:$|[-_.])", file.name, re.I):
                continue
            content = file.read_text(encoding="utf-8", errors="replace").strip()
            if not content:
                continue
            index = license_texts.setdefault(content, len(license_texts) + 1)
            notices.append(f"{file.name} → notice {index}")
        parts.append("\n".join(notices) + "\n")
    parts.extend(f"Notice {i}\n{body}\n" for body, i in license_texts.items())
    return "\n".join(parts)


def prepare(staging, binary):
    runtime = staging / "tools/ai-workspace"
    runtime.mkdir(parents=True)
    with binary.open("rb") as source:
        header = source.read(20)
    if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\x3e\x00":
        raise ValueError("Expected a 64-bit x86 Linux executable.")
    shutil.copyfile(binary, staging / "devman-desktop")
    run(["strip", "--strip-unneeded", str(staging / "devman-desktop")])
    shutil.copyfile(DESKTOP / "src-tauri/icons/icon.png", staging / "devman.png")
    for helper in ("navigation.py", "coding-files.py", "lumo_package.py", "paired_cli.py", "pair_windows.py", "pair_clipboard.py", "share_bridge.py", "shared_browser.mjs", "capture_dom.mjs"):
        shutil.copyfile(HELPERS / helper, runtime / helper)
    bundler, = (DESKTOP / "node_modules/.pnpm").glob("rolldown@*/node_modules/rolldown/bin/cli.mjs")
    for entry in ("server.mjs", "coding-server.mjs", "api-chat.mjs"):
        run(["node", str(bundler), str(HELPERS / entry), "--platform", "node", "--format", "esm",
             "--no-codeSplitting", "--minify", "--no-comments", "-o", str(runtime / entry)])
    for name in ("Start DEV-MAN.sh", "Install DEV-MAN.sh", "launch.py", "README.txt"):
        shutil.copyfile(PORTABLE / name, staging / name)
    (staging / "THIRD-PARTY.txt").write_text(third_party())
    # Only these runtime members are consumed by the launcher. Every input is
    # staged explicitly above, outside any user profile or broad checkout glob.
    files = runpy.run_path(str(PORTABLE / "launch.py"))["FILES"]
    sums = [f"{hashlib.sha256((staging / name).read_bytes()).hexdigest()}  {name}\n" for name in files]
    (staging / "SHA256SUMS").write_text("".join(sums))
    return sorted([*files, "SHA256SUMS", "Start DEV-MAN.sh", "Install DEV-MAN.sh", "README.txt"])


def scan(paths):
    # Source-map leakage, SQLite catalogs and common live credential encodings.
    # Generated dependency licenses include upstream author attribution.
    forbidden = [os.fsencode(str(Path.home())), os.fsencode(str(ROOT)),
                 b"-----BEGIN PRIVATE KEY-----", b"-----BEGIN OPENSSH PRIVATE KEY-----",
                 b"-----BEGIN RSA PRIVATE KEY-----"]
    private = re.compile(rb"(?:sk-(?:proj-|svcacct-)[A-Za-z0-9_-]{30,}|gh[pousr]_[A-Za-z0-9]{30,})")
    for path in paths:
        data = path.read_bytes()
        if data.startswith(b"SQLite format 3\0") or any(marker in data for marker in forbidden) or private.search(data):
            raise ValueError(f"Private material or a build-host path was found in {path.name}.")


def archive(staging, names, destination):
    with destination.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for name in names:
                path = staging / name
                info = tarfile.TarInfo("DEV-MAN/" + name)
                info.size = path.stat().st_size
                info.mode = 0o755 if name.endswith(".sh") or name == "devman-desktop" else 0o644
                with path.open("rb") as source:
                    tar.addfile(info, source)


def debian_package(staging, work, destination):
    root = work / "deb"
    binary_dir = root / "usr/bin"
    runtime = root / "usr/lib/devman-studio"
    entries = root / "usr/share/applications"
    control = root / "DEBIAN"
    for directory in (binary_dir, runtime, entries, control):
        directory.mkdir(parents=True)
    files = runpy.run_path(str(PORTABLE / "launch.py"))["FILES"]
    for name in (*files, "SHA256SUMS"):
        target = runtime / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(staging / name, target)
    (binary_dir / "devman-studio").write_text('#!/bin/sh\nexec /usr/bin/python3 -I /usr/lib/devman-studio/launch.py "$@"\n')
    (entries / "app.devman.studio.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=DEV-MAN\n"
        "Comment=Plan and build projects with your tools and AI assistants\n"
        "Exec=/usr/bin/devman-studio\nIcon=/usr/lib/devman-studio/devman.png\nTerminal=false\nCategories=Development;\n"
    )
    # Compute native dependencies from the ELF and Debian symbols files for
    # this distribution. Optional providers remain owned by each end user.
    debian = work / "debian"
    debian.mkdir()
    description = "DEV-MAN project studio for local inventory and AI collaboration"
    fields = f"Package: devman-studio\nArchitecture: amd64\nMaintainer: DEV-MAN Project\nDescription: {description}\n"
    (debian / "control").write_text("Source: devman-studio\nSection: devel\nPriority: optional\n\n" + fields)
    dependencies = subprocess.check_output(
        ["dpkg-shlibdeps", "-O", "-e" + str(runtime / "devman-desktop")], text=True, cwd=work,
    ).strip().removeprefix("shlibs:Depends=")
    if "libwebkit2gtk-4.1-0" not in dependencies:
        raise RuntimeError("Could not determine native desktop library dependencies.")
    (control / "control").write_text(
        f"{fields}Version: {VERSION}\nSection: devel\nPriority: optional\n"
        f"Depends: python3 (>= 3.9), libglib2.0-bin, {dependencies}\n"
        "Suggests: konsole | x-terminal-emulator, nodejs (>= 22), python3-gi, gir1.2-atspi-2.0\n"
    )
    for path in [root, *root.rglob("*")]:
        executable = path in (binary_dir / "devman-studio", runtime / "devman-desktop")
        path.chmod(0o755 if path.is_dir() or executable else 0o644)
    run(["dpkg-deb", "--root-owner-group", "--threads-max=1", "-Zxz", "-z6", "--build", str(root), str(destination)],
        env=dict(os.environ, SOURCE_DATE_EPOCH="1"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, help="prebuilt DEV-MAN binary with remapped host paths")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "target/public")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="devman-package-") as work, tempfile.TemporaryDirectory(
        prefix=".devman-package-", dir=args.output_dir
    ) as outgoing:
        staging = Path(work) / "DEV-MAN"
        binary = args.binary.resolve() if args.binary else linux_binary(Path(work) / "target")
        names = prepare(staging, binary)
        scan([staging / name for name in names])
        # Tauri compresses the frontend on embed. Scan its uncompressed inputs too.
        scan(file for file in (DESKTOP / "dist").rglob("*") if file.is_file())
        portable = Path(outgoing) / f"DEV-MAN-{VERSION}-linux-x86_64.tar.gz"
        deb = Path(outgoing) / f"devman-studio_{VERSION}_amd64.deb"
        archive(staging, names, portable)
        debian_package(staging, Path(work), deb)
        for package in (portable, deb):
            checksum = hashlib.sha256(package.read_bytes()).hexdigest()
            package.with_name(package.name + ".sha256").write_text(f"{checksum}  {package.name}\n")
        for product in sorted(Path(outgoing).iterdir()):
            product.chmod(0o644)
            destination = args.output_dir / product.name
            os.replace(product, destination)
            print(destination)


if __name__ == "__main__":
    main()
