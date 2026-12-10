"""Linux descriptor-relative, bounded source editing for the DEV-MAN coding connector."""
import contextlib
import ctypes
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys

MAX_FILE = 256 * 1024
DIRECTORY = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC
SOURCE = frozenset((
    "rs svelte vue ts tsx js jsx mjs cjs py go c h cc cpp hpp ino java kt kts swift "
    "gd gdshader gdshaderinc tscn tres lua cs rb dart zig html css scss less md svg "
    "glsl vert frag hlsl wgsl musicxml ly"
).split())
EXCLUDED = frozenset("node_modules target build dist vendor venv __pycache__ coverage backups secrets credentials private keyring keystore".split())
SYSTEM_ROOTS = frozenset("etc usr bin sbin lib lib64 sys proc dev boot root var opt".split())
CONTROL = frozenset(("agents.md", "claude.md", "gemini.md", "copilot-instructions.md", "security.md", "setup.py", "conftest.py", "sitecustomize.py", "usercustomize.py"))
PRIVATE_NAME = re.compile(r"(?:^|[-_.])(?:secrets?|credentials?|passwords?|passwd|auth[-_]?tokens?|api[-_]?keys?|private[-_]?keys?)(?:[-_.]|$)", re.I)
PRIVATE_TEXT = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\b(?:sk-(?:ant-|proj-|svcacct-)?[\w-]{24,}|gh[pousr]_[A-Za-z\d]{24,}|github_pat_\w{30,}|AIza[\w-]{35}|(?:AKIA|ASIA)[A-Z0-9]{16})")
HOST = Path(__file__).resolve().parent


def blocked(parts):
    lower = tuple(part.lower() for part in parts)
    if any(not part or part.startswith(".") or part in EXCLUDED or PRIVATE_NAME.search(part)
           or any(ord(char) < 32 or 127 <= ord(char) < 160 for char in part) for part in lower):
        return True
    pairs = set(zip(lower, lower[1:]))
    return bool(pairs.intersection({("tools", "ai-workspace"), ("src-tauri", "permissions"),
                                    ("src-tauri", "capabilities"), ("src-tauri", "gen")}))


def path_parts(value, *, directory=False):
    if directory and value == ".":
        return ()
    if not isinstance(value, str) or len(value.encode()) > 1024 or "\\" in value:
        raise ValueError("Use a project-relative source path.")
    parts = tuple(value.split("/"))
    if len(parts) > 32 or blocked(parts):
        raise ValueError("That path is outside the available project source.")
    if not directory and not source_name(parts[-1]):
        raise ValueError("Select a supported source file. Private files and project control files are excluded.")
    return parts


def source_name(name):
    return name.lower() not in CONTROL and Path(name).suffix.lower()[1:] in SOURCE


def mount_id(fd):
    with open(f"/proc/self/fdinfo/{fd}", encoding="ascii") as details:
        for line in details:
            if line.startswith("mnt_id:"):
                return line.strip()
    raise ValueError("This Linux host cannot verify the workspace mount.")


@contextlib.contextmanager
def walk(start, parts, *, same_mount=True):
    current = os.dup(start)
    try:
        mount = mount_id(start) if same_mount else None
        for part in parts:
            child = os.open(part, DIRECTORY, dir_fd=current)
            os.close(current)
            current = child
            if same_mount and mount_id(current) != mount:
                raise ValueError("Nested mounts are outside this project.")
        yield current
    finally:
        os.close(current)


@contextlib.contextmanager
def open_root(value):
    root = Path(value)
    forbidden = {Path("/"), Path("/tmp"), Path("/mnt"), Path("/media"), Path("/run"), Path("/home")}
    home = Path.home()
    if (not root.is_absolute() or value.startswith("//") or blocked(root.parts[1:])
            or root in (*home.parents, home) or root in forbidden
            or root == HOST or HOST in root.parents or (len(root.parts) > 1 and root.parts[1] in SYSTEM_ROOTS)):
        raise ValueError("Choose a dedicated, absolute project directory outside system and private folders.")
    system = os.open("/", DIRECTORY)
    try:
        with walk(system, root.parts[1:], same_mount=False) as fd:
            info = os.fstat(fd)
            if home.is_dir() and os.path.samestat(info, home.stat()):
                raise ValueError("Choose a project folder inside your home directory.")
            if info.st_uid != os.getuid() or info.st_mode & 0o002:
                raise ValueError("Choose a project directory owned by you and protected from public writes.")
            yield root, fd, f"{info.st_dev}-{info.st_ino}"
    finally:
        os.close(system)


