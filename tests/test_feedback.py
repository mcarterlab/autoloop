"""P8 — pins the failure feedback: the verdict rides into the next attempt."""
from __future__ import annotations

import unittest

from autoloop import feedback as f


class TestNoWriteTail(unittest.TestCase):
    def test_a_short_reply_is_returned_stripped(self):
        self.assertEqual(f.no_write_tail("  hello  "), "hello")

    def test_the_word_FAILURE_is_scrubbed(self):
        # The loop counts its own failures by the literal string in history.md, so a
        # model's prose must never be able to inflate that count.
        self.assertEqual(f.no_write_tail("there is no FAILURE here"), "there is no FAIL-URE here")

    def test_a_long_reply_is_bounded_and_keeps_its_tail(self):
        out = f.no_write_tail("x" * 5000, limit=100)
        self.assertLess(len(out), 200)
        self.assertTrue(out.startswith("...[truncated]..."))
        self.assertTrue(out.endswith("x"))


class TestFailureBlock(unittest.TestCase):
    def test_no_verdict_yields_no_block(self):
        self.assertEqual(f.failure_block(""), "")
        self.assertEqual(f.failure_block("   \n"), "")

    def test_a_verdict_becomes_a_failure_block_naming_itself(self):
        block = f.failure_block("gate REFUSED (exit 1): VERSION: 2 missing")
        self.assertIn("FAILED LAST TIME", block)
        self.assertIn("VERSION: 2 missing", block)

    def test_a_long_verdict_is_bounded(self):
        block = f.failure_block("y" * 9000, limit=200)
        self.assertIn("[truncated", block)
        self.assertLess(len(block), 400)


class TestWithFeedback(unittest.TestCase):
    def setUp(self):
        self.messages = [
            {"role": "system", "content": "sys"},
            {"role": "system", "content": "state"},
            {"role": "user", "content": "do the task"},
        ]

    def test_no_verdict_leaves_the_messages_unchanged(self):
        self.assertEqual(f.with_feedback(self.messages, ""), self.messages)

    def test_a_verdict_is_injected_before_the_task(self):
        out = f.with_feedback(self.messages, "VERSION: 2 missing")
        self.assertEqual(len(out), 4)
        self.assertEqual(out[-1]["content"], "do the task")
        self.assertIn("FAILED LAST TIME", out[-2]["content"])
        self.assertEqual(out[-2]["role"], "system")

    def test_the_input_list_is_not_mutated(self):
        before = list(self.messages)
        f.with_feedback(self.messages, "x")
        self.assertEqual(self.messages, before)


if __name__ == "__main__":
    unittest.main()
