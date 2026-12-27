"""P10 — pins the resident loop: queue -> model -> artifacts -> gate -> advance/block.

No GPU and no model: the loop is driven against `autoloop.mock`'s stub endpoint, so
every path below is exercised for real (a request shaped and sent, an artifact
written, a gate run, a verdict carried forward).
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from autoloop import watcher as w
from autoloop.attempts import BLOCKED_NAME
from autoloop import queue as q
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
PROSE = "I thought about it and it looks fine to me.\nTASK_COMPLETE\n"

# The succeed example's gate: refuse unless the artifact says OK.
GATE = ("import sys\n"
        "from pathlib import Path\n"
        "p = Path('artifacts/out.txt')\n"
        "if not p.is_file() or 'OK' not in p.read_text(encoding='utf-8'):\n"
        "    print('gate: out.txt is not OK'); sys.exit(1)\n"
        "print('gate: PASS'); sys.exit(0)\n")


def make_project(tmp: Path, name: str, *, gate: bool) -> Project:
    d = tmp / name
    d.mkdir(parents=True)
    (d / "tools").mkdir(exist_ok=True)
    (d / "tools" / "gate.py").write_text(GATE, encoding="utf-8")
    py = sys.executable.replace("\\", "/")
    cfg = "model: stub\nrequire_write: true\nstall_pause_after: 3\n"
    if gate:
        cfg += f"gate_command: {py} tools/gate.py\n"
    (d / "config.yaml").write_text(cfg, encoding="utf-8")
    (d / "state.md").write_text("# state\n", encoding="utf-8")
    (d / "next.md").write_text("## TASK\nWrite artifacts/out.txt\n", encoding="utf-8")
    (d / "history.md").write_text("", encoding="utf-8")
    (d / "artifacts").mkdir(exist_ok=True)
    return Project(d)


def saw_feedback(body: dict) -> bool:
    return any("FAILED LAST TIME" in str(m.get("content") or "")
               for m in (body.get("messages") or []))


class TestLoop(unittest.TestCase):
    def test_a_passing_run_advances_and_leaves_no_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpd = Path(tmp)
            stub = serve(GOOD)
            try:
                loop = w.Loop([tmpd], endpoint=stub.base_url)
                make_project(tmpd, "ok", gate=True)
                project = loop.projects()[0]
                self.assertTrue(loop.run_task(project))
            finally:
                stub.stop()
            self.assertFalse(q.has_work(project), "the task advanced")
            self.assertIn("GATE PASS", project.history.read_text(encoding="utf-8"))
            self.assertEqual(w.count_history(project)[1], 0)
            self.assertFalse((project.dir / BLOCKED_NAME).exists())

    def test_a_refused_run_stays_queued_and_the_verdict_rides_forward(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpd = Path(tmp)

            def reply(body):
                return GOOD if saw_feedback(body) else BAD

            stub = serve(reply)
            try:
                loop = w.Loop([tmpd], endpoint=stub.base_url)
                make_project(tmpd, "retry", gate=True)
                project = loop.projects()[0]
                first = loop.run_task(project)
            finally:
                stub.stop()

            self.assertFalse(first, "the refused run did not advance")
            self.assertTrue(q.has_work(project), "the unit stayed queued")
            self.assertIn("gate: out.txt is not OK", w.read_verdict(project),
                          "the gate's verdict was written for the next attempt")
            self.assertEqual(w.count_history(project)[1], 1)

            # second attempt: the mock only writes OK once it SEES the verdict
            stub2 = serve(reply)
            try:
                loop2 = w.Loop([tmpd], endpoint=stub2.base_url)
                project = loop2.projects()[0]
                second = loop2.run_task(project)
            finally:
                stub2.stop()
            self.assertTrue(second, "the retry advanced once the verdict was fed back")
            self.assertFalse(q.has_work(project))
            self.assertEqual(w.read_verdict(project), "", "the verdict is cleared on success")

    def test_a_unit_that_cannot_pass_is_blocked_at_the_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpd = Path(tmp)
            stub = serve(BAD)               # the gate refuses every artifact
            try:
                loop = w.Loop([tmpd], endpoint=stub.base_url)
                make_project(tmpd, "ceiling", gate=True)
                loop.run()
            finally:
                stub.stop()
            project = Project(tmpd / "ceiling")
            self.assertTrue((project.dir / BLOCKED_NAME).exists(), "blocked at the cap")
            self.assertTrue(q.has_work(project), "the unit is left queued under the marker")
            self.assertEqual(w.count_history(project)[1], 3, "three attempts, then stop")
            self.assertEqual(stub.calls, 3, "no further model calls once blocked")

    def test_a_prose_only_reply_is_retried_as_a_new_question(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpd = Path(tmp)
            state = {"n": 0}

            def reply(_body):
                state["n"] += 1
                return PROSE if state["n"] == 1 else GOOD

            stub = serve(reply)
            try:
                loop = w.Loop([tmpd], endpoint=stub.base_url)
                make_project(tmpd, "nudge", gate=False)
                project = loop.projects()[0]
                self.assertTrue(loop.run_task(project))
            finally:
                stub.stop()
            hist = project.history.read_text(encoding="utf-8")
            self.assertIn("REPLIED-WITHOUT-A-WRITE", hist)
            self.assertEqual(stub.calls, 2, "one rejected attempt, one good one")

    def test_a_seed_md_becomes_the_first_task_and_retires(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpd = Path(tmp)
            stub = serve(GOOD)
            try:
                project = make_project(tmpd, "seeded", gate=True)
                project.next.write_text("", encoding="utf-8")          # a fresh, empty queue
                project.seed.write_text("Write artifacts/out.txt\n", encoding="utf-8")
                loop = w.Loop([tmpd], endpoint=stub.base_url)
                self.assertEqual(loop.run(), 1, "the seeded task ran")
            finally:
                stub.stop()
            self.assertTrue(project.seed_done.exists(), "seed.md retired as seed.done")
            self.assertFalse(project.seed.exists())
            self.assertFalse(q.has_work(project), "the queue drained, so the seed became a task")
            self.assertIn("GATE PASS", project.history.read_text(encoding="utf-8"))

    def test_a_seed_md_never_clobbers_a_live_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpd = Path(tmp)
            stub = serve(GOOD)
            try:
                project = make_project(tmpd, "seeded", gate=False)
                project.seed.write_text("something else entirely\n", encoding="utf-8")
                loop = w.Loop([tmpd], endpoint=stub.base_url)
                self.assertEqual(loop.run(), 1, "the queued task ran, not the seed")
            finally:
                stub.stop()
            self.assertTrue(project.seed.exists(), "the seed waits for an empty queue")
            self.assertFalse(project.seed_done.exists())
            self.assertNotIn("something else entirely",
                             project.history.read_text(encoding="utf-8"),
                             "the seed's text was never run")

    def test_a_second_worker_on_one_project_is_refused(self):
        """The README tells you to schedule this. Two ticks overlapping must not race."""
        with tempfile.TemporaryDirectory() as tmp:
            tmpd = Path(tmp)
            project = make_project(tmpd, "busy", gate=False)
            self.assertTrue(project.acquire_lock(), "a worker is already in this project")
            stub = serve(GOOD)
            try:
                loop = w.Loop([tmpd], endpoint=stub.base_url)
                self.assertEqual(loop.run(), 0, "the second worker ran nothing")
                self.assertEqual(stub.calls, 0, "it did not even call the model")
            finally:
                stub.stop()
            self.assertTrue(q.has_work(project), "the queue was left alone")
            project.release_lock()

            # The lock is what refused it, not something else: released, it drains.
            stub2 = serve(GOOD)
            try:
                self.assertEqual(w.Loop([tmpd], endpoint=stub2.base_url).run(), 1)
            finally:
                stub2.stop()

    def test_the_loop_scans_a_directory_of_projects(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpd = Path(tmp)
            stub = serve(GOOD)
            try:
                make_project(tmpd, "a", gate=False)
                make_project(tmpd, "b", gate=False)
                loop = w.Loop([tmpd], endpoint=stub.base_url)
                # a directory root: children with config.yaml are the projects
                self.assertEqual(sorted(p.slug for p in loop.projects()), ["a", "b"])
                self.assertEqual(loop.run(), 2)
            finally:
                stub.stop()


class TestStateUpdate(unittest.TestCase):
    def test_a_state_update_block_is_folded_into_state_md(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), "s", gate=False)
            text = "## STATE_UPDATE\nbuilt the page\n## END_STATE_UPDATE\n"
            self.assertTrue(w.apply_state_update(project, text))
            self.assertIn("built the page", project.state.read_text(encoding="utf-8"))

    def test_a_reply_without_markers_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), "s", gate=False)
            before = project.state.read_text(encoding="utf-8")
            self.assertFalse(w.apply_state_update(project, "just prose"))
            self.assertEqual(project.state.read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()
