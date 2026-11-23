"""P12 — pins nested loops: a parent driving a CHILD loop inline, guarded and bounded.

No GPU and no model: the child is driven against `autoloop.mock`'s stub endpoint,
so every path below is exercised for real — the child's task runs, its gate runs,
its verdict is read back from its own history, and a refusal is surfaced rather
than swallowed. The guards (unpaused child, run ceiling) are the point.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from autoloop import queue as q
from autoloop import subloop as s
from autoloop import watcher as w
from autoloop.config import Project
from autoloop.mock import serve

GOOD = ("## ARTIFACT out.txt\n"
        "OK\n"
        "## END_ARTIFACT\n"
        "TASK_COMPLETE\n")
BAD = ("## ARTIFACT out.txt\n"
       "not done\n"
       "## END_ARTIFACT\n"
       "TASK_COMPLETE\n")

# A gate that refuses unless the artifact says OK — the child's own accept.
GATE = ("import sys\n"
        "from pathlib import Path\n"
        "p = Path('artifacts/out.txt')\n"
        "if not p.is_file() or 'OK' not in p.read_text(encoding='utf-8'):\n"
        "    print('gate: out.txt is not OK'); sys.exit(1)\n"
        "print('gate: PASS'); sys.exit(0)\n")

REPO_ROOT = Path(w.__file__).resolve().parent.parent


def make_project(root: Path, name: str, *, task: str, gate: bool = True,
                 paused: bool = False) -> Project:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "tools").mkdir(exist_ok=True)
    (d / "artifacts").mkdir(exist_ok=True)
    (d / "tools" / "gate.py").write_text(GATE, encoding="utf-8")
    py = sys.executable.replace("\\", "/")
    cfg = "model: stub\nrequire_write: true\nstall_pause_after: 3\n"
    if gate:
        cfg += f"gate_command: {py} tools/gate.py\n"
    (d / "config.yaml").write_text(cfg, encoding="utf-8")
    (d / "state.md").write_text("# state\n", encoding="utf-8")
    (d / "next.md").write_text(f"## TASK\n{task}\n", encoding="utf-8")
    (d / "history.md").write_text("", encoding="utf-8")
    if paused:
        (d / "control.json").write_text('{"paused": true}\n', encoding="utf-8")
    return Project(d)


def reply_for(token: str = "PARENT"):
    """A stub that passes the project whose task carries `token`, and fails the rest."""
    def reply(body):
        return GOOD if token in str(body) else BAD
    return reply


class TestChildSlug(unittest.TestCase):
    def test_a_directive_yields_the_slug(self):
        self.assertEqual(s.child_slug("## TASK\nbuild it\nSUBLOOP: kid\n"), "kid")

    def test_it_is_case_insensitive_and_ignores_a_comment(self):
        self.assertEqual(s.child_slug("## TASK\nsubloop:   Kid   # the child\n"), "Kid")

    def test_no_directive_yields_nothing(self):
        self.assertEqual(s.child_slug("## TASK\njust build it\n"), "")

    def test_only_the_first_directive_counts(self):
        self.assertEqual(s.child_slug("SUBLOOP: one\nSUBLOOP: two\n"), "one")


class TestResolveChild(unittest.TestCase):
    def test_a_child_under_its_parent_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = make_project(root, "parent", task="x")
            make_project(parent.dir, "kid", task="kid task")
            self.assertEqual(s.resolve_child(parent, "kid", [root]), parent.dir / "kid")

    def test_a_sibling_child_under_a_root_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = make_project(root, "parent", task="x")
            make_project(root, "sib", task="kid task")
            self.assertEqual(s.resolve_child(parent, "sib", [root]), root / "sib")

    def test_an_unknown_child_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = make_project(root, "parent", task="x")
            self.assertIsNone(s.resolve_child(parent, "ghost", [root]))


class TestRunChild(unittest.TestCase):
    def test_an_unpaused_child_is_refused_before_anything_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child = make_project(root, "kid", task="child: build it")
            stub = serve(GOOD)
            try:
                loop = w.Loop([], endpoint=stub.base_url)
                with self.assertRaises(s.Refused):
                    s.run_child(child, loop)
                self.assertEqual(stub.calls, 0, "a refused child is never driven")
            finally:
                stub.stop()
            self.assertTrue(q.has_work(child), "the refused child keeps its task")

    def test_allow_unpaused_drives_it_anyway(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child = make_project(root, "kid", task="child: build it")
            stub = serve(GOOD)
            try:
                loop = w.Loop([], endpoint=stub.base_url)
                self.assertEqual(s.run_child(child, loop, allow_unpaused=True), 1)
            finally:
                stub.stop()

    def test_a_paused_child_is_driven_to_its_passing_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child = make_project(root, "kid", task="child: build it", paused=True)
            stub = serve(GOOD)
            try:
                loop = w.Loop([], endpoint=stub.base_url)
                self.assertEqual(s.run_child(child, loop), 1)
            finally:
                stub.stop()
            self.assertFalse(q.has_work(child), "the child's task was consumed")
            self.assertIn("GATE PASS", child.history.read_text(encoding="utf-8"))
            self.assertEqual(s.verdict_of(child), "PASS")

    def test_a_blocked_child_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child = make_project(root, "kid", task="child: build it", paused=True)
            (child.dir / "BLOCKED.md").write_text("blocked\n", encoding="utf-8")
            stub = serve(GOOD)
            try:
                loop = w.Loop([], endpoint=stub.base_url)
                self.assertEqual(s.run_child(child, loop), 0)
                self.assertEqual(stub.calls, 0)
            finally:
                stub.stop()

    def test_the_run_ceiling_stops_a_child_that_cannot_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child = make_project(root, "kid", task="child: build it", paused=True)
            stub = serve(BAD)                       # the gate refuses every attempt
            try:
                loop = w.Loop([], endpoint=stub.base_url)
                self.assertEqual(s.run_child(child, loop, max_runs=2), 2)
            finally:
                stub.stop()
            self.assertEqual(s.verdict_of(child), "REFUSED")
            self.assertEqual(stub.calls, 2, "the ceiling bounds the child's model calls")

    def test_a_child_with_no_gate_is_accepted_vacuously(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child = make_project(root, "kid", task="child: build it", gate=False, paused=True)
            stub = serve(GOOD)
            try:
                loop = w.Loop([], endpoint=stub.base_url)
                s.run_child(child, loop)
            finally:
                stub.stop()
            self.assertEqual(s.verdict_of(child), "PASS")

    def test_a_child_that_never_ran_was_never_judged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child = make_project(root, "kid", task="child: build it", paused=True)
            self.assertEqual(s.verdict_of(child), "none")


class TestDrive(unittest.TestCase):
    def test_a_refused_child_is_surfaced_with_its_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = make_project(root, "parent", task="PARENT delegate")
            child = make_project(parent.dir, "kid", task="child: build it", paused=True)
            stub = serve(reply_for("PARENT"))       # parent passes, child refuses
            try:
                loop = w.Loop([], endpoint=stub.base_url)
                result = s.drive(parent, "kid", loop, roots=[root], max_runs=1)
            finally:
                stub.stop()
            self.assertEqual(result.gate, "REFUSED")
            self.assertEqual(result.runs, 1)
            self.assertEqual(result.queued_left, 1, "the refused unit stays queued")
            self.assertIn(f"SUBLOOP {child.slug}: runs=1 gate=REFUSED", result.body())

    def test_an_unknown_child_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = make_project(root, "parent", task="x")
            stub = serve(GOOD)
            try:
                loop = w.Loop([], endpoint=stub.base_url)
                with self.assertRaises(s.Refused):
                    s.drive(parent, "ghost", loop, roots=[root])
            finally:
                stub.stop()


class TestLoopWiring(unittest.TestCase):
    def test_a_subloop_task_drives_its_child_on_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = make_project(root, "parent", task="PARENT: delegate the sub-build\nSUBLOOP: kid")
            child = make_project(parent.dir, "kid", task="child: build it", paused=True)
            stub = serve(GOOD)
            try:
                loop = w.Loop([root], endpoint=stub.base_url)
                project = loop.projects()[0]
                self.assertTrue(loop.run_task(project))
            finally:
                stub.stop()
            self.assertFalse(q.has_work(child), "the child ran and consumed its task")
            self.assertIn("· SUBLOOP kid", project.history.read_text(encoding="utf-8"))
            self.assertIn("GATE PASS", child.history.read_text(encoding="utf-8"))

    def test_a_task_without_the_directive_drives_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = make_project(root, "parent", task="PARENT: just build it")
            child = make_project(parent.dir, "kid", task="child: build it", paused=True)
            stub = serve(GOOD)
            try:
                loop = w.Loop([root], endpoint=stub.base_url)
                loop.run_task(loop.projects()[0])
            finally:
                stub.stop()
            self.assertTrue(q.has_work(child), "the child is untouched without a directive")
            self.assertEqual(stub.calls, 1, "only the parent's own call was made")

    def test_a_child_refusal_rides_into_the_parents_next_attempt(self):
        seen = {"fired": False}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def reply(body):
                text = str(body)
                if "FAILED LAST TIME" in text:      # the parent's SECOND task sees the verdict
                    seen["fired"] = True
                return GOOD if "PARENT" in text else BAD

            parent = make_project(
                root, "parent",
                task="PARENT one: delegate\nSUBLOOP: kid\n\n## TASK\nPARENT two: keep going")
            make_project(parent.dir, "kid", task="child: build it", paused=True)
            stub = serve(reply)
            try:
                loop = w.Loop([root], endpoint=stub.base_url)
                loop.run()
            finally:
                stub.stop()
            self.assertTrue(seen["fired"], "the child's refusal was fed to the parent's next attempt")
            self.assertIn("SUBLOOP kid: runs", (parent.dir / "history.md").read_text(encoding="utf-8"),
                          "the child's refusal is surfaced durably in the parent's history")

    def test_a_paused_project_is_skipped_by_the_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_project(root, "live", task="PARENT: build it")
            make_project(root, "held", task="PARENT: build it", paused=True)
            stub = serve(GOOD)
            try:
                loop = w.Loop([root], endpoint=stub.base_url)
                self.assertEqual(loop.run(), 1, "the paused project's queue did not advance")
            finally:
                stub.stop()
            self.assertTrue(q.has_work(Project(root / "held")), "the paused task is untouched")


class TestCli(unittest.TestCase):
    def _run(self, *args):
        env = dict(os.environ, PYTHONPATH=str(REPO_ROOT))
        return subprocess.run([sys.executable, "-m", "autoloop.subloop", *args],
                              capture_output=True, text=True, cwd=str(REPO_ROOT),
                              env=env, timeout=120)

    def test_the_cli_exits_zero_on_a_passing_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_project(root, "kid", task="child: build it", paused=True)
            (root / "reply.md").write_text(GOOD, encoding="utf-8")
            proc = self._run("kid", "--projects", str(root), "--mock", str(root / "reply.md"))
            out = proc.stdout + proc.stderr
            self.assertEqual(proc.returncode, 0, out)
            self.assertIn("SUBLOOP kid: runs=1 gate=PASS", out)

    def test_the_cli_exits_two_on_an_unpaused_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_project(root, "kid", task="child: build it")     # NOT paused
            proc = self._run("kid", "--projects", str(root))
            self.assertEqual(proc.returncode, 2)
            self.assertIn("not paused", proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
