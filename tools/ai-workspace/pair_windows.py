#!/usr/bin/python3
"""Pair one new provider window with its requesting DEV-MAN desktop on KDE."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import select
import stat
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit

URLS = {"gemini": "https://gemini.google.com/app", "codex": "https://chatgpt.com/"}
BROWSERS = {
    "vivaldi-stable.desktop": ("vivaldi-stable", "--new-window", ["vivaldi", "vivaldi-stable"]),
    "google-chrome.desktop": ("google-chrome-stable", "--new-window", ["google-chrome", "google-chrome-stable"]),
    "chromium.desktop": ("chromium", "--new-window", ["chromium", "chromium-browser"]),
    "brave-browser.desktop": ("brave-browser", "--new-window", ["brave-browser"]),
    "firefox.desktop": ("firefox", "--new-window", ["firefox", "firefox-esr"]),
}
MANUAL = "Press Ctrl+V in the browser message box."
LIMIT = 128 * 1024


def result(state, message, paired=False, pasted=False):
    return dict(state=state, message=message, paired=paired, pasted=pasted)


def identity(pid, desktop=False):
    if not isinstance(pid, int) or isinstance(pid, bool) or pid < 1:
        raise ValueError("Invalid process.")
    proc = Path("/proc") / str(pid)
    if proc.stat().st_uid != os.getuid():
        raise ValueError("The process belongs to another account.")
    if desktop and os.readlink(proc / "exe").removesuffix(" (deleted)").split("/")[-1] != "devman-desktop":
        raise ValueError("The originating process is not DEV-MAN.")
    return (proc / "stat").read_text().rsplit(")", 1)[1].split()[19]


def private_directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or path.resolve() != path:
        raise ValueError("A private desktop runtime directory is required.")


def runtime():
    directory = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
    if not directory.is_absolute():
        raise ValueError("A private desktop runtime directory is required.")
    private_directory(directory)
    directory = directory / "devman-window-pairs"
    directory.mkdir(mode=0o700, exist_ok=True)
    private_directory(directory)
    return directory


def private_open(path, flags):
    descriptor = os.open(path, flags | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    info = os.fstat(descriptor)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or info.st_mode & 0o077:
        os.close(descriptor)
        raise ValueError("Window session file permissions are invalid.")
    return descriptor


@contextmanager
def locked(path):
    with os.fdopen(private_open(path, os.O_WRONLY | os.O_CREAT), "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def read_state(path):
    try:
        with os.fdopen(private_open(path, os.O_RDONLY)) as handle:
            state = json.loads(handle.read(2048))
        if (isinstance(state, dict) and isinstance(state.get("id"), str)
                and 10 < len(state["id"]) < 64 and isinstance(state.get("class"), str)
                and state.get("start") == identity(state.get("pid"))):
            return state
    except (OSError, ValueError):
        pass
    return None


def save_state(path, state):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as handle:
        json.dump(state, handle)
    os.replace(handle.name, path)


def browser():
    try:
        name = subprocess.check_output(["xdg-settings", "get", "default-web-browser"], timeout=3, stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if name not in BROWSERS:
        return None
    command, flag, classes = BROWSERS[name]
    executable = shutil.which(command)
    return ([executable, flag], classes) if executable else None


def launch(command, url):
    subprocess.Popen([*command, url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


class Landing:
    """A one-use local window title binds the provider launch before leaving localhost."""
    def __init__(self, url):
        self.marker = "DEV-MAN Pair " + secrets.token_hex(16)
        route = "/" + secrets.token_urlsafe(24)
        self.release = threading.Event()
        self.redirected = threading.Event()
        landing = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.headers.get("Host") != self.server.authority or self.path not in (route, route + "/go"):
                    self.send_error(404)
                    return
                if self.path.endswith("/go"):
                    landing.release.wait(12)
                    self.send_response(303)
                    self.send_header("Location", url)
                    payload = b""
                else:
                    self.send_response(200)
                    payload = ('<!doctype html><meta charset=utf-8><title>' + landing.marker
                               + '</title><meta http-equiv=refresh content="1;url=' + route
                               + '/go"><p>Opening your provider chat in this window.</p>').encode()
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Security-Policy", "default-src 'none'; base-uri 'none'")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                if self.path.endswith("/go"):
                    landing.redirected.set()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.authority = f"127.0.0.1:{self.server.server_port}"
        self.url = "http://" + self.server.authority + route
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.release.set()
        self.redirected.wait(3)
        self.server.shutdown()
        self.server.server_close()


# KWin 6 scripting operates on compositor window IDs even for native Wayland windows.
KWINSCRIPT = """
function action(p) {
    const windows = workspace.windowList().filter(w => w.normalWindow);
    const uid = w => String(w.internalId);
    const cls = w => String(w.resourceClass).toLowerCase();
    const origins = windows.filter(w => Number(w.pid) === p.origin);
    if (origins.length !== 1) return {};
    const origin = origins[0];
    if (p.op === "snapshot") return {ids: windows.map(uid)};
    let targets;
    if (p.op === "locate") {
        targets = windows.filter(w => !p.before.includes(uid(w)) && p.classes.includes(cls(w))
            && (w.caption === p.marker || w.caption.startsWith(p.marker + " - ") || w.caption.startsWith(p.marker + " — ")));
    } else {
        targets = windows.filter(w => uid(w) === p.bound.id && Number(w.pid) === p.bound.pid && cls(w) === p.bound.class);
    }
    if (targets.length !== 1) return {};
    const target = targets[0];
    if (target === origin) return {};
    const info = {id: uid(target), pid: Number(target.pid), class: cls(target)};
    if (p.op === "locate") return info;
    if (p.op === "active") {
        info.active = workspace.activeWindow === target;
        if (info.active) info.caption = String(target.caption);
        return info;
    }
    if (p.op === "focus") {
        target.minimized = false;
        workspace.activeWindow = target;
        return info;
    }
    if (p.op === "tile") {
        const area = workspace.clientArea(KWin.MaximizeArea, origin);
        if (!(area.width > 100 && area.height > 100)) return info;
        const left = Math.floor(area.width / 2);
        for (const w of [origin, target]) {
            w.minimized = false;
            w.fullScreen = false;
            w.setMaximize(false, false);
        }
        target.frameGeometry = {x: area.x, y: area.y, width: left, height: area.height};
        origin.frameGeometry = {x: area.x + left, y: area.y, width: area.width - left, height: area.height};
        workspace.activeWindow = origin;
        return info;
    }
    if (p.op === "geometry") {
        const a = target.frameGeometry, b = origin.frameGeometry;
        const area = workspace.clientArea(KWin.MaximizeArea, origin);
        const near = (x,y) => Math.abs(x-y) < 18;
        info.tiled = near(a.x,area.x) && near(a.y,area.y) && near(a.x+a.width,b.x)
            && near(b.y,area.y) && near(b.x+b.width,area.x+area.width)
            && near(a.height,area.height) && near(b.height,area.height);
        return info;
    }
    return {};
}
"""


class KWin:
    def __init__(self, directory, pid):
        from gi.repository import Gio, GLib
        self.Gio, self.GLib, self.pid = Gio, GLib, pid
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.owner = self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                        "GetNameOwner", GLib.Variant("(s)", ("org.kde.KWin",)), None, 0, 1600, None).unpack()[0]
        self.directory = directory

    def run(self, op, **kwargs):
        Gio, GLib = self.Gio, self.GLib
        interface = Gio.DBusNodeInfo.new_for_xml('<node><interface name="app.devman.Window"><method name="Result"><arg type="s" direction="in"/></method></interface></node>')
        plugin = "devmanpair" + secrets.token_hex(10)
        route = "/app/devman/" + plugin
        context = GLib.MainContext.default()
        response = []

        def got_result(_conn, sender, _path, _iface, _method, params, invocation):
            invocation.return_value(None)
            if sender == self.owner and not response:
                response.append(json.loads(params.unpack()[0]))

        registration = self.bus.register_object(route, interface.interfaces[0], got_result, None, None)
        payload = dict(op=op, origin=self.pid, **kwargs)
        js = KWINSCRIPT + "\nlet answer; try {answer=action(" + json.dumps(payload) + ")} catch(e) {answer={}}\n"
        js += 'callDBus(' + ','.join(map(json.dumps, [self.bus.get_unique_name(), route, "app.devman.Window", "Result"])) + ',JSON.stringify(answer));\n'
        def invoke(path, iface, method, args=None):
            return self.bus.call_sync(self.owner, path, "org.kde.kwin." + iface, method, args, None, 0, 2000, None).unpack()
        try:
            with tempfile.NamedTemporaryFile(dir=self.directory, suffix=".js", mode="w") as script:
                script.write(js)
                script.flush()
                number, = invoke("/Scripting", "Scripting", "loadScript", GLib.Variant("(ss)", (script.name, plugin)))
                try:
                    invoke("/Scripting/Script" + str(number), "Script", "run")
                    stop = time.monotonic() + 1.5
                    while time.monotonic() < stop and not response:
                        context.iteration(False)
                        time.sleep(0.005)
                finally:
                    invoke("/Scripting", "Scripting", "unloadScript", GLib.Variant("(s)", (plugin,)))
        finally:
            self.bus.unregister_object(registration)
        return response[0] if response else {}


def allowed_url(provider, value):
    try:
        url = urlsplit(value or "")
        if url.scheme != "https" or url.username or url.password or url.port not in (None, 443):
            return False
        if provider == "gemini":
            return url.hostname == "gemini.google.com" and re.fullmatch(
                r"/(?:u/[0-9]+/)?(?:app(?:/[A-Za-z0-9_-]+)?|notebook/[A-Za-z0-9_-]+)/?", url.path) is not None
        return url.hostname == "chatgpt.com" and (url.path in ("", "/") or re.fullmatch(
            r"/(?:(?:g/g-[A-Za-z0-9_-]+/)?c/[A-Za-z0-9_-]+|g/g-p-[A-Za-z0-9_-]+/project)/?", url.path) is not None)
    except ValueError:
        return False


def descendants(root, budget, skip_documents=False):
    queue = [root]
    while queue and budget > 0:
        node = queue.pop()
        budget -= 1
        yield node
        if skip_documents and node is not root and node.is_document():
            continue
        count = min(node.get_child_count(), budget - len(queue))
        for i in range(count - 1, -1, -1):
            child = node.get_child_at_index(i)
            if child:
                queue.append(child)


def document_url(document):
    attributes = document.get_document_attributes() or {}
    return attributes.get("URI") or attributes.get("DocURL")


def provider_composer(frame, provider, Atspi):
    # Accept visible web documents only; browser chrome and child frames are out of scope.
    documents = []
    for node in descendants(frame, 500, skip_documents=True):
        if node.is_document() and node.get_state_set().contains(Atspi.StateType.SHOWING):
            uri = document_url(node)
            if allowed_url(provider, uri):
                documents.append(node)
    if len(documents) != 1:
        return None
    document = documents[0]
    labels = {"gemini": {"ask gemini", "enter a prompt here", "message gemini", "enter a prompt for gemini"},
              "codex": {"ask anything", "message chatgpt", "send a message to chatgpt"}}
    matches = []
    for node in descendants(document, 600, skip_documents=True):
        if not node.is_editable_text() or not node.is_text():
            continue
        states = node.get_state_set()
        if not all(states.contains(s) for s in (Atspi.StateType.EDITABLE, Atspi.StateType.SHOWING, Atspi.StateType.MULTI_LINE)):
            continue
        attrs = node.get_attributes() or {}
        names = (node.get_name(), attrs.get("placeholder-text"), attrs.get("placeholder"))
        if any((name or "").strip().casefold() in labels[provider] for name in names):
            matches.append(node)
    return (document, matches[0]) if len(matches) == 1 else None


def insert_if_empty(document, node, provider, reviewed):
    if not reviewed or not allowed_url(provider, document_url(document)) or node.get_character_count() != 0:
        return False
    # Insert only, so even a simultaneous edit cannot be overwritten. No submit action.
    return bool(node.insert_text(0, reviewed, len(reviewed.encode("utf-8"))))


def paste_reviewed(kwin, bound, provider, reviewed):
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi
    Atspi.set_timeout(350, 800)
    view = kwin.run("active", bound=bound)
    if not view.get("active"):
        return False
    desktop = Atspi.get_desktop(0)
    for i in range(desktop.get_child_count()):
        app = desktop.get_child_at_index(i)
        if not app or app.get_process_id() != bound["pid"]:
            continue
        frames = [app.get_child_at_index(j) for j in range(app.get_child_count())]
        active = [f for f in frames if f and f.get_state_set().contains(Atspi.StateType.ACTIVE)
                  and f.get_state_set().contains(Atspi.StateType.SHOWING)]
        if len(active) != 1:
            return False
        frame = active[0]
        name = frame.get_name()
        if not name or name != view.get("caption"):
            return False
        match = provider_composer(frame, provider, Atspi)
        if match and kwin.run("active", bound=bound) == view and frame.get_state_set().contains(Atspi.StateType.ACTIVE):
            return insert_if_empty(*match, provider, reviewed)
    return False


def tile(kwin, bound):
    kwin.run("tile", bound=bound)
    for _ in range(4):
        time.sleep(0.12)
        if kwin.run("geometry", bound=bound).get("tiled"):
            return result("paired", "The web chat is on the left and DEV-MAN is on the right.", True)
    return result("paired", "The web chat is linked. Arrange it on the left and DEV-MAN on the right.", True)


def open_untracked(provider, preference):
    command = preference[0] if preference else [shutil.which("xdg-open") or "xdg-open"]
    launch(command, URLS[provider])
    return result("opened", "Opened your browser. Arrange the chat on the left and DEV-MAN on the right.")


def share_project_browser(provider, project, directory, kwin, bound_path):
    label = "Gemini" if provider == "gemini" else "ChatGPT"
    key = hashlib.sha256((str(project) + "\0" + label).encode()).hexdigest()
    status_file = directory / (key + ".capture.json")
    with locked(directory / (key + ".capture.lock")):
        try:
            with os.fdopen(private_open(status_file, os.O_RDONLY)) as f:
                existing = json.loads(f.read(2048))
            if identity(existing["pid"]) == existing["start"]:
                bound = read_state(bound_path)
                if kwin and bound and bound.get("shared") and kwin.run("active", bound=bound).get("id") == bound["id"]:
                    return tile(kwin, bound)
                return result("opened", "The sharing browser is already open for this project. Switch to that window.")
        except (OSError, KeyError, ValueError):
            pass
        choices = [("/usr/bin/google-chrome-stable", ["google-chrome","google-chrome-stable"]),
                   ("/usr/bin/chromium", ["chromium","chromium-browser"]),
                   ("/usr/bin/vivaldi-stable", ["vivaldi","vivaldi-stable"]),
                   ("/usr/bin/brave-browser", ["brave-browser"])]
        choice = next(((p,c) for p,c in choices if os.access(p,os.X_OK)), None)
        if not choice:
            return result("unavailable", "Install Chrome, Chromium, Vivaldi or Brave to open a project sharing browser.")
        before = kwin.run("snapshot") if kwin else {}
        # An older ordinary window must never receive drafts for this new browser.
        bound_path.unlink(missing_ok=True)
        with Landing(URLS[provider]) as landing:
            command, classes = choice
            child = subprocess.Popen(["/usr/bin/node", str(Path(__file__).with_name("shared_browser.mjs")),
                                      label, str(project), landing.url, command, str(status_file)],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     start_new_session=True)
            with child.stdout as out:
                if not select.select([out], [], [], 12)[0] or out.readline(16) != b"ready\n":
                    child.terminate()
                    return result("unavailable", "The project sharing browser could not attach. Close any older project window, check the publisher, and retry.")
            if "ids" in before:
                deadline = time.monotonic() + 4
                while time.monotonic() < deadline:
                    bound = kwin.run("locate", before=before["ids"], classes=classes, marker=landing.marker)
                    if bound:
                        bound.update(start=identity(bound["pid"]), shared=True)
                        save_state(bound_path, bound)
                        landing.release.set()
                        return tile(kwin, bound)
                    time.sleep(0.14)
        return result("opened", "Sharing browser opened. Sign in and use this window for the project.")


def handle(provider, action, pid, reviewed, project=None):
    start = identity(pid, desktop=True)
    try:
        directory = runtime()
        try:
            kwin = KWin(directory, pid)
        except Exception:
            kwin = None
        if project is not None:
            project = Path(project).resolve(strict=True)
        scope = hashlib.sha256(os.fsencode(project or "")).hexdigest()[:24]
        stem = f"{pid}-{start}-{provider}-{scope}"
        if action == "shared" and project:
            return share_project_browser(provider, project, directory, kwin, directory / (stem + ".json"))
        if not kwin:
            raise ValueError("Window manager unavailable.")
    except Exception:
        if action == "open":
            return open_untracked(provider, browser())
        if action == "shared":
            return result("unavailable", "The dedicated project sharing browser could not start.")
        return result("unavailable", "Switch to your browser. " + MANUAL if action == "paste" else "Switch to your browser window.")
    with locked(directory / (stem + ".lock")):
        path = directory / (stem + ".json")
        bound = read_state(path)
        if bound and kwin.run("active", bound=bound).get("id") == bound["id"]:
            if action == "open":
                return tile(kwin, bound)
            if not kwin.run("focus", bound=bound):
                return result("unavailable", "The linked window closed. Reopen the pair.")
            if action == "focus":
                return result("focused", "Switched to the linked browser window.", True)
            try:
                pasted = paste_reviewed(kwin, bound, provider, reviewed)
            except Exception:
                pasted = False
            return result("focused", "Inserted your reply as a browser draft." if pasted else MANUAL, True, pasted)
        if action != "open":
            return result("unavailable", "The linked window is unavailable. " + (MANUAL if action == "paste" else "Reopen the pair."))
        preference = browser()
        before = kwin.run("snapshot")
        if preference is None or "ids" not in before:
            return open_untracked(provider, preference)
        command, classes = preference
        with Landing(URLS[provider]) as landing:
            launch(command, landing.url)
            deadline = time.monotonic() + 6
            bound = {}
            while time.monotonic() < deadline:
                bound = kwin.run("locate", before=before["ids"], classes=classes, marker=landing.marker)
                if bound:
                    break
                time.sleep(0.14)
            landing.release.set()
            if bound:
                bound["start"] = identity(bound["pid"])
                save_state(path, bound)
                return tile(kwin, bound)
        return result("opened", "Opened your browser. Arrange the chat on the left and DEV-MAN on the right.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["open", "shared", "focus", "paste"])
    parser.add_argument("provider", choices=URLS)
    parser.add_argument("--workspace")
    parser.add_argument("--origin-pid", type=int, required=True)
    args = parser.parse_args()
    reviewed = ""
    try:
        if args.action == "paste":
            data = sys.stdin.buffer.read(LIMIT + 1)
            if len(data) <= LIMIT and b"\0" not in data:
                reviewed = data.decode("utf-8")
        outcome = handle(args.provider, args.action, args.origin_pid, reviewed, args.workspace)
    except Exception:
        outcome = result("unavailable", MANUAL if args.action == "paste" else "Window pairing is unavailable in this desktop session.")
    print(json.dumps(outcome))


if __name__ == "__main__":
    main()
