"""Create a per-user DEV-MAN desktop entry without replacing an existing entry."""
import argparse
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parent.parent


def desktop_string(value: str) -> str:
    if "\n" in value or "\r" in value:
        raise ValueError("Launcher paths cannot contain newlines")
    return value.replace("\\", "\\\\")


def exec_argument(value: str) -> str:
    if "\n" in value or "\r" in value:
        raise ValueError("Launcher paths cannot contain newlines")
    for character in ("\\", '"', "`", "$"):
        value = value.replace(character, "\\" + character)
    return desktop_string('"' + value.replace("%", "%%") + '"')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-home", metavar="PATH", help="use a separate XDG_DATA_HOME when launching DEV-MAN")
    args = parser.parse_args()
    data_home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    data_home = Path(data_home)
    if not data_home.is_absolute():
        print("XDG_DATA_HOME must be an absolute path.", file=sys.stderr)
        return 1
    if args.data_home is not None:
        runtime_path = Path(args.data_home)
        if not args.data_home or not runtime_path.is_absolute() or ".." in runtime_path.parts:
            print("--data-home must be an absolute path without '..'.", file=sys.stderr)
            return 1
    applications = data_home / "applications"
    entry = applications / "com.wilko.devman.desktop"
    script = ROOT / "scripts" / "devman.sh"
    icon = ROOT / "apps" / "desktop" / "src-tauri" / "icons" / "icon.png"
    if not script.is_file() or not icon.is_file():
        print("DEV-MAN launcher script or icon is missing from this checkout.", file=sys.stderr)
        return 1
    try:
        runtime_data_home = f" {exec_argument('XDG_DATA_HOME=' + args.data_home)}" if args.data_home is not None else ""
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=DEV-MAN\n"
            "Comment=Local engineering workspace\n"
            f"Exec=/usr/bin/env{runtime_data_home} bash {exec_argument(str(script))} run --desktop\n"
            f"Icon={desktop_string(str(icon))}\n"
            "Terminal=false\n"
            "Categories=Development;\n"
            "StartupNotify=true\n"
        )
        applications.mkdir(parents=True, exist_ok=True)
        fd = os.open(entry, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(content)
    except FileExistsError:
        print(f"Launcher already exists; it was not changed: {entry}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f"Could not create DEV-MAN launcher: {error}", file=sys.stderr)
        return 1
    print(f"Created {entry}. Run 'bash {script}' once to build DEV-MAN.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
