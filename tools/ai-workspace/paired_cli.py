"""Run one reviewed DEV-MAN turn through an installed subscription CLI on Linux."""

import json
import os
from pathlib import Path
import re
import runpy
import uuid
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import time

CLIENTS = {"gemini": ("agy", "Antigravity"), "codex": ("codex", "Codex")}
MAX_PROMPT = 24_000
MAX_REQUEST = 160_000  # One JSON string may escape each byte as a Unicode escape.
MAX_REPLY = 65_536
MAX_STREAM = 8 * 1024 * 1024
TIMEOUT = 180
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# Strip OSC (including OSC 8 / 52), DCS, CSI, and remaining C0/C1 controls.
TERMINAL = re.compile(
    r"(?:\x1b\]|\x9d).*?(?:\x07|\x1b\\|\x9c|$)"
    r"|(?:\x1b[P_^X]|[\x90\x98\x9e\x9f]).*?(?:\x1b\\|\x9c|$)"
    r"|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]|\x1b[ -/]*[@-~]"
    r"|[\x00-\x08\x0b-\x1f\x7f-\x9f]", re.DOTALL,
)
LOGIN_ENV = (
    "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "XDG_CONFIG_HOME",
    "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR",
    "DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_DISPLAY", "CODEX_HOME",
    "HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY",
    "https_proxy", "http_proxy", "all_proxy", "no_proxy",
    "SSL_CERT_FILE", "SSL_CERT_DIR",
)


class TurnError(Exception):
    """A message suitable for the user's local studio."""


def valid_id(value):
    return isinstance(value, str) and UUID.fullmatch(value) is not None


def read_request(raw):
    if len(raw) > MAX_REQUEST:
        raise TurnError("The paired coding request is too long.")
    try:
        request = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise TurnError("Send one UTF-8 JSON coding request.") from None
    if not isinstance(request, dict) or set(request) - {"provider", "prompt", "session_id"}:
        raise TurnError("The paired coding request has unsupported fields.")
    provider, prompt, session = (request.get(k) for k in ("provider", "prompt", "session_id"))
    if not isinstance(provider, str) or provider not in CLIENTS:
        raise TurnError("Choose Antigravity or Codex for paired coding.")
    if not isinstance(prompt, str) or not prompt.strip() or "\0" in prompt:
        raise TurnError("Enter a coding message first.")
    if len(prompt.encode("utf-8")) > MAX_PROMPT:
        raise TurnError("Keep the coding message within 24,000 UTF-8 bytes.")
    # The native caller alone retains IDs and binds them to this project and provider.
    if session is not None and not valid_id(session):
        raise TurnError("This conversation reference is invalid. Start a new coding chat.")
    return provider, prompt, session


def binary_for(provider):
    command, label = CLIENTS[provider]
    for directory in (Path.home() / ".local/bin", Path("/usr/local/bin"), Path("/usr/bin")):
        binary = directory / command
        if binary.is_file() and os.access(binary, os.X_OK):
            return str(binary)
    raise TurnError(f"Install {label} and sign in through its official client first.")


def provider_error(label, diagnostics):
    # Client diagnostics may echo machine paths, tool output, or sign-in URLs.
    text = diagnostics.lower()
    if any(word in text for word in (b"authentication", b"unauthorized", b"not logged", b"sign in", b"login", b"401")):
        return TurnError(f"Open {label}, sign in to your account, then send again.")
    if any(word in text for word in (b"quota", b"rate limit", b"429")):
        return TurnError(f"{label} reported a usage limit. Check your account allowance and try again later.")
    if any(word in text for word in (b"unknown flag", b"unknown option", b"unexpected argument")):
        return TurnError(f"Update the official {label} client to a version that supports paired coding.")
    if b"permission" in text or b"sandbox" in text:
        return TurnError(f"{label} could not finish with its active permissions. Open the official client for details.")
    return TurnError(f"{label} did not complete this turn. Open the official client to check its status.")


def run_client(argv, payload, workspace):
    env = {name: os.environ[name] for name in LOGIN_ENV if name in os.environ}
    env.update(PATH=f"{Path.home()}/.local/bin:/usr/local/bin:/usr/bin:/bin", TERM="dumb", NO_COLOR="1", DEVMAN_PAIRED_RESPONSE_CAPTURE="1")
    deadline = time.monotonic() + TIMEOUT
    # Pipe reads and writes must progress together; either client can emit before reading stdin.
    with subprocess.Popen(argv, cwd=workspace, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, start_new_session=True, bufsize=0) as child:
        output, diagnostics = bytearray(), bytearray()
        try:
            with selectors.DefaultSelector() as streams:
                streams.register(child.stdout, selectors.EVENT_READ, output)
                streams.register(child.stderr, selectors.EVENT_READ, diagnostics)
                streams.register(child.stdin, selectors.EVENT_WRITE)
                os.set_blocking(child.stdin.fileno(), False)
                pending = memoryview(payload)
                total = 0
                while streams.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(argv, TIMEOUT)
                    for key, _ in streams.select(remaining):
                        if key.fileobj is child.stdin:
                            try:
                                pending = pending[os.write(child.stdin.fileno(), pending[:4096]):]
                            except BrokenPipeError:
                                pending = pending[:0]
                            if not pending:
                                streams.unregister(child.stdin)
                                child.stdin.close()
                            continue
                        chunk = os.read(key.fd, 65536)
                        if not chunk:
                            streams.unregister(key.fileobj)
                            continue
                        total += len(chunk)
                        if total > MAX_STREAM:
                            raise TurnError("The coding client exceeded the output limit. Check the project before retrying.")
                        key.data.extend(chunk)
                code = child.wait(timeout=max(0, deadline - time.monotonic()))
            return code, bytes(output), bytes(diagnostics)
        except BaseException:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise


