"""P3 — pins the composer: deterministic briefs, and refusal of a blank spec."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autoloop import composer as c
from autoloop.util import read_text


def build_tree(tmp: str, *, spec: str | None = "A spec.\n", slices: str | None = None,
               cursor: str | None = "next_slice: 1\nattempts: 0\n",
               slug: str = "demo", domain: str = "games"):
    root = Path(tmp)
    work = root / "work" / domain / slug
    work.mkdir(parents=True)
    if spec is not None:
        (work / "SPEC.md").write_text(spec, encoding="utf-8")
    if slices is not None:
        (work / "SLICES.md").write_text(slices, encoding="utf-8")
    if cursor is not None:
        (work / "CURSOR.md").write_text(cursor, encoding="utf-8")
    mailbox = root / "projects" / slug
    mailbox.mkdir(parents=True)
    (mailbox / "config.yaml").write_text("model: x\n", encoding="utf-8")
    return root, work, mailbox


SLICE_ONE = "## SLICE 1\ngoal: build the thing\ndone_when: it runs\nartifact: out.txt\n"


class TestParsing(unittest.TestCase):
    def test_slices_parse_fields_and_a_continuation_line(self):
        text = ("## SLICE 1\ngoal: do a\ncontract:\n- stays true\n- also true\n"
                "done_when: ok\n## SLICE 2\ngoal: b\ndone_when: c\n")
        got = c.parse_slices(text)
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0]["goal"], "do a")
        self.assertIn("- also true", got[0]["contract"])
        self.assertEqual(got[0]["status"], "pending")

    def test_cursor_round_trips(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "CURSOR.md"
            c.write_cursor(p, "demo", 3, 1)
            cur = c.read_cursor(p)
            self.assertEqual(cur["next_slice"], 3)
            self.assertEqual(cur["attempts"], 1)

    def test_a_missing_cursor_reads_as_none(self):
        self.assertIsNone(c.read_cursor(Path("does-not-exist"))["next_slice"])


class TestRefusals(unittest.TestCase):
    def test_a_blank_spec_is_refused_and_nothing_is_queued(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, mailbox = build_tree(tmp, spec="   \n", slices=SLICE_ONE)
            code = c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", False)
            self.assertEqual(code, 2)
            self.assertEqual(read_text(mailbox / "next.md"), "")

    def test_a_blank_required_field_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            slices = "## SLICE 1\ngoal:\ndone_when: x\n"
            _, _, mailbox = build_tree(tmp, slices=slices)
            code = c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", False)
            self.assertEqual(code, 2)
            self.assertEqual(read_text(mailbox / "next.md"), "")

    def test_a_missing_cursor_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, mailbox = build_tree(tmp, slices=SLICE_ONE, cursor=None)
            code = c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", False)
            self.assertEqual(code, 2)
            self.assertEqual(read_text(mailbox / "next.md"), "")

    def test_a_blocked_slice_is_refused_not_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            slices = "## SLICE 1\ngoal: a\ndone_when: b\nstatus: blocked\n"
            _, _, mailbox = build_tree(tmp, slices=slices)
            code = c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", False)
            self.assertEqual(code, 2)
            self.assertEqual(read_text(mailbox / "next.md"), "")

    def test_no_project_mailbox_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "work" / "games" / "demo").mkdir(parents=True)
            (root / "work" / "games" / "demo" / "SPEC.md").write_text("s", encoding="utf-8")
            code = c.compose("demo", root / "work", root / "projects", "games", False)
            self.assertEqual(code, 2)


class TestWalk(unittest.TestCase):
    def test_done_slices_are_skipped_and_the_next_is_queued(self):
        with tempfile.TemporaryDirectory() as tmp:
            slices = ("## SLICE 1\ngoal: a\ndone_when: b\nstatus: done\n"
                      "## SLICE 2\ngoal: c\ndone_when: d\nartifact: out.txt\n")
            _, _, mailbox = build_tree(tmp, slices=slices)
            code = c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", False)
            self.assertEqual(code, 0)
            self.assertIn("slice2", read_text(mailbox / "next.md"))

    def test_an_exhausted_list_is_a_clean_no_op(self):
        with tempfile.TemporaryDirectory() as tmp:
            slices = "## SLICE 1\ngoal: a\ndone_when: b\nstatus: done\n"
            _, _, mailbox = build_tree(tmp, slices=slices)
            code = c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", False)
            self.assertEqual(code, 0)
            self.assertEqual(read_text(mailbox / "next.md"), "")

    def test_no_slices_is_a_no_op(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, mailbox = build_tree(tmp, slices="")
            code = c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", False)
            self.assertEqual(code, 0)
            self.assertEqual(read_text(mailbox / "next.md"), "")


class TestQueueing(unittest.TestCase):
    def test_a_brief_is_queued_with_the_marker_and_the_goal(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, work, mailbox = build_tree(tmp, slices=SLICE_ONE)
            code = c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", False)
            self.assertEqual(code, 0)
            queued = read_text(mailbox / "next.md")
            self.assertIn("<!-- composer:demo:slice1 -->", queued)
            self.assertIn("build the thing", queued)
            self.assertEqual(c.read_cursor(work / "CURSOR.md")["attempts"], 1)

    def test_the_same_slice_is_not_queued_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, mailbox = build_tree(tmp, slices=SLICE_ONE)
            c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", False)
            before = read_text(mailbox / "next.md")
            c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", False)
            self.assertEqual(read_text(mailbox / "next.md"), before)

    def test_the_ceiling_marks_the_slice_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, work, mailbox = build_tree(tmp, slices=SLICE_ONE,
                                          cursor="next_slice: 1\nattempts: 3\n")
            code = c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", False)
            self.assertEqual(code, 2)
            self.assertIn("blocked", read_text(work / "SLICES.md"))
            self.assertEqual(read_text(mailbox / "next.md"), "")

    def test_a_retry_carries_the_verifier_failure_and_asks_for_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, work, mailbox = build_tree(tmp, slices=SLICE_ONE,
                                          cursor="next_slice: 1\nattempts: 1\n")
            (work / "VERIFY.md").write_text("line 3: NAME undefined\n", encoding="utf-8")
            c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", False)
            queued = read_text(mailbox / "next.md")
            self.assertIn("FAILED LAST TIME", queued)
            self.assertIn("NAME undefined", queued)
            self.assertIn("## EDITS out.txt", queued, "a retry asks for anchored edits")

    def test_a_fresh_slice_never_carries_a_stale_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, work, mailbox = build_tree(tmp, slices=SLICE_ONE)
            (work / "VERIFY.md").write_text("leftover from an older slice\n", encoding="utf-8")
            c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", False)
            self.assertNotIn("FAILED LAST TIME", read_text(mailbox / "next.md"))

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, work, mailbox = build_tree(tmp, slices=SLICE_ONE)
            code = c.compose("demo", Path(tmp) / "work", Path(tmp) / "projects", "games", True)
            self.assertEqual(code, 0)
            self.assertEqual(read_text(mailbox / "next.md"), "")
            self.assertEqual(read_text(work / "CURSOR.md").count("attempts: 0"), 1)


if __name__ == "__main__":
    unittest.main()
