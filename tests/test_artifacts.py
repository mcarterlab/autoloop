"""P5 — pins the artifact block contract and the name allowlist."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autoloop import artifacts as a
from autoloop.config import Project


def make(tmp: str, config: str = "") -> Project:
    d = Path(tmp)
    (d / "config.yaml").write_text(config, encoding="utf-8")
    return Project(d)


class TestNameAllowlist(unittest.TestCase):
    def test_good_names_are_accepted(self):
        for good in ("a.txt", "report.md", "a-b_c.1.txt", "a/b.txt",
                     "src/index.html", "docs/SPEC.md", "a/b/c.txt"):
            self.assertIsNone(a.validate_artifact_name(good), good)

    def test_bad_names_are_refused_with_a_reason(self):
        for bad in ("..\\evil.txt", "../evil.txt", ".hidden", "evil.exe", "evil.js",
                    "sp ace.txt", "src/../../escape.txt", "..", "./a.txt",
                    "/abs.txt", "C:/abs.txt", "a//b.txt", "src/", "src/.hidden",
                    "a\\b.txt", ""):
            self.assertIsNotNone(a.validate_artifact_name(bad), bad)


class TestExtraction(unittest.TestCase):
    def test_blocks_are_extracted_in_order(self):
        text = ("## ARTIFACT one.txt\nbody one\n## END_ARTIFACT\n"
                "noise\n"
                "## ARTIFACT two.md\nline1\n## line2\n## END_ARTIFACT\n")
        got = a.extract_artifacts(text)
        self.assertEqual([n for n, _ in got], ["one.txt", "two.md"])
        self.assertEqual(got[1][1].strip(), "line1\n## line2")

    def test_a_reply_with_no_block_extracts_nothing(self):
        self.assertEqual(a.extract_artifacts("just prose\n"), [])


class TestWriting(unittest.TestCase):
    def test_a_write_lands_under_artifacts_with_a_trailing_newline(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp)
            written = a.write_artifacts(p, [("out.txt", "hello")])
            self.assertEqual(written, ["out.txt"])
            self.assertEqual((p.artifacts / "out.txt").read_text(encoding="utf-8"), "hello\n")

    def test_a_two_directory_skeleton_is_written_under_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp)
            written = a.write_artifacts(p, [("src/index.html", "<html></html>"),
                                            ("docs/SPEC.md", "# SPEC")])
            self.assertEqual(written, ["src/index.html", "docs/SPEC.md"])
            self.assertTrue((p.artifacts / "src" / "index.html").exists())
            self.assertFalse((p.dir / "src").exists(), "subpaths stay under artifacts/")

    def test_a_traversal_writes_nothing_anywhere(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp)
            written = a.write_artifacts(p, [("src/../../escape.txt", "nope")])
            self.assertEqual(written, [])
            self.assertEqual(list(Path(tmp).rglob("escape.txt")), [])

    def test_an_absolute_name_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp)
            self.assertEqual(a.write_artifacts(p, [("C:/abs.txt", "x")]), [])

    def test_an_artifacts_prefix_is_tolerated_and_rewritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp)
            written = a.write_artifacts(p, [("artifacts/out.txt", "x")])
            self.assertEqual(written, ["out.txt"])
            self.assertTrue((p.artifacts / "out.txt").exists())

    def test_a_name_outside_allowed_dirs_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "allowed_dirs: [\"%s/only\"]\n" % Path(tmp).as_posix())
            self.assertEqual(a.write_artifacts(p, [("out.txt", "x")]), [])

    def test_digests_are_sha1_of_the_bytes_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp)
            a.write_artifacts(p, [("out.txt", "hello")])
            d = a.artifact_digests(p, ["out.txt", "missing.txt"])
            self.assertIn("out.txt", d)
            self.assertNotIn("missing.txt", d)


if __name__ == "__main__":
    unittest.main()