def inspect_file(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
            or info.st_mode & 0o7000 or info.st_size > MAX_FILE):
        raise ValueError("Only single-link, user-owned regular source files up to 256 KiB are available.")


def checked_text(data):
    if len(data) > MAX_FILE:
        raise ValueError("Source files are limited to 256 KiB.")
    text = data.decode("utf-8")
    if any((ord(char) < 32 and char not in "\r\n\t") or 127 <= ord(char) < 160 for char in text) or PRIVATE_TEXT.search(text):
        raise ValueError("This file contains binary data, control characters, or a recognizable credential.")
    return text


def revision(info):
    return info.st_dev, info.st_ino, info.st_nlink, info.st_size, info.st_ctime_ns, info.st_mtime_ns


def read_version(stream):
    before = os.fstat(stream.fileno())
    inspect_file(before)
    stream.seek(0)
    data = stream.read(MAX_FILE + 1)
    text = checked_text(data)
    if revision(before) != revision(os.fstat(stream.fileno())):
        raise ValueError("The source changed during the read. Read it again.")
    return before, text, hashlib.sha256(data).hexdigest()


def list_files(fd, parts, args):
    entries = []
    names = os.scandir(fd)
    with names:
        for index, entry in enumerate(names):
            if index >= 20000:
                raise ValueError("Choose a smaller directory to list.")
            if entry.name <= args["after"] or blocked((*parts, entry.name)):
                continue
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                entries.append((entry.name, "directory"))
            elif source_name(entry.name):
                try:
                    inspect_file(info)
                except ValueError:
                    continue
                entries.append((entry.name, "file"))
    entries.sort()
    page = entries[:100]
    return {"entries": [{"name": key, "kind": kind} for key, kind in page],
            "next_after": page[-1][0] if len(entries) > len(page) else None}


def match_directory(fd, root, parts):
    # Reject a concurrent directory move or symlink swap before publishing.
    with open_root(str(root)) as (_, current_root, _), walk(current_root, parts) as verified:
        if not os.path.samestat(os.fstat(fd), os.fstat(verified)):
            raise ValueError("The project directory changed. Reopen the project.")


def publish_new(fd, temp, name):
    # Linux supports atomic no-clobber rename on filesystems such as exFAT
    # which do not support hard links.
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is not None:
        if rename(fd, os.fsencode(temp), fd, os.fsencode(name), 1) == 0:
            return
        error = ctypes.get_errno()
        if error not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
            raise OSError(error, os.strerror(error))
    os.link(temp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)


def sync_directory(directory):
    try:
        os.fsync(directory)
    except OSError as error:
        if error.errno not in (errno.EINVAL, errno.EOPNOTSUPP):
            raise


