"""P11 — pins the planner: an empty queue can be refilled by a bounded self-prompt.

No GPU and no model: the planner is driven against `autoloop.mock`'s stub endpoint.
The refusals are the point — no plan file, no task, too short, or the same task
again — so each is exercised for real, not asserted on a call count alone.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autoloop import planner as p
from autoloop import queue as q
from autoloop import watcher as w
from autoloop.config import Project
from autoloop.mock import serve

ONE = "build unit one: the frame system, a star field and a controllable ship"
TWO = "build unit two: the market panel, with working buy and sell buttons"
SHORT = "do more"                                   # under planner_min_chars (40)

GOOD = ("## ARTIFACT out.txt\n"
        "OK\n"
        "## END_ARTIFACT\n"
        "TASK_COMPLETE\n")


def scripted(*replies):
    """A stub reply callable that answers with each scripted reply in turn, then the last."""
    box = {"i": 0}

    def reply(_body):
        i = box["i"]
        box["i"] += 1
        return replies[i] if i < len(replies) else replies[-1]

    return reply


def make_project(tmp: Path, name: str, *, planner: bool = False, plan: str | None = None,
                 extra: str = "") -> Project:
    d = tmp / name
    d.mkdir(parents=True)
    (d / "artifacts").mkdir(exist_ok=True)
    cfg = "model: stub\nrequire_write: true\nstall_pause_after: 3\n"
    if planner:
        cfg += "planner: true\n"
    cfg += extra
    (d / "config.yaml").write_text(cfg, encoding="utf-8")
    (d / "state.md").write_text("# state\n", encoding="utf-8")
    (d / "next.md").write_text(f"## TASK\n{ONE}\n", encoding="utf-8")
    (d / "history.md").write_text("", encoding="utf-8")
    if plan is not None:
        (d / "artifacts" / "PLAN.md").write_text(plan, encoding="utf-8")
    project = Project(d)
    return project


PLAN = "# PLAN\n- unit one [done]\n- unit two\n- unit three\n"


class TestPlanNext(unittest.TestCase):
    def test_a_plan_and_a_reply_yield_the_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), "p1", planner=True, plan=PLAN)
            stub = serve(f"## TASK\n{TWO}\n")
            try:
                project.cfg = {**project.cfg, "endpoint": stub.base_url}
                self.assertEqual(p.plan_next(project).strip(), f"## TASK\n{TWO}")
            finally:
                stub.stop()
            self.assertIn("PLANNER wrote the next task",
                          project.history.read_text(encoding="utf-8"))

    def test_no_plan_file_is_refused_before_any_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), "p2", planner=True, plan=None)
            stub = serve(f"## TASK\n{TWO}\n")
            try:
                project.cfg = {**project.cfg, "endpoint": stub.base_url}
                self.assertEqual(p.plan_next(project), "")
                self.assertEqual(stub.calls, 0, "no plan file -> the model is never asked")
            finally:
                stub.stop()

    def test_a_reply_without_a_task_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), "p3", planner=True, plan=PLAN)
            stub = serve("You should build a market next.")
            try:
                project.cfg = {**project.cfg, "endpoint": stub.base_url}
                self.assertEqual(p.plan_next(project), "")
            finally:
                stub.stop()

    def test_a_task_under_the_floor_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), "p4", planner=True, plan=PLAN)
            stub = serve(f"## TASK\n{SHORT}\n")
            try:
                project.cfg = {**project.cfg, "endpoint": stub.base_url}
                self.assertEqual(p.plan_next(project), "", "too short to be a real task")
            finally:
                stub.stop()

    def test_repeating_the_last_task_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), "p5", planner=True, plan=PLAN)
            stub = serve(f"## TASK\n{ONE}\n")
            try:
                project.cfg = {**project.cfg, "endpoint": stub.base_url}
                # the loop hands the planner the full section, delimiter included
                self.assertEqual(p.plan_next(project, last_task=f"## TASK\n{ONE}"), "")
            finally:
                stub.stop()

    def test_the_gate_verdict_is_fed_to_the_planner(self):
        with tempfile.TemporaryDirectory() as tmp:
            seen = {"fired": False}

            def reply(body):
                seen["fired"] = any("LAST GATE VERDICT" in str(m.get("content") or "")
                                    for m in body.get("messages") or [])
                return f"## TASK\n{TWO}\n"

            project = make_project(Path(tmp), "p6", planner=True, plan=PLAN)
            stub = serve(reply)
            try:
                project.cfg = {**project.cfg, "endpoint": stub.base_url}
                p.plan_next(project, verdict="gate REFUSED (exit 1): VERSION: 2 missing")
            finally:
                stub.stop()
            self.assertTrue(seen["fired"])

    def test_a_rambling_reply_cannot_queue_a_second_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), "p7", planner=True, plan=PLAN)
            stub = serve(f"## TASK\n{TWO}\n\n## TASK\nsomething else entirely\n")
            try:
                project.cfg = {**project.cfg, "endpoint": stub.base_url}
                task = p.plan_next(project)
            finally:
                stub.stop()
            self.assertIn("market panel", task)
            self.assertNotIn("something else entirely", task)


class TestMaybePlan(unittest.TestCase):
    def test_off_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), "off", planner=False, plan=PLAN)
            stub = serve(f"## TASK\n{TWO}\n")
            try:
                project.cfg = {**project.cfg, "endpoint": stub.base_url}
                self.assertEqual(p.maybe_plan(project), "")
                self.assertEqual(stub.calls, 0, "no planner call unless opted in")
            finally:
                stub.stop()

    def test_a_non_empty_queue_is_left_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), "busy", planner=True, plan=PLAN)
            stub = serve(f"## TASK\n{TWO}\n")
            try:
                project.cfg = {**project.cfg, "endpoint": stub.base_url}
                self.assertEqual(p.maybe_plan(project), "")
                self.assertEqual(stub.calls, 0, "the queue is not empty — do not plan")
            finally:
                stub.stop()

    def test_one_task_is_appended_to_an_empty_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), "fill", planner=True, plan=PLAN)
            (project.next).write_text("", encoding="utf-8")
            stub = serve(f"## TASK\n{TWO}\n")
            try:
                project.cfg = {**project.cfg, "endpoint": stub.base_url}
                self.assertEqual(p.maybe_plan(project).strip(), f"## TASK\n{TWO}")
            finally:
                stub.stop()
            self.assertIn("market panel", project.next.read_text(encoding="utf-8"))

    def test_a_paused_project_is_never_planned(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), "paused", planner=True, plan=PLAN)
            (project.next).write_text("", encoding="utf-8")
            project.control.write_text('{"paused": true}\n', encoding="utf-8")
            stub = serve(f"## TASK\n{TWO}\n")
            try:
                project.cfg = {**project.cfg, "endpoint": stub.base_url}
                self.assertEqual(p.maybe_plan(project), "")
                self.assertEqual(stub.calls, 0)
            finally:
                stub.stop()


class TestLoopRefill(unittest.TestCase):
    def test_the_loop_refills_and_runs_the_planned_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpd = Path(tmp)
            make_project(tmpd, "p1", planner=True, plan=PLAN)
            # call 1: the run's artifact   call 2: the planner writes TWO
            # call 3: the run of TWO       call 4: the planner yields nothing -> stop
            stub = serve(scripted(GOOD, f"## TASK\n{TWO}\n", GOOD, ""))
            try:
                loop = w.Loop([tmpd], endpoint=stub.base_url)
                done = loop.run()
            finally:
                stub.stop()
            project = Project(tmpd / "p1")
            self.assertEqual(done, 2, "the queued task and the planner-written one both ran")
            self.assertFalse(q.has_work(project), "the queue is empty when planning stops")
            hist = project.history.read_text(encoding="utf-8")
            self.assertIn("PLANNER wrote the next task", hist)
            self.assertIn("market panel", hist)

    def test_a_planner_that_yields_nothing_stops_instead_of_spinning(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpd = Path(tmp)
            make_project(tmpd, "p1", planner=True, plan=PLAN)
            stub = serve(scripted(GOOD, ""))          # the run passes; the planner writes nothing
            try:
                loop = w.Loop([tmpd], endpoint=stub.base_url)
                done = loop.run()
            finally:
                stub.stop()
            self.assertEqual(done, 1)
            self.assertEqual(stub.calls, 2, "one run, one planning attempt, then stop")
            self.assertFalse(q.has_work(Project(tmpd / "p1")))


if __name__ == "__main__":
    unittest.main()
