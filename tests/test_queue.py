"""P2 — pins the queue contract: parsing, editing, REPEAT, seed migration."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autoloop import queue as q
from autoloop.config import Project


def make(tmp: str, next_text: str = "", config: str = "") -> Project:
    d = Path(tmp)
    (d / "config.yaml").write_text(config, encoding="utf-8")
    (d / "next.md").write_text(next_text, encoding="utf-8")
    return Project(d)


class TestParsing(unittest.TestCase):
    def test_two_tasks_split_at_the_delimiter(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "## TASK\nfirst task\nline two\n\n## TASK\nsecond task\n")
            got = q.tasks(p)
            self.assertEqual(len(got), 2)
            self.assertIn("first task", got[0][0])
            self.assertIn("second task", got[0][1])
            self.assertEqual(got[1][1].strip(), "")

    def test_the_delimiter_is_exact(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "### TASK\nnot a task\n##  TASK\nnope\n")
            self.assertEqual(q.tasks(p), [])

    def test_the_remainder_after_the_top_task_is_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "## TASK\na\n## TASK\nb\n## TASK\nc\n")
            _, rem = q.tasks(p)[0]
            self.assertIn("b", rem)
            self.assertIn("c", rem)

    def test_first_task_section_discards_a_second(self):
        text = "preamble\n## TASK\nonly one\n## TASK\nshould be dropped\n"
        self.assertEqual(q.first_task_section(text), "## TASK\nonly one")
        self.assertEqual(q.first_task_section("no task here"), "")

    def test_task_label_skips_the_delimiter_and_the_repeat_line(self):
        self.assertEqual(q.task_label("## TASK\nREPEAT: 3\ndo the thing\n"), "do the thing")


class TestEditingTheQueue(unittest.TestCase):
    def test_drop_ran_task_removes_exactly_that_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "## TASK\nfirst\n## TASK\nsecond\n")
            top, _ = q.tasks(p)[0]
            self.assertTrue(q.drop_ran_task(p, top))
            left = [t for t, _ in q.tasks(p)]
            self.assertEqual(len(left), 1)
            self.assertIn("second", left[0])

    def test_a_task_added_while_one_runs_survives(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "## TASK\nrunning\n")
            top, _ = q.tasks(p)[0]
            q.append_task(p, "## TASK\nadded meanwhile\n")
            q.drop_ran_task(p, top)
            left = [t for t, _ in q.tasks(p)]
            self.assertEqual(len(left), 1)
            self.assertIn("added meanwhile", left[0])

    def test_a_task_removed_mid_run_is_not_re_added(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "## TASK\ngone\n")
            top, _ = q.tasks(p)[0]
            (p.dir / "next.md").write_text("", encoding="utf-8")  # operator cleared it
            self.assertFalse(q.drop_ran_task(p, top))
            self.assertEqual(q.read_text(p.next).strip(), "")

    def test_append_task_puts_it_at_the_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "## TASK\nfirst\n")
            q.append_task(p, "## TASK\nsecond\n")
            self.assertEqual([t for t, _ in q.tasks(p)][-1].strip(), "## TASK\nsecond")

    def test_append_task_adds_the_delimiter_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "")
            q.append_task(p, "bare body")
            self.assertEqual(q.tasks(p)[0][0], "## TASK\nbare body")


class TestRepeat(unittest.TestCase):
    def test_repeat_line_parsing(self):
        self.assertEqual(q.repeat_total("REPEAT: 3\njob"), 3)
        self.assertEqual(q.repeat_total("repeat: 7\njob"), 7)
        self.assertEqual(q.repeat_total("job only"), 1)
        self.assertEqual(q.repeat_total("REPEAT: 1"), 1)
        self.assertEqual(q.repeat_total("REPEAT: abc"), 1)
        self.assertEqual(q.repeat_total("REPEAT: 0"), 1)
        self.assertEqual(q.repeat_total("  REPEAT: 4  "), 4)
        self.assertEqual(q.repeat_next_text("REPEAT: 3\njob", 2), "REPEAT: 2\njob")
        crlf = "REPEAT: 5\r\nbody\r\n"
        self.assertEqual(q.repeat_next_text(crlf, 4), "REPEAT: 4\r\nbody\r\n")

    def test_endless_values_are_recognised(self):
        for word in ("endless", "forever", "infinite", "inf"):
            self.assertTrue(q.repeat_endless(f"REPEAT: {word}\njob"))

    def test_an_unusable_repeat_value_is_reported_not_swallowed(self):
        self.assertEqual(q.repeat_ignored("REPEAT: maybe\njob"), "maybe")
        self.assertEqual(q.repeat_ignored("REPEAT: 3\njob"), "")
        self.assertFalse(q.repeat_endless("REPEAT: 3\njob"))

    def test_requeue_counts_down_at_the_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "## TASK\nREPEAT: 3\njob\n")
            top, _ = q.tasks(p)[0]
            q.drop_ran_task(p, top)
            note = q.requeue_loop(p, top, removed=True)
            self.assertEqual(note, "loop: 2 run(s) left")
            self.assertIn("REPEAT: 2", q.tasks(p)[0][0])

    def test_the_ceiling_clamps_a_huge_repeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "## TASK\nREPEAT: 5000\njob\n", config="loop_max_runs: 2\n")
            top, _ = q.tasks(p)[0]
            q.drop_ran_task(p, top)
            note = q.requeue_loop(p, top, removed=True)
            self.assertEqual(note, "loop: 1 run(s) left")
            self.assertIn("REPEAT: 1", q.tasks(p)[0][0])

    def test_a_task_removed_mid_run_is_not_requeued(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "")
            note = q.requeue_loop(p, "REPEAT: 3\njob", removed=False)
            self.assertEqual(note, "")
            self.assertEqual(q.tasks(p), [])

    def test_a_plain_task_is_not_requeued(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "")
            self.assertEqual(q.requeue_loop(p, "just once", removed=True), "")


class TestSeedMigration(unittest.TestCase):
    def test_a_seed_becomes_the_first_task_then_retires(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "")
            (p.dir / "seed.md").write_text("do the first thing\n", encoding="utf-8")
            q.migrate_seed(p)
            self.assertEqual(q.tasks(p)[0][0], "## TASK\n\ndo the first thing")
            self.assertTrue(p.seed_done.exists())

    def test_a_seed_does_not_clobber_a_live_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "## TASK\nlive\n")
            (p.dir / "seed.md").write_text("ignored\n", encoding="utf-8")
            q.migrate_seed(p)
            self.assertEqual(len(q.tasks(p)), 1)
            self.assertIn("live", q.tasks(p)[0][0])


if __name__ == "__main__":
    unittest.main()
