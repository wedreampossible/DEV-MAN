"""Pass only completed replies to the user's separately installed project publisher."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

LIMIT = 4 * 1024 * 1024
PROVIDERS = ("ChatGPT", "Gemini", "Codex", "Antigravity")


def publisher():
    path = Path.home() / ".local/bin/devman-share-response"
    try:
        if path.lstat().st_uid != os.getuid():
            return None
        path = path.resolve(strict=True)
        mode = path.stat()
        if stat.S_ISREG(mode.st_mode) and mode.st_uid == os.getuid() and not mode.st_mode & 0o022 and os.access(path, os.X_OK):
            return path
    except OSError:
        pass
    return None


def call(args, data=None, output=False):
    binary = publisher()
    if not binary:
        return None
    try:
        return subprocess.run([str(binary), *args], input=data if data is not None else b"",
                              stdout=subprocess.PIPE if output else subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None


def enabled(project):
    status = call(["--check", "--project", str(project)])
    return status is not None and status.returncode == 0


def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if path.resolve() != path or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Private storage is unavailable.")
    return path


def spool(project, create=True):
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")
    if not base.is_absolute():
        raise ValueError("Private storage is unavailable.")
    scope = hashlib.sha256(os.fsencode(str(project))).hexdigest()
    root = base / "devman-response-outbox"
    if not create and not (root / scope).exists():
        return None
    return private_dir(private_dir(root) / scope)


def drain(project):
    directory = spool(project, create=False)
    if directory is None:
        return
    # The publisher deduplicates stable IDs if two clients drain concurrently.
    for path in sorted(directory.glob("*.json"))[:64]:
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > 6 * LIMIT + 512:
                continue
            entry = json.loads(path.read_bytes())
            if entry["provider"] not in PROVIDERS or not isinstance(entry["text"], str):
                continue
            data = entry["text"].encode()
            if len(data) > LIMIT or len(path.stem) != 64 or any(c not in "0123456789abcdef" for c in path.stem):
                continue
            res = call(["--provider", entry["provider"], "--project", str(project), "--id", path.stem], data)
            if not res or res.returncode:
                break
            path.unlink(missing_ok=True)
        except FileNotFoundError:
            continue


def publish(project, provider, key, text):
    if provider not in PROVIDERS or not text.strip() or len(text.encode()) > LIMIT or not key or len(key) > 1024:
        raise ValueError("Invalid completed response.")
    if not enabled(project):
        return {"sharing": False, "message": "Project response sharing is unavailable."}
    key = hashlib.sha256(json.dumps([str(project), provider, key], ensure_ascii=False).encode()).hexdigest()
    directory = spool(project)
    target = directory / (key + ".json")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as f:
        json.dump({"provider": provider, "text": text}, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, target)
    drain(project)
    return {"sharing": True, "message": "Reply saved locally for delivery to the Drive collaboration folder." if target.exists()
            else "Reply queued for the Drive collaboration folder."}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["check", "open", "context", "publish"])
    parser.add_argument("--project", required=True)
    parser.add_argument("--provider", choices=PROVIDERS)
    args = parser.parse_args()
    project = Path(args.project).resolve(strict=True)
    if not project.is_dir() or project in (Path.home(), Path("/")):
        raise ValueError("Choose a registered project.")
    if args.action == "check":
        configured = enabled(project)
        message = ""
        if configured:
            drain(project)
        if configured and args.provider:
            scope = hashlib.sha256((str(project) + "\0" + args.provider).encode()).hexdigest()
            runtime = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
            stamp = runtime / "devman-window-pairs" / (scope + ".capture.json")
            try:
                info = stamp.lstat()
                if runtime.is_absolute() and stamp.resolve() == stamp and stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077 and info.st_size < 2048:
                    note = json.loads(stamp.read_bytes()).get("message")
                    messages = {
                        "Waiting for a recognizable finished answer in the project browser.",
                        "Project browser connected. Sign in and send a new message there.",
                        "Reply queued for the Drive collaboration folder.",
                        "Reply saved locally for delivery to the Drive collaboration folder.",
                        "Sharing browser closed. Open it to capture new project replies.",
                        "This answer exceeded the supported size or could not be read.",
                        "Sharing is waiting for the project publisher. Keep the window open to retry."
                    }
                    if note in messages:
                        message = note
            except (OSError, ValueError, AttributeError, TypeError):
                pass
        return {"sharing": configured, "message": message}
    if args.action == "publish":
        raw = sys.stdin.buffer.read(6 * LIMIT + 4096)
        obj = json.loads(raw)
        return publish(project, args.provider, obj["key"], obj["text"])
    if not enabled(project):
        raise ValueError("Choose a project with a configured Drive publisher.")
    if args.action == "context":
        res = call(["--context", "--project", str(project)], output=True)
        if not res or res.returncode or not res.stdout.strip():
            raise ValueError("Shared context is unavailable. Open the shared replies folder.")
        if len(res.stdout) > 24_000:
            return {"error": "The shared context is larger than the coding draft. Choose Read shared replies to select an excerpt."}
        return {"message": "Shared context loaded for review.", "reply": res.stdout.decode("utf-8")}
    res = call(["--open", "--project", str(project)])
    if not res or res.returncode:
        raise ValueError("Could not open this project's shared replies folder.")
    return {"message": "Opened the project's shared replies."}


if __name__ == "__main__":
    try:
        print(json.dumps(main()))
    except (ValueError, KeyError, TypeError, OSError):
        print(json.dumps({"error": "Could not complete project response sharing. Check the local publisher or open the shared folder."}))
