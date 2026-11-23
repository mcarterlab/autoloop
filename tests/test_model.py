"""P4 — pins the request routing, the cloud-key guard, and the message assembly."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from autoloop import model, prompt
from autoloop.config import Project


def make(tmp: str, config: str = "") -> Project:
    d = Path(tmp)
    (d / "config.yaml").write_text(config, encoding="utf-8")
    return Project(d)


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status
        self.text = ""

    def json(self):
        return self._payload


OK_PAYLOAD = {"choices": [{"message": {"content": "hello"}}],
              "usage": {"prompt_tokens": 1, "completion_tokens": 2}}


class TestRequestRouting(unittest.TestCase):
    def body(self, config: str) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            return model.build_body(make(tmp, config), [{"role": "user", "content": "x"}])

    def test_a_local_endpoint_disables_reasoning_the_ollama_way(self):
        body = self.body("endpoint: http://localhost:11434/v1\nthink: false\n")
        self.assertEqual(body["think"], False)
        self.assertEqual(body["reasoning_effort"], "none")

    def test_a_cloud_endpoint_gets_no_ollama_flags(self):
        body = self.body("endpoint: https://api.example.com/v1\n")
        self.assertNotIn("think", body)
        self.assertNotIn("reasoning_effort", body)

    def test_a_cloud_endpoint_can_opt_into_effort_and_extra_body(self):
        body = self.body("endpoint: https://api.example.com/v1\n"
                         "reasoning_effort: low\nextra_body:\n  tags: [user=me]\n")
        self.assertEqual(body["reasoning_effort"], "low")
        self.assertEqual(body["tags"], ["user=me"])

    def test_keep_alive_is_sent_only_to_a_local_endpoint(self):
        local = self.body("endpoint: http://127.0.0.1:11434/v1\nkeep_alive: 0\n")
        cloud = self.body("endpoint: https://api.example.com/v1\nkeep_alive: 0\n")
        self.assertEqual(local.get("keep_alive"), 0)
        self.assertNotIn("keep_alive", cloud)

    def test_keep_alive_is_absent_by_default(self):
        self.assertNotIn("keep_alive", self.body("endpoint: http://localhost:11434/v1\n"))

    def test_max_tokens_override_is_honoured(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "max_tokens: 4096\n")
            body = model.build_body(p, [{"role": "user", "content": "x"}], max_tokens=256)
            self.assertEqual(body["max_tokens"], 256)


class TestCloudKeyGuard(unittest.TestCase):
    def test_a_cloud_endpoint_without_a_key_is_refused_before_sending(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "endpoint: https://api.example.com/v1\n")
            with mock.patch("autoloop.model.requests.post") as post:
                with self.assertRaises(RuntimeError):
                    model.chat(p, [{"role": "user", "content": "x"}])
            post.assert_not_called()

    def test_a_localhost_endpoint_labelled_cloud_needs_no_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "endpoint: http://127.0.0.1:3490/v1\nprovider: cloud\n")
            with mock.patch("autoloop.model.requests.post",
                            return_value=FakeResponse(OK_PAYLOAD)) as post:
                text, _ = model.chat(p, [{"role": "user", "content": "x"}])
            self.assertTrue(post.called)
            self.assertEqual(text, "hello")

    def test_the_key_goes_in_the_header_and_only_the_label_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / "secrets.env"
            env.write_text("MY_KEY=sekret\n", encoding="utf-8")
            p = make(tmp, f"endpoint: https://api.example.com/v1\nenv_file: \"{env.as_posix()}\"\n"
                          "api_key_env: [MY_KEY]\n")
            calls = {}

            def fake_post(url, headers=None, json=None, timeout=None):
                calls["headers"] = headers
                return FakeResponse(OK_PAYLOAD)

            with mock.patch("autoloop.model.requests.post", side_effect=fake_post):
                _, meta = model.chat(p, [{"role": "user", "content": "x"}])
            self.assertEqual(calls["headers"]["Authorization"], "Bearer sekret")
            self.assertEqual(meta["key_source"], "MY_KEY")


class TestMessageAssembly(unittest.TestCase):
    def test_no_context_key_builds_three_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp)
            msgs = prompt.build_messages(p, "STATE", "TASK")
            self.assertEqual([m["role"] for m in msgs], ["system", "system", "user"])
            self.assertEqual(msgs[-1]["content"], "TASK")

    def test_a_context_file_is_injected_between_state_and_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "context_files: [SPEC.md]\n")
            (p.dir / "SPEC.md").write_text("the spec body\n", encoding="utf-8")
            msgs = prompt.build_messages(p, "STATE", "TASK")
            self.assertEqual([m["role"] for m in msgs], ["system", "system", "system", "user"])
            self.assertIn("the spec body", msgs[2]["content"])

    def test_a_path_outside_allowed_dirs_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "context_files: [\"../outside.txt\"]\n")
            (Path(tmp).parent / "outside.txt").write_text("secret\n", encoding="utf-8")
            self.assertIsNone(prompt.build_context_block(p))

    def test_an_absolute_pattern_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "context_files: [\"C:/Windows/win.ini\"]\n")
            self.assertIsNone(prompt.build_context_block(p))

    def test_the_budget_is_enforced_not_just_logged(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "context_files: [big.txt]\ncontext_max_chars: 60\n")
            (p.dir / "big.txt").write_text("A" * 500, encoding="utf-8")
            block, meta = prompt.build_context_block(p)
            assert block is not None
            self.assertLessEqual(len(block), 60 + len(prompt.CONTEXT_HEADER))
            self.assertIn("big.txt", meta["truncated"])

    def test_a_glob_that_matches_nothing_is_a_no_op(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make(tmp, "context_files: [\"*.nope\"]\n")
            self.assertIsNone(prompt.build_context_block(p))


if __name__ == "__main__":
    unittest.main()
