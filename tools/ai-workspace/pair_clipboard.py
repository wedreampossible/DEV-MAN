"""Use the KDE clipboard for an explicit DEV-MAN copy or paste."""
import json
import sys


def main():
    from gi.repository import Gio, GLib

    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    endpoint = ("org.kde.klipper", "/klipper", "org.kde.klipper.klipper")
    if sys.argv[1:] == ["read"]:
        response = bus.call_sync(*endpoint, "getClipboardContents", None, None,
                                 Gio.DBusCallFlags.NONE, 2500, None)
        text = response.unpack()[0]
        if len(text.encode()) > 65536:
            return {"error": "The clipboard text exceeds 64 KiB. Paste a shorter excerpt."}
        return {"reply": text}
    if sys.argv[1:] == ["write"]:
        data = sys.stdin.buffer.read(65537)
        if len(data) > 65536:
            return {"error": "The reply exceeds the clipboard limit."}
        text = data.decode("utf-8")
        bus.call_sync(*endpoint, "setClipboardContents", GLib.Variant("(s)", (text,)), None,
                      Gio.DBusCallFlags.NONE, 2500, None)
        return {}
    return {"error": "Choose a clipboard operation."}


if __name__ == "__main__":
    try:
        report = main()
    except Exception:
        report = {"error": "Use the system copy or paste shortcut in the text box."}
    print(json.dumps(report))
