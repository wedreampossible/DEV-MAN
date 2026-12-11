"""Inspect Lumo Desktop or install Proton's verified Debian package."""
import configparser
import contextlib
from dataclasses import dataclass, asdict
from email.parser import Parser
import fcntl
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

MANIFEST = "https://proton.me/download/lumo/desktop/linux/v1/version.json"
HOSTS = {"proton.me", "lumo.protondownload.com"}
SYSTEM_EXECUTABLE = Path("/usr/bin/lumo-desktop")
SYSTEM_DESKTOP = Path("/usr/share/applications/lumo.desktop")
PACKAGE_LIMIT = 512 * 1024 * 1024


class SetupError(Exception):
    """Message suitable for display without command output or account details."""


@dataclass
class Report:
    installed: bool
    supported: bool
    message: str
    cli_installed: bool = False
    cli_path: str | None = None


def trusted_url(url):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in HOSTS or parts.fragment:
        raise SetupError("Proton returned an unexpected download location.")
    return url


class ProtonRedirects(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return super().redirect_request(request, fp, code, msg, headers, trusted_url(newurl))


def fetch(url):
    request = Request(trusted_url(url), headers={"User-Agent": "DEV-MAN/0.1"})
    return build_opener(ProtonRedirects()).open(request, timeout=30)


def installed():
    # Prefer the system pair also preferred by the native launcher. A stale
    # per-user entry must not hide a working Debian installation.
    if SYSTEM_DESKTOP.is_file() and SYSTEM_EXECUTABLE.is_file() and os.access(SYSTEM_EXECUTABLE, os.X_OK):
        return True
    home = Path.home()
    desktop = home / ".local/share/applications/lumo.desktop"
    if not desktop.is_file():
        return False
    try:
        info = configparser.ConfigParser(interpolation=None, strict=False)
        info.read(desktop, encoding="utf-8")
        command = shlex.split(info["Desktop Entry"]["Exec"])[0]
    except (configparser.Error, IndexError, KeyError, OSError, UnicodeError, ValueError):
        return False
    if command == "lumo-desktop":
        choices = [home / ".local/bin/lumo-desktop", Path("/usr/bin/lumo-desktop"), Path("/usr/local/bin/lumo-desktop")]
    else:
        program = Path(command)
        choices = [program] if program.is_absolute() and program.name == "lumo-desktop" else []
    return any(path.is_file() and os.access(path, os.X_OK) for path in choices)


def supported():
    tools = ("dpkg", "dpkg-deb", "pkexec", "apt-get")
    if not Path("/etc/debian_version").is_file() or not all(os.access("/usr/bin/" + name, os.X_OK) for name in tools):
        return False
    arch = subprocess.run(["/usr/bin/dpkg", "--print-architecture"], capture_output=True, timeout=5, check=False)
    return arch.returncode == 0 and arch.stdout.strip() == b"amd64"


def cli_executable():
    home = Path.home()
    for path in (home / ".local/bin/lumo", Path("/usr/local/bin/lumo"), Path("/usr/bin/lumo")):
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def inspect():
    present, compatible = installed(), supported()
    cli = cli_executable()
    cli_present = cli is not None
    cli_str = str(cli) if cli is not None else None
    if present and cli_present:
        message = "Lumo Desktop and Lumo Code CLI are installed."
    elif present:
        message = "Lumo Desktop is installed."
    elif compatible and cli_present:
        message = "Lumo Code CLI is installed; Lumo Desktop is available to install on this computer."
    elif compatible:
        message = "Lumo Desktop is available to install on this computer."
    elif cli_present:
        message = "Lumo Code CLI is installed. Automatic Lumo Desktop installation supports 64-bit Intel and AMD Debian or Ubuntu systems with APT and PolicyKit."
    else:
        message = "Automatic installation supports 64-bit Intel and AMD Debian or Ubuntu systems with APT and PolicyKit. You can still open Lumo in a browser."
    return Report(present, compatible, message, cli_installed=cli_present, cli_path=cli_str)


@contextlib.contextmanager
def installation_lock():
    uid = os.getuid()
    directory = Path("/run/user") / str(uid)
    if not directory.is_dir():
        directory = Path.home() / ".cache" / "devman-installs"
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o077:
        raise SetupError("A private user directory is required for installation.")
    fd = os.open(directory / "lumo-install.lock", os.O_NOFOLLOW | os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "rb+") as lock:
        info = os.fstat(lock.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or info.st_nlink != 1:
            raise SetupError("The local installation lock is unavailable.")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SetupError("Another Lumo installation is in progress. Check again when it finishes.") from exc
        yield


def release():
    limit = 256 * 1024
    with fetch(MANIFEST) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise SetupError("The Proton release manifest exceeds its size limit.")
    try:
        for entry in json.loads(data)["Releases"]:
            if entry.get("CategoryName") != "Stable":
                continue
            version = entry["Version"]
            if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+(?:[-+~][A-Za-z0-9.+~-]+)?", version):
                continue
            for package in entry["File"]:
                url = trusted_url(package["Url"])
                if not urlsplit(url).path.endswith("_amd64.deb"):
                    continue
                checksum = package["Sha512CheckSum"].lower()
                if re.fullmatch(r"[0-9a-f]{128}", checksum):
                    return url, checksum, version
    except (AttributeError, KeyError, TypeError, ValueError):
        pass
    raise SetupError("No verified stable Lumo package for this system was found in Proton’s release manifest.")


def download(url, checksum, path):
    digest = hashlib.sha512()
    size = 0
    with fetch(url) as response, path.open("xb") as target:
        while chunk := response.read(1024 * 1024):
            size += len(chunk)
            if size > PACKAGE_LIMIT:
                raise SetupError("The Lumo package exceeds its size limit.")
            digest.update(chunk)
            target.write(chunk)
    if not size or digest.hexdigest() != checksum:
        raise SetupError("The download failed Proton’s SHA-512 check. Try downloading it again.")


def verify_deb(path, version):
    proc = subprocess.run(["/usr/bin/dpkg-deb", "--field", str(path), "Package", "Version", "Architecture"],
                          capture_output=True, timeout=30, check=False)
    fields = Parser().parsestr(proc.stdout.decode("utf-8", errors="replace"))
    if proc.returncode or (fields["Package"], fields["Version"], fields["Architecture"]) != ("lumo", version, "amd64"):
        raise SetupError("The package identity, version, or architecture does not match Proton’s release.")


def install():
    state = inspect()
    if state.installed:
        return state
    if not state.supported:
        raise SetupError(state.message)
    with installation_lock():
        if installed():
            return inspect()
        url, checksum, version = release()
        with tempfile.TemporaryDirectory(prefix="devman-lumo-", dir="/tmp") as staging:
            archive = Path(staging) / "lumo.deb"
            download(url, checksum, archive)
            verify_deb(archive, version)
            # The unprivileged process finishes both verifications before pkexec.
            # The desktop's PolicyKit agent owns authentication and cancellation.
            proc = subprocess.run(["/usr/bin/pkexec", "--disable-internal-agent", "/usr/bin/apt-get",
                                   "--no-install-recommends", "--no-remove", "--yes", "install", str(archive)],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  check=False)
            if proc.returncode == 126:
                raise SetupError("Installation was cancelled.")
            if proc.returncode == 127:
                raise SetupError("Administrator approval was unavailable or declined.")
            if proc.returncode:
                raise SetupError("APT could not finish the installation. Check package-manager activity and network access, then try again.")
        state = inspect()
        if not state.installed:
            raise SetupError("APT finished, but the Lumo Desktop launcher is unavailable. Check the installation and try again.")
        return state


def main(args):
    try:
        if args == ["status"]:
            state = inspect()
        elif args == ["install"]:
            state = install()
        else:
            raise SetupError("Choose status or install.")
        print(json.dumps(asdict(state)))
        return 0
    except (SetupError, OSError, subprocess.SubprocessError, HTTPException, ValueError) as exc:
        message = str(exc) if isinstance(exc, SetupError) else "Could not complete the Lumo check or download. Check your connection and try again."
        try:
            state = inspect()
            state.message = message
        except (OSError, subprocess.SubprocessError):
            state = Report(False, False, message)
        print(json.dumps(asdict(state)))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
