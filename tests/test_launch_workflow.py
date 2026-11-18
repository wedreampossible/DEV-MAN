import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest


REPO = Path(__file__).resolve().parents[1]


class LaunchWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="devman-launch-test-", dir=REPO / "target")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.repo = self.base / 'checkout with spaces % $ "'
        (self.repo / "scripts").mkdir(parents=True)
        icon_dir = self.repo / "apps" / "desktop" / "src-tauri" / "icons"
        icon_dir.mkdir(parents=True)
        for name in ("devman.sh", "setup-desktop-launcher.py"):
            shutil.copyfile(REPO / "scripts" / name, self.repo / "scripts" / name)
        shutil.copyfile(REPO / "apps" / "desktop" / "src-tauri" / "icons" / "icon.png", icon_dir / "icon.png")
        self.env = os.environ.copy()
        self.env["XDG_DATA_HOME"] = str(self.base / "data")
        self.entry = self.base / "data" / "applications" / "com.wilko.devman.desktop"

    def setup_launcher(self, *args):
        return subprocess.run(
            ["python3", str(self.repo / "scripts" / "setup-desktop-launcher.py"), *args],
            cwd="/", env=self.env, text=True, capture_output=True, check=False,
        )

    def test_launcher_is_valid_and_does_not_replace_an_existing_entry(self):
        result = self.setup_launcher()
        self.assertEqual(result.returncode, 0, result.stderr)
        before = self.entry.read_bytes()
        self.assertEqual(self.entry.stat().st_mode & 0o022, 0)
        self.assertIn(b"Name=DEV-MAN\n", before)
        self.assertIn(b"run --desktop", before)
        validator = shutil.which("desktop-file-validate")
        if validator:
            result = subprocess.run([validator, str(self.entry)], text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
        result = self.setup_launcher()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("already exists", result.stderr)
        self.assertEqual(self.entry.read_bytes(), before)

    def test_relative_data_home_is_rejected(self):
        self.env["XDG_DATA_HOME"] = "relative"
        result = self.setup_launcher()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("absolute", result.stderr)
        self.assertFalse(self.entry.exists())

    def test_desktop_entry_runs_the_checkout_entry_point(self):
        gio = shutil.which("gio")
        if not gio:
            self.skipTest("gio is not installed")
        runtime_data = self.base / "separate runtime % $ data"
        result = self.setup_launcher("--data-home", str(runtime_data))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(runtime_data.exists(), "Setup should not create runtime data")
        binary = self.repo / "target" / "debug" / "devman-desktop"
        binary.parent.mkdir(parents=True)
        fd = os.open(binary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write('#!/bin/sh\nprintf "%s" "$XDG_DATA_HOME" > "$DEVMAN_LAUNCH_TEST_MARKER"\n')
        marker = self.base / "launched"
        self.env["DEVMAN_LAUNCH_TEST_MARKER"] = str(marker)
        self.env["DISPLAY"] = self.env.get("DISPLAY") or ":0"
        result = subprocess.run(
            [gio, "launch", str(self.entry)], cwd="/", env=self.env,
            text=True, capture_output=True, check=False, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for _ in range(50):
            if marker.exists():
                break
            time.sleep(0.1)
        self.assertTrue(marker.exists(), "Desktop entry did not run its checkout's binary")
        self.assertEqual(marker.read_text(), str(runtime_data))

    def test_relative_launcher_data_home_is_rejected(self):
        for value in ("relative", "", "/tmp/../unsafe"):
            result = self.setup_launcher("--data-home", value)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("--data-home must be an absolute path", result.stderr)
            self.assertFalse(self.entry.exists())

    def test_fast_relaunch_reports_a_missing_build_from_any_directory(self):
        self.env["DISPLAY"] = ":0"
        self.env.pop("WAYLAND_DISPLAY", None)
        result = subprocess.run(
            ["bash", str(self.repo / "scripts" / "devman.sh"), "run"],
            cwd="/", env=self.env, text=True, capture_output=True, check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("desktop executable is missing", result.stderr)

    def test_desktop_launcher_shows_a_missing_build_error(self):
        helpers = self.base / "helpers"
        helpers.mkdir()
        dialog = helpers / "kdialog"
        fd = os.open(dialog, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write('#!/bin/sh\nprintf "%s" "$*" > "$DEVMAN_LAUNCH_TEST_DIALOG"\n')
        marker = self.base / "dialog"
        self.env["DEVMAN_LAUNCH_TEST_DIALOG"] = str(marker)
        self.env["PATH"] = str(helpers) + os.pathsep + self.env["PATH"]
        self.env["DISPLAY"] = ":0"
        result = subprocess.run(
            ["bash", str(self.repo / "scripts" / "devman.sh"), "run", "--desktop"],
            cwd="/", env=self.env, text=True, capture_output=True, check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("desktop executable is missing", marker.read_text())

    def test_fast_relaunch_reports_a_missing_display(self):
        self.env.pop("DISPLAY", None)
        self.env.pop("WAYLAND_DISPLAY", None)
        result = subprocess.run(
            ["bash", str(self.repo / "scripts" / "devman.sh"), "run"],
            cwd="/", env=self.env, text=True, capture_output=True, check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("No graphical display", result.stderr)


if __name__ == "__main__":
    unittest.main()
