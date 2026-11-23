"""P6 — pins the verifier: each static check, the rules layer, and the echo check."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from autoloop import verify as v

GOOD = "<html><head></head><body><script>var a = 1; function go(){ return a; }</script></body></html>\n"


def names(checks):
    return {c["name"]: c["ok"] for c in checks}


class TestStaticChecks(unittest.TestCase):
    def test_a_whole_file_passes(self):
        res = names(v.check_static(GOOD))
        self.assertTrue(all(res.values()), res)

    def test_a_file_cut_off_mid_write_fails_ends_html(self):
        res = names(v.check_static("<html><body><script>var a = 1"))
        self.assertFalse(res["ends_html"])

    def test_an_unbalanced_brace_is_caught(self):
        res = names(v.check_static("<html><script>function go(){</script></html>\n"))
        self.assertFalse(res["balanced_braces"])

    def test_braces_inside_a_string_or_comment_are_ignored(self):
        text = '<html><script>// } stray\nvar s = "{ not code }";</script></html>\n'
        self.assertTrue(names(v.check_static(text))["balanced_braces"])

    def test_the_line_ceiling_is_enforced(self):
        text = "<html>\n" + "x\n" * 900 + "</html>\n"
        res = names(v.check_static(text))
        self.assertEqual(res["line_ceiling"], False)

    def test_network_calls_are_refused(self):
        for snippet, key in (("fetch('/x')", "no_fetch"),
                             ("new XMLHttpRequest()", "no_xhr_or_socket"),
                             ("new WebSocket('wss://x')", "no_xhr_or_socket"),
                             ('<script type="module">', "no_module"),
                             ('<script src="app.js"></script>', "no_script_src"),
                             ("Math.random()", "no_math_random")):
            res = names(v.check_static("<html><script>" + snippet + "</script></html>\n"))
            self.assertFalse(res[key], f"{key} should refuse {snippet!r}")

    def test_an_external_url_is_refused(self):
        res = names(v.check_static('<html><img src="//cdn.example.com/x.png"></html>\n'))
        self.assertFalse(res["no_external_url"])

    def test_ad_code_is_refused(self):
        res = names(v.check_static("<html><script>window.ads.start()</script></html>\n"))
        self.assertFalse(res["no_ad_code"])

    def test_a_duplicated_top_level_definition_is_caught(self):
        text = "<html><script>\nfunction go(){}\nfunction go(){}\n</script></html>\n"
        self.assertFalse(names(v.check_static(text))["no_duplicate_definitions"])


class TestRulesLayer(unittest.TestCase):
    def test_a_disabled_check_is_omitted_never_green(self):
        text = "<html><script>Math.random()</script></html>\n"
        res = names(v.check_static(text, {"no_math_random": False}))
        self.assertNotIn("no_math_random", res)

    def test_the_ceiling_can_be_disabled_with_zero(self):
        text = "<html>\n" + "x\n" * 2000 + "</html>\n"
        self.assertNotIn("line_ceiling", names(v.check_static(text, {"line_ceiling": 0})))

    def test_omitted_keys_keep_the_default(self):
        text = "<html><script>fetch('/x')</script></html>\n"
        res = names(v.check_static(text, {"no_math_random": False}))
        self.assertEqual(res["no_fetch"], False)


class TestEchoCheck(unittest.TestCase):
    def test_an_identical_artifact_is_an_echo(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.html"
            b = Path(tmp) / "b.html"
            a.write_text(GOOD, encoding="utf-8")
            b.write_text(GOOD, encoding="utf-8")
            res = v.check_echo(a, b)
            assert res is not None
            self.assertFalse(res["ok"])
            self.assertIn("ECHOED", res["detail"])

    def test_a_changed_artifact_is_not_an_echo(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.html"
            b = Path(tmp) / "b.html"
            a.write_text(GOOD, encoding="utf-8")
            b.write_text(GOOD.replace("a = 1", "a = 2"), encoding="utf-8")
            res = v.check_echo(a, b)
            assert res is not None
            self.assertTrue(res["ok"])

    def test_no_input_means_no_echo_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.html"
            a.write_text(GOOD, encoding="utf-8")
            self.assertIsNone(v.check_echo(a, None))


class TestReport(unittest.TestCase):
    def test_a_good_artifact_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.html"
            a.write_text(GOOD, encoding="utf-8")
            rep = v.verify(a)
            self.assertEqual(rep["verdict"], "PASS")
            self.assertTrue(rep["ok"])

    def test_a_bad_artifact_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.html"
            a.write_text("<html>not closed\n", encoding="utf-8")
            self.assertFalse(v.verify(a)["ok"])

    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a.html"
            a.write_text(GOOD, encoding="utf-8")
            self.assertEqual(v.main(["--file", str(a)]), 0)
            b = Path(tmp) / "b.html"
            b.write_text("<html>broken\n", encoding="utf-8")
            self.assertEqual(v.main(["--file", str(b)]), 1)
            self.assertEqual(v.main(["--file", str(Path(tmp) / "missing.html")]), 2)


if __name__ == "__main__":
    unittest.main()