def parse_events(output):
    try:
        for line in output.split(b"\n"):
            if line.strip():
                event = json.loads(line.decode("utf-8"))
                if not isinstance(event, dict):
                    raise ValueError
                yield event
    except (ValueError, RecursionError):
        raise TurnError("The coding client returned an unreadable event stream. Check the project before retrying.") from None


def paired_turn(workspace, provider, prompt, previous):
    binary = binary_for(provider)
    label = CLIENTS[provider][1]
    with tempfile.TemporaryDirectory(prefix="devman-turn-") as private:
        final = Path(private) / "final.txt"
        if provider == "codex":
            args = [binary, "-a", "never", "exec", "--sandbox", "workspace-write", "-C", str(workspace)]
            if previous:
                args.extend(["resume", "--json", "--skip-git-repo-check", "-o", str(final), previous, "-"])
            else:
                args.extend(["--json", "--skip-git-repo-check", "-o", str(final), "-"])
            payload = prompt.encode("utf-8")
        else:
            args = [binary, "--input-format", "stream-json", "--output-format", "stream-json",
                    "--disable-slash-commands", "--sandbox", "--mode", "accept-edits", "--print-timeout", "175s"]
            if previous:
                args.extend(["--conversation", previous])
            payload = (json.dumps({"event": "user", "message": {"content": prompt}}) + "\n").encode()
        code, output, diagnostics = run_client(args, payload, workspace)
        if code:
            raise provider_error(label, diagnostics + output)
        session = reply = None
        complete = False
        for event in parse_events(output):
            if provider == "gemini" and event.get("event") == "result":
                result = event.get("result")
                if complete or not isinstance(result, dict) or result.get("status") != "SUCCESS":
                    raise provider_error(label, diagnostics + output)
                session, reply = result.get("conversation_id"), result.get("response")
                complete = True
            if provider == "codex":
                kind = event.get("type")
                if kind == "thread.started":
                    session = event.get("thread_id")
                elif kind == "turn.failed":
                    raise provider_error(label, diagnostics + output)
                elif kind == "turn.completed":
                    complete = True
        if not complete or not valid_id(session) or (previous and session != previous):
            raise TurnError(f"{label} did not confirm the completed conversation. Check the project before retrying.")
        if provider == "codex":
            # Only the provider-designated last message can enter the chat, even when
            # JSONL contains intermediate agent messages, shell output, or a tool trace.
            try:
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                with os.fdopen(os.open(final, flags), "rb") as message:
                    info = os.fstat(message.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
                        raise TurnError("Codex did not return a regular final message.")
                    data = message.read(MAX_REPLY + 1)
                if len(data) > MAX_REPLY:
                    raise TurnError("The completed reply exceeds the display limit. Open the official client to read it.")
                reply = data.decode("utf-8")
            except (OSError, UnicodeError):
                raise TurnError("Codex completed without a readable final message.") from None
        if not isinstance(reply, str) or len(reply.encode("utf-8")) > MAX_REPLY:
            raise TurnError(f"Open {label} to read the completed reply. It exceeds the paired chat display limits.")
        reply = TERMINAL.sub("", reply.replace("\r\n", "\n"))
        if not reply.strip():
            raise TurnError(f"{label} completed without a final text reply.")
        return {"reply": reply, "session_id": session}


def main(argv):
    try:
        if len(argv) != 2 or argv[0] != "--workspace" or not Path(argv[1]).is_absolute():
            raise TurnError("Choose the local project folder first.")
        workspace = Path(argv[1]).resolve(strict=True)
        if not workspace.is_dir():
            raise TurnError("Choose an existing project folder.")
        request = read_request(sys.stdin.buffer.read(MAX_REQUEST + 1))
        result = paired_turn(workspace, *request)
        # Only the completed, validated final message reaches the optional local publisher.
        try:
            bridge = runpy.run_path(str(Path(__file__).with_name("share_bridge.py")))
            if bridge["publisher"]():
                receipt = bridge["publish"](workspace, CLIENTS[request[0]][1], uuid.uuid4().hex, result["reply"])
                if receipt["sharing"]:
                    result["message"] = receipt["message"]
        except (ValueError, OSError, RuntimeError):
            result["message"] = "Coding reply ready. Its collaboration copy could not be queued."
    except TurnError as exc:
        result = {"error": str(exc)}
    except subprocess.TimeoutExpired:
        result = {"error": "The coding turn timed out. Check the project for changes before retrying."}
    except (OSError, UnicodeError, RuntimeError, ValueError):
        result = {"error": "Could not complete the local coding request. Check the chosen folder and official client."}
    print(json.dumps(result))


if __name__ == "__main__":
    main(sys.argv[1:])
