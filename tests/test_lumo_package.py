"""Exercise the package checks offline without launching a package manager."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/ai-workspace"))
import lumo_package as lumo


class PackageTests(unittest.TestCase):
    def test_stale_user_entry_cannot_hide_system_install(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            system_exe = base / "lumo-desktop"
            system_exe.touch(mode=0o755)
            system_entry = base / "system.desktop"
            system_entry.write_text("[Desktop Entry]\nExec=lumo-desktop %u\n")
            local = base / ".local/share/applications/lumo.desktop"
            local.parent.mkdir(parents=True)
            local.write_text("[Desktop Entry]\nExec=/missing/lumo-desktop %u\n")
            with patch.object(lumo, "SYSTEM_EXECUTABLE", system_exe), patch.object(lumo, "SYSTEM_DESKTOP", system_entry), patch.object(Path, "home", return_value=base):
                self.assertTrue(lumo.installed())
                system_exe.unlink()
                self.assertFalse(lumo.installed())

    def test_checksum_mismatch_never_reaches_elevation(self):
        url = "https://lumo.protondownload.com/linux/0.5.11/Lumo_0.5.11_amd64.deb"
        digest = hashlib.sha512(b"expected").hexdigest()
        manifest = {"Releases": [{"CategoryName": "Stable", "Version": "0.5.11", "File": [
            {"Url": url, "Sha512CheckSum": digest}]}]}
        with patch.object(lumo, "inspect", return_value=lumo.Report(False, True, "Available")), \
             patch.object(lumo, "installation_lock", contextlib.nullcontext), \
             patch.object(lumo, "installed", return_value=False), \
             patch.object(lumo, "fetch", side_effect=[io.BytesIO(json.dumps(manifest).encode()), io.BytesIO(b"changed")]), \
             patch.object(lumo.subprocess, "run") as system:
            with self.assertRaisesRegex(lumo.SetupError, "SHA-512"):
                lumo.install()
            system.assert_not_called()

    def test_verified_download_invokes_only_the_fixed_installer(self):
        data = b"example package payload"
        digest = hashlib.sha512(data).hexdigest()
        releases = {"Releases": [{"CategoryName": "Stable", "Version": "1.0", "File": [
            {"Url": "https://proton.me/test_amd64.deb", "Sha512CheckSum": digest}]}]}
        metadata = lumo.subprocess.CompletedProcess([], 0, b"Package: lumo\nVersion: 1.0\nArchitecture: amd64\n")
        result = lumo.subprocess.CompletedProcess([], 0)
        with patch.object(lumo, "inspect", side_effect=[lumo.Report(False, True, "Available"), lumo.Report(True, True, "Installed")]), \
             patch.object(lumo, "installation_lock", contextlib.nullcontext), \
             patch.object(lumo, "installed", return_value=False), \
             patch.object(lumo, "fetch", side_effect=[io.BytesIO(json.dumps(releases).encode()), io.BytesIO(data)]), \
             patch.object(lumo.subprocess, "run", side_effect=[metadata, result]) as system:
            self.assertTrue(lumo.install().installed)
        verification, install = [call.args[0] for call in system.call_args_list]
        self.assertEqual(verification[:2], ["/usr/bin/dpkg-deb", "--field"])
        self.assertEqual(install, ["/usr/bin/pkexec", "--disable-internal-agent", "/usr/bin/apt-get",
                         "--no-install-recommends", "--no-remove", "--yes", "install", verification[2]])
        self.assertFalse(Path(verification[2]).exists())

    def test_unexpected_redirects_rejected(self):
        for value in ["http://proton.me/file", "https://proton.me.example/file", "https://proton.me@elsewhere.test/file", "file:///tmp/archive.deb"]:
            with self.subTest(value=value), self.assertRaises(lumo.SetupError):
                lumo.trusted_url(value)

    def test_wrong_package_identity_rejected(self):
        bad = lumo.subprocess.CompletedProcess([], 0, b"Package: other\nVersion: 0.5.11\nArchitecture: amd64\n")
        with patch.object(lumo.subprocess, "run", return_value=bad), self.assertRaisesRegex(lumo.SetupError, "identity"):
            lumo.verify_deb(Path("/tmp/test.deb"), "0.5.11")

    def test_lumo_code_cli_detected_alongside_desktop(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            cli = base / ".local/bin/lumo"
            cli.parent.mkdir(parents=True)
            cli.touch(mode=0o755)
            with patch.object(Path, "home", return_value=base), \
                 patch.object(lumo, "installed", return_value=True), \
                 patch.object(lumo, "supported", return_value=True):
                report = lumo.inspect()
                self.assertTrue(report.installed)
                self.assertTrue(report.cli_installed)
                self.assertEqual(report.cli_path, str(cli))
                self.assertIn("Lumo Code CLI", report.message)


if __name__ == "__main__":
    unittest.main()
