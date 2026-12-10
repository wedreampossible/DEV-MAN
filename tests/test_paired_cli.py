"""Exercise both subscription CLI transports offline using documented provider events."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "tools/ai-workspace/paired_cli.py"
SPEC = importlib.util.spec_from_file_location("paired_cli", SCRIPT)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)
SESSION = "0199a213-81c0-7800-8aa1-bbab2a035a53"

FIXTURE = r'''#!/usr/bin/python3
import json, os, pathlib, sys, time
args = sys.argv[1:]
assert all("PROMPT_" not in a for a in args)
assert "OPENAI_API_KEY" not in os.environ
assert "GEMINI_API_KEY" not in os.environ
assert pathlib.Path.cwd().name == "test project"
session = "0199a213-81c0-7800-8aa1-bbab2a035a53"
def event(**kwargs):
    print(json.dumps(kwargs))
if pathlib.Path(sys.argv[0]).name == "agy":
    assert "--dangerously-skip-permissions" not in args and "--sandbox" in args
    assert all(args[args.index(flag) + 1] == "stream-json" for flag in ("--input-format", "--output-format"))
    input_event = json.load(sys.stdin)
    assert input_event["event"] == "user"
    prompt = input_event["message"]["content"]
    if prompt == "PROMPT_resume":
        assert args[args.index("--conversation")+1] == session
    event(event="step_update",step_update={"text_delta":"agent/tool progress must stay private"})
    if prompt == "PROMPT_failed":
        event(event="result",result={"status":"ERROR","response":"DO NOT LEAK","error":"authentication failure private account info"})
        sys.exit(1)
    if prompt == "PROMPT_overflow":
        print("a"*40000);time.sleep(4)
    if prompt == "PROMPT_timeout":
        time.sleep(4)
    reply = "\x1b[32mAnswer\x1b[0m\x1b]52;x;never echo this\x07\r\n" + prompt
    event(event="result",result={"status":"SUCCESS","conversation_id":session,"response":reply})
else:
    assert args.index("-C") < (args.index("resume") if "resume" in args else len(args))
    assert args[args.index("--sandbox")+1] == "workspace-write"
    assert args[-1] == "-"
    prompt = sys.stdin.read()
    if prompt == "PROMPT_resume":
        assert "resume" in args and args[-2] == session
    event(type="thread.started",thread_id=session)
    event(type="item.completed",item={"type":"agent_message","text":"Intermediate commentary"})
    event(type="item.completed",item={"type":"command_execution","output":"private subprocess output"})
    if prompt == "PROMPT_missing":
        event(type="turn.completed");sys.exit(0)
    if prompt == "PROMPT_fifo":
        os.mkfifo(args[args.index("-o")+1]);event(type="turn.completed");sys.exit(0)
    if prompt == "PROMPT_alias":
        pathlib.Path(args[args.index("-o")+1]).symlink_to("/etc/hostname");event(type="turn.completed");sys.exit(0)
    if prompt == "PROMPT_incomplete":
        sys.exit(0)
    if prompt == "PROMPT_corrupt":
        print("private corrupt output");sys.exit(0)
    pathlib.Path(args[args.index("-o")+1]).write_text("Answer\n"+prompt)
    event(type="turn.completed")
'''

class PairedCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.project = self.root / "test project"
        self.project.mkdir()
        directory = self.root / ".local/bin"
        directory.mkdir(parents=True)
        for exe in ("agy", "codex"):
            executable = directory / exe
            executable.write_text(FIXTURE)
            executable.chmod(0o700)
        self.env = dict(os.environ, HOME=str(self.root), OPENAI_API_KEY="fixture-test",
                        GEMINI_API_KEY="fixture-test", XDG_DATA_HOME=str(self.root / "data"))
        self.settings = patch.dict(os.environ, self.env)
        self.settings.start()
        self.addCleanup(self.settings.stop)

    def turn(self, provider, prompt, session=None, **fields):
        req = dict(provider=provider,prompt=prompt,session_id=session,**fields)
        result = subprocess.run([sys.executable, "-I", str(SCRIPT), "--workspace", str(self.project)],
                                input=json.dumps(req), capture_output=True, text=True,
                                timeout=6, env=self.env, check=True)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_send_and_resume_both_authenticated_clients(self):
        for provider in ("codex", "gemini"):
            with self.subTest(provider=provider):
                prompt = 'PROMPT_<code>&\n--unsafe-option\n$(touch bad)'
                first = self.turn(provider, prompt)
                self.assertEqual(first, {"reply":"Answer\n"+prompt,"session_id":SESSION})
                second = self.turn(provider, "PROMPT_resume", first["session_id"])
                self.assertEqual(second, {"reply":"Answer\nPROMPT_resume","session_id":SESSION})
                self.assertFalse((self.project / "bad").exists())

    def test_no_paths_commands_or_arbitrary_session_selector(self):
        for bad in (self.turn("gemini","PROMPT_a",session="--continue"),
                    self.turn("other","PROMPT_a"),
                    self.turn("codex","PROMPT_a",executable="/bin/foo"),
                    self.turn("codex","PROMPT_a",workspace="/tmp"),
                    self.turn("codex","x"*24001),
                    self.turn("codex","")):
            self.assertEqual(set(bad), {"error"})
        wrong_id = "0199a213-81c0-7800-8aa1-bbab2a035a54"
        self.assertIn("error",self.turn("codex","PROMPT_new",wrong_id))

    def test_no_progress_events_private_diagnostics_or_missing_final(self):
        for prompt in ("PROMPT_missing","PROMPT_incomplete","PROMPT_corrupt","PROMPT_fifo","PROMPT_alias"):
            response = self.turn("codex",prompt)
            self.assertEqual(set(response),{"error"})
            self.assertNotIn("private",response["error"])
        self.assertIn("sign in", self.turn("gemini","PROMPT_failed")["error"])

    def test_oversize_and_time_budget_stop_client(self):
        with patch.object(runner,"MAX_STREAM",2048):
            with self.assertRaisesRegex(runner.TurnError,"output limit"):
                runner.paired_turn(self.project,"gemini","PROMPT_overflow",None)
        with patch.object(runner,"TIMEOUT",0.1):
            with self.assertRaises(subprocess.TimeoutExpired):
                runner.paired_turn(self.project,"gemini","PROMPT_timeout",None)


if __name__ == "__main__":
    unittest.main()
