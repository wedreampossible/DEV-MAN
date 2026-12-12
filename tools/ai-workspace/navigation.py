"""Read or select a workspace in the running DEV-MAN window on this Linux desktop."""
import json
import os
import socket
import sys
import time
from pathlib import Path

# Stdio MCP hosts often pass a minimal environment to child processes.
runtime = Path("/run/user") / str(os.getuid())
if runtime.is_dir() and runtime.stat().st_uid == os.getuid() and (runtime.stat().st_mode & 0o077) == 0:
    bus = runtime / "bus"
    if bus.is_socket() and bus.stat().st_uid == os.getuid():
        os.environ.setdefault("XDG_RUNTIME_DIR", str(runtime))
        os.environ.setdefault("DBUS_SESSION_BUS_ADDRESS", "unix:path=" + str(bus))

import gi
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi


def children(node):
    return [child for index in range(node.get_child_count())
            if (child := node.get_child_at_index(index)) is not None]


def applications():
    bundle = Path(__file__).resolve().parents[2]
    expected = [bundle / "devman-desktop", bundle / "target/debug/devman-desktop"]
    for app in children(Atspi.get_desktop(0)):
        if app.get_name() != "devman-desktop":
            continue
        executable = Path("/proc") / str(app.get_process_id()) / "exe"
        if not executable.exists() or not any(candidate.is_file() and executable.samefile(candidate) for candidate in expected):
            continue
        yield app


def application_nodes():
    for app in applications():
        queue = [app]
        for node in queue:
            yield node
            queue.extend(children(node))


ALIASES = {"Overview": "Home", "Project Command Center": "Project checkup", "System Intelligence": "This computer"}
PREVIEWS = {"Firmware & Source", "Jobs & Approvals", "Evidence & Backups"}
WORKSPACES = ["Overview", "Projects", "Project Builder", "AI Collaboration", "Device Inventory",
              "Project Command Center", "System Intelligence", "Development Tools", "DEV-OPS", "DEV-NAS", "Fleet & Tools",
              "Workspace guide", "Firmware & Source", "Jobs & Approvals", "Evidence & Backups"]


def nav_node():
    return next((n for n in application_nodes() if n.get_name() == "Workspace navigation"), None)


def controls(parent):
    queue = children(parent)
    for n in queue:
        yield n
        queue.extend(children(n))


def state():
    active = next((n.get_name().removeprefix("Active workspace: ") for n in application_nodes()
                   if n.get_name().startswith("Active workspace: ")), None)
    if active is None:
        raise RuntimeError("Open the current DEV-MAN window on this desktop first.")
    return {"workspaces": WORKSPACES, "active": active}


def navigate(name):
    canonical = next((old for old, label in ALIASES.items() if label == name), name)
    if canonical not in WORKSPACES:
        raise ValueError("Choose a name returned by list_workspaces.")
    if state()["active"] == canonical:
        return
    nav = nav_node()
    if nav is None:
        menu = next((n for n in application_nodes() if n.get_name() == "Workspace menu"), None)
        if menu and menu.do_action(0):
            time.sleep(.15)
            nav = nav_node()
    if nav is None:
        raise RuntimeError("Workspace menu unavailable.")
    label = ALIASES.get(canonical, canonical)
    def button():
        return next((n for n in controls(nav) if n.get_role_name() == "button" and n.get_name() == label), None)
    target = button()
    if not target and canonical in PREVIEWS:
        toggle = next((n for n in controls(nav) if n.get_name() == "Upcoming tools"), None)
        if toggle and toggle.do_action(0):
            time.sleep(.15)
            target = button()
    if not target or not target.do_action(0):
        raise RuntimeError("The workspace could not be opened.")
    for _ in range(20):
        if state()["active"] == canonical:
            return
        time.sleep(.05)
    raise RuntimeError("DEV-MAN did not confirm navigation.")


try:
    if sys.argv[1:] == ["--propose-brief"]:
        brief = sys.stdin.read(8001).strip()
        if not brief or len(brief) > 8000 or any(ord(c) < 32 and c not in "\n\t\r" for c in brief):
            raise ValueError("Supply a plain-text brief of 1 to 8000 characters.")
        for app in applications():
            path = runtime / f"devman-draft-{app.get_process_id()}.sock"
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
                peer.settimeout(4)
                try:
                    peer.connect(str(path))
                except (FileNotFoundError, ConnectionRefusedError):
                    continue
                peer.sendall(brief.encode("utf-8"))
                peer.shutdown(socket.SHUT_WR)
                if peer.makefile("rb").readline(16) != b"OK\n":
                    raise ValueError("DEV-MAN declined the draft.")
                break
        else:
            raise ValueError("Open an empty draft inbox in AI Collaboration first.")
        print("Draft offered for review in DEV-MAN.")
        sys.exit(0)
    if len(sys.argv) == 2:
        navigate(sys.argv[1])
    elif len(sys.argv) != 1:
        raise ValueError("Expected zero or one workspace name.")
    print(json.dumps(state()))
except (OSError, RuntimeError, ValueError) as error:
    sys.exit(str(error))