def publish(fd, name, data, original, verify_directory):
    checked_text(data)
    temp = ".devman-edit-" + secrets.token_hex(16)
    temp_fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
    try:
        with os.fdopen(temp_fd, "wb") as stage:
            stage.write(data)
            stage.flush()
            if original:
                stream, before = original
                if os.fstat(temp_fd).st_gid != before.st_gid:
                    os.fchown(temp_fd, -1, before.st_gid)
                os.fchmod(temp_fd, stat.S_IMODE(before.st_mode))
                original_attrs = set(os.listxattr(stream.fileno()))
                staged_attrs = set(os.listxattr(temp_fd))
                if "system.posix_acl_access" in staged_attrs - original_attrs:
                    os.removexattr(temp_fd, "system.posix_acl_access")
                for attr in original_attrs:
                    attr_value = os.getxattr(stream.fileno(), attr)
                    if attr not in staged_attrs or os.getxattr(temp_fd, attr) != attr_value:
                        os.setxattr(temp_fd, attr, attr_value)
            os.fsync(temp_fd)
        verify_directory()
        if original:
            if revision(os.stat(name, dir_fd=fd, follow_symlinks=False)) != revision(original[1]):
                raise ValueError("The file changed before the edit. Read it again.")
            os.replace(temp, name, src_dir_fd=fd, dst_dir_fd=fd)
        else:
            publish_new(fd, temp, name)
        sync_directory(fd)
    finally:
        try:
            os.unlink(temp, dir_fd=fd)
        except FileNotFoundError:
            pass
    return {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def perform(root, root_fd, action, args):
    listing = action == "list_source_files"
    create_directory = action == "create_source_directory"
    parts = path_parts(args["directory"] if listing else args["path"], directory=listing or create_directory)
    if create_directory and not parts:
        raise ValueError("Choose a new directory name within the project.")
    full_path = root.joinpath(*parts)
    if blocked(full_path.parts[1:]) or full_path == HOST or HOST in full_path.parents:
        raise ValueError("Application control files are outside the editable project sources.")
    if listing:
        with walk(root_fd, parts) as directory:
            return list_files(directory, full_path.parts[1:], args)
    parent, name = parts[:-1], parts[-1]
    with walk(root_fd, parent) as directory:
        def verify():
            return match_directory(directory, root, parent)
        if create_directory:
            fcntl.flock(directory, fcntl.LOCK_EX)
            verify()
            os.mkdir(name, mode=0o700, dir_fd=directory)
            sync_directory(directory)
            return {"path": args["path"], "kind": "directory"}
        if action == "create_source_file":
            fcntl.flock(directory, fcntl.LOCK_EX)
            return publish(directory, name, args["content"].encode(), None, verify)
        if action not in ("read_source_file", "replace_source_text"):
            raise ValueError("Unknown source operation.")
        if action == "replace_source_text":
            fcntl.flock(directory, fcntl.LOCK_EX)
        inspect_file(os.stat(name, dir_fd=directory, follow_symlinks=False))
        opened = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
        with os.fdopen(opened, "rb") as stream:
            if mount_id(opened) != mount_id(directory):
                raise ValueError("Mounted source files are outside this project.")
            before, text, sha = read_version(stream)
            if action == "read_source_file":
                offset, length = args["offset"], args["length"]
                end = min(len(text), offset + min(length, 12000))
                if offset < 0 or offset > len(text) or length < 1:
                    raise ValueError("Invalid source excerpt range.")
                verify()
                return {"path": args["path"], "sha256": sha, "text": text[offset:end], "offset": offset,
                        "next_offset": end if end < len(text) else None}
            old, new = args["old_text"], args["new_text"]
            if sha != args["expected_sha256"]:
                raise ValueError("The reviewed SHA-256 is stale. Read the current file before editing.")
            start = text.find(old)
            if not old or start < 0 or text.find(old, start + 1) >= 0:
                raise ValueError("The old text must identify exactly one passage in the current file.")
            result = text.replace(old, new, 1).encode()
            return publish(directory, name, result, (stream, before), verify)


def main():
    value, expected, action = sys.argv[1:]
    with open_root(value) as (root, directory, identity):
        if action == "check":
            return {"identity": identity}
        if expected != identity:
            raise ValueError("The project folder has changed. Reconnect to the intended project.")
        args = json.loads(sys.stdin.buffer.read(512 * 1024))
        return perform(root, directory, action, args)


if __name__ == "__main__":
    try:
        print(json.dumps(main()))
    except (UnicodeError, OSError, ValueError) as problem:
        if isinstance(problem, FileExistsError):
            message = "That source path already exists. Choose a new name or inspect the existing entry."
        elif isinstance(problem, FileNotFoundError):
            message = "The requested source path or its parent does not exist."
        elif isinstance(problem, UnicodeError):
            message = "Only UTF-8 source text is supported."
        elif isinstance(problem, OSError):
            message = "The source operation was refused. Check path safety, permissions, and filesystem support."
        else:
            message = str(problem)
        print(json.dumps({"error": message}))
