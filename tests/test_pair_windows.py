"""Window-pair routing, explicit transfer and origin checks use disposable fixtures."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, build_opener, urlopen

MODULE = Path(__file__).resolve().parents[1] / "tools/ai-workspace/pair_windows.py"
spec = importlib.util.spec_from_file_location("pair_windows", MODULE)
pair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pair)


class DoNotFollow(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Draft:
    def __init__(self, text=""):
        self.text = text
        self.writes = 0

    def get_character_count(self):
        return len(self.text)

    def insert_text(self, position, text, length):
        assert position == 0 and length == len(text.encode("utf-8"))
        self.text = text + self.text
        self.writes += 1
        return True


class Document:
    def __init__(self, url):
        self.url = url

    def get_document_attributes(self):
        return {"URI": self.url}


class PairTests(unittest.TestCase):
    def test_exact_provider_origins_and_pages(self):
        for uri in ("https://gemini.google.com/app", "https://gemini.google.com/app/a123?hl=en",
                    "https://gemini.google.com/u/0/notebook/abc-123"):
            self.assertTrue(pair.allowed_url("gemini", uri))
        for uri in ("https://chatgpt.com/", "https://chatgpt.com/c/abc-123", "https://chatgpt.com/g/g-p-project/c/abc-123"):
            self.assertTrue(pair.allowed_url("codex", uri))
        for uri in ("https://gemini.google.com/appevil", "https://gemini.google.com.evil.example/app",
                    "https://example.com@gemini.google.com/app", "https://gemini.google.com:444/app",
                    "http://gemini.google.com/app", "https://accounts.google.com/login",
                    "https://chatgpt.com/auth/login", "https://chatgpt.com/settings"):
            for provider in pair.URLS:
                self.assertFalse(pair.allowed_url(provider, uri))

    def test_insert_preserves_existing_draft_and_checks_current_url(self):
        draft = Draft("A thought already in progress")
        doc = Document("https://gemini.google.com/app")
        self.assertFalse(pair.insert_if_empty(doc, draft, "gemini", "reviewed"))
        self.assertEqual(draft.writes, 0)
        empty = Draft()
        self.assertFalse(pair.insert_if_empty(doc, empty, "gemini", ""))
        self.assertFalse(pair.insert_if_empty(doc, empty, "codex", "wrong browser tab"))
        self.assertEqual(empty.writes, 0)
        self.assertTrue(pair.insert_if_empty(doc, empty, "gemini", "Reviewed ✓\n"))
        self.assertEqual(empty.text, "Reviewed ✓\n")
        self.assertEqual(empty.writes, 1)

    def test_session_requires_live_process_and_private_unlinked_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "pair.json"
            pid = os.getpid()
            session = dict(id="one-test-window-uuid", pid=pid, start=pair.identity(pid), **{"class": "vivaldi"})
            pair.save_state(path, session)
            self.assertEqual(pair.read_state(path), session)
            bad = root / "different.json"
            bad.symlink_to(path)
            self.assertIsNone(pair.read_state(bad))
            os.link(path, root / "hardlink")
            self.assertIsNone(pair.read_state(path))
            (root / "hardlink").unlink()
            session["start"] = "previous-process"
            path.write_text(json.dumps(session))
            self.assertIsNone(pair.read_state(path))
            with self.assertRaises(ValueError):
                pair.identity(pid, desktop=True)

    def test_focus_and_paste_never_launch_replacement_windows(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(pair, "identity", return_value="100"), \
                patch.object(pair, "runtime", return_value=Path(directory)), patch.object(pair, "KWin"), \
                patch.object(pair, "launch") as launch:
            for action in ("focus", "paste"):
                response = pair.handle("codex", action, 123, "reviewed")
                self.assertFalse(response["paired"])
                self.assertFalse(response["pasted"])
            launch.assert_not_called()

    def test_local_window_token_only_redirects_to_requested_provider(self):
        with pair.Landing(pair.URLS["gemini"]) as landing:
            response = urlopen(landing.url, timeout=2)
            self.assertIn(landing.marker, response.read().decode())
            self.assertEqual(response.getheader("Referrer-Policy"), "no-referrer")
            with self.assertRaises(HTTPError) as unknown:
                urlopen(landing.url + "/wrong", timeout=2)
            self.assertEqual(unknown.exception.code, 404)
            unknown.exception.close()
            observed = []

            def follow_local_redirect():
                try:
                    build_opener(DoNotFollow()).open(landing.url + "/go", timeout=2)
                except HTTPError as error:
                    observed.append((error.code, error.headers.get("Location")))
                    error.close()

            worker = threading.Thread(target=follow_local_redirect)
            worker.start()
            self.assertFalse(landing.redirected.wait(0.05))
            landing.release.set()
            worker.join(2)
            self.assertEqual(observed, [(303, pair.URLS["gemini"])])


if __name__ == "__main__":
    unittest.main()
