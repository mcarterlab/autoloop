"""P7 — pins the gate, the verifier's command, and the refusal rules."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from autoloop import gate as g
from autoloop.config import Project

PY = f'"{sys.executable}"'


def project_with(tmp: str, gate_cmd: str = "", verify_cmd: str = "", extra: str = "") -> Project:
    d = Path(tmp)
    (d / "tools").mkdir(exist_ok=True)
    (d / "tools" / "gate_ok.py").write_text("import sys; sys.exit(0)\n", encoding="utf-8")
    (d / "tools" / "gate_bad.py").write_text("import sys; print('missing thing'); sys.exit(1)\n",
                                             encoding="utf-8")
    config = extra
    if gate_cmd:
        config += f"gate_command: '{gate_cmd}'\n"
    if verify_cmd:
        config += f"verify_command: '{verify_cmd}'\n"
    (d / "config.yaml").write_text(config, encoding="utf-8")
    return Project(d)


class TestGate(unittest.TestCase):
    def test_no_gate_command_accepts(self):
        with tempfile.TemporaryDirectory() as tmp:
            ok, msg = g.gate(project_with(tmp))
            self.assertTrue(ok)
            self.assertEqual(msg, "")

    def test_a_zero_exit_accepts(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = project_with(tmp, gate_cmd=f"{PY} tools/gate_ok.py")
            ok, msg = g.gate(p)
            self.assertTrue(ok)
            self.assertIn("PASS", msg)

    def test_a_nonzero_exit_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = project_with(tmp, gate_cmd=f"{PY} tools/gate_bad.py")
            ok, msg = g.gate(p)
            self.assertFalse(ok)
            self.assertIn("REFUSED", msg)
            self.assertIn("missing thing", msg)

    def test_a_shell_metacharacter_is_refused_and_nothing_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = project_with(tmp, gate_cmd=f"{PY} tools/gate_ok.py; echo hi")
            ok, msg = g.gate(p)
            self.assertFalse(ok)
            self.assertIn("metacharacter", msg)

    def test_an_argument_climbing_out_of_the_project_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = project_with(tmp, gate_cmd=f"{PY} ../escape.py")
            ok, msg = g.gate(p)
            self.assertFalse(ok)
            self.assertIn("climb out", msg)


class TestVerify(unittest.TestCase):
    def test_no_verify_command_is_a_no_op(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(g.verify(project_with(tmp)), "")

    def test_a_verify_command_reports_its_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = project_with(tmp, verify_cmd=f"{PY} tools/gate_bad.py")
            note = g.verify(p)
            self.assertIn("DISAGREED", note)
            self.assertIn("missing thing", note)


class TestCommandParsing(unittest.TestCase):
    def test_a_model_run_command_needs_an_allowlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "config.yaml").write_text("run_commands: []\n", encoding="utf-8")
            argv, why = g.parse_command(Project(d), "node --check a.js")
            self.assertIsNone(argv)
            self.assertIn("no run_commands", why or "")

    def test_a_prefix_match_admits_the_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "config.yaml").write_text("run_commands: [\"node --check\"]\n", encoding="utf-8")
            argv, why = g.parse_command(Project(d), "node --check a.js")
            self.assertEqual(argv, ["node", "--check", "a.js"])
            self.assertIsNone(why)

    def test_a_bare_program_is_not_a_prefix_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "config.yaml").write_text("run_commands: [\"node --check\"]\n", encoding="utf-8")
            argv, why = g.parse_command(Project(d), "node -e print(1)")
            self.assertIsNone(argv)
            self.assertIn("allowlisted", why or "")


if __name__ == "__main__":
    unittest.main()
