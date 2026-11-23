"""P9 — pins the attempt cap: a stuck unit is blocked and the loop stops."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autoloop import attempts as a
from autoloop.config import Project


def project_with(tmp: str, config: str = "") -> Project:
    d = Path(tmp)
    (d / "config.yaml").write_text(config, encoding="utf-8")
    return Project(d)


class TestCounter(unittest.TestCase):
    def test_a_fresh_counter_is_not_spent(self):
        self.assertFalse(a.Attempts(3).spent())

    def test_the_cap_is_reached_after_that_many_failures(self):
        c = a.Attempts(3)
        self.assertEqual(c.fail(), 1)
        self.assertFalse(c.spent())
        self.assertEqual(c.fail(), 2)
        self.assertFalse(c.spent())
        self.assertEqual(c.fail(), 3)
        self.assertTrue(c.spent())

    def test_a_pass_clears_the_streak(self):
        c = a.Attempts(3)
        c.fail(); c.fail()
        c.ok()
        self.assertEqual(c.count, 0)
        self.assertFalse(c.spent())

    def test_the_cap_is_at_least_one(self):
        self.assertTrue(a.Attempts(0).spent() is False)
        c = a.Attempts(0)
        c.fail()
        self.assertTrue(c.spent(), "a cap of 0 must not mean an uncapped brake")


class TestCapOf(unittest.TestCase):
    def test_a_project_without_the_key_uses_the_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(a.cap_of(project_with(tmp)), a.DEFAULT_CAP)

    def test_the_project_value_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(a.cap_of(project_with(tmp, "stall_pause_after: 5\n")), 5)

    def test_zero_falls_back_to_the_default_not_to_infinity(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(a.cap_of(project_with(tmp, "stall_pause_after: 0\n")), a.DEFAULT_CAP)

    def test_a_junk_value_falls_back_to_the_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(a.cap_of(project_with(tmp, "stall_pause_after: 'soon'\n")),
                             a.DEFAULT_CAP)


class TestBlock(unittest.TestCase):
    def test_block_writes_a_marker_naming_the_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = project_with(tmp)
            self.assertFalse(a.blocked(p))
            a.block(p, "3 attempt(s) refused in a row")
            self.assertTrue(a.blocked(p))
            text = (p.dir / a.BLOCKED_NAME).read_text(encoding="utf-8")
            self.assertIn("BLOCKED", text)
            self.assertIn("3 attempt(s) refused in a row", text)
            self.assertIn(p.slug, text)


if __name__ == "__main__":
    unittest.main()
