import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("catalog_runner", REPO / "tests" / "run_catalog_tests.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class FixtureParentTests(unittest.TestCase):
    def setUp(self):
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        if not runtime or not runner.trusted_directory(Path(runtime), private=True):
            self.skipTest("a private trusted XDG_RUNTIME_DIR is required")
        self.temp = tempfile.TemporaryDirectory(prefix="devman-fixture-test-", dir=runtime)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "repo"
        previous = os.umask(0)
        try:
            self.repo.mkdir(mode=0o770)
        finally:
            os.umask(previous)
        (self.repo / "target").mkdir(mode=0o700)

    def test_group_writable_worktree_falls_back_to_private_runtime(self):
        with patch.object(runner, "REPO", self.repo), patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.root)}):
            self.assertFalse(runner.trusted_directory(self.repo / "target"))
            self.assertEqual(runner.fixture_parent(), self.root)

    def test_missing_or_symlinked_runtime_fails_closed(self):
        link = self.root / "runtime-link"
        link.symlink_to(self.root, target_is_directory=True)
        with patch.object(runner, "REPO", self.repo), patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(link)}):
            self.assertFalse(runner.trusted_directory(link, private=True))
            with self.assertRaisesRegex(RuntimeError, "No safe fixture parent"):
                runner.fixture_parent()

    def test_missing_target_is_created_under_a_trusted_checkout(self):
        repo = self.root / "safe-repo"
        repo.mkdir(mode=0o700)
        with patch.object(runner, "REPO", repo):
            self.assertEqual(runner.fixture_parent(), repo / "target")
        self.assertEqual((repo / "target").stat().st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()
