"""P1 — pins the config contract. Run with no model and no network."""
from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

from autoloop.config import (
    DEFAULTS,
    Project,
    load_env_file,
    provider_of,
    resolve_api_key,
)


def make_project(tmp: str, config: str = "") -> Project:
    d = Path(tmp)
    (d / "config.yaml").write_text(config, encoding="utf-8")
    return Project(d)


class TestDefaultsAndMerge(unittest.TestCase):
    def test_a_bare_config_gets_every_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make_project(tmp)
            self.assertEqual(p.cfg["model"], DEFAULTS["model"])
            self.assertEqual(p.cfg["endpoint"], DEFAULTS["endpoint"])
            self.assertTrue(p.cfg["require_write"])

    def test_a_config_overrides_only_what_it_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make_project(tmp, "model: my-model\ntemperature: 0.2\n")
            self.assertEqual(p.cfg["model"], "my-model")
            self.assertEqual(p.cfg["temperature"], 0.2)
            self.assertEqual(p.cfg["max_tokens"], DEFAULTS["max_tokens"])

    def test_summarize_model_defaults_to_the_task_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make_project(tmp, "model: my-model\n")
            self.assertEqual(p.cfg["summarize_model"], "my-model")

    def test_a_config_that_is_not_a_mapping_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "config.yaml").write_text("- just\n- a\n- list\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                Project(d)


class TestProviderIsInferredFromTheEndpoint(unittest.TestCase):
    def test_loopback_is_local(self):
        self.assertEqual(provider_of({"endpoint": "http://localhost:11434/v1"}), "local")
        self.assertEqual(provider_of({"endpoint": "http://127.0.0.1:8080"}), "local")

    def test_anything_else_is_cloud(self):
        self.assertEqual(provider_of({"endpoint": "https://api.deepseek.com/v1"}), "cloud")

    def test_an_explicit_provider_wins(self):
        self.assertEqual(
            provider_of({"endpoint": "https://api.deepseek.com/v1", "provider": "local"}),
            "local",
        )


class TestAllowedDirs(unittest.TestCase):
    def test_defaults_to_the_project_and_its_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make_project(tmp)
            self.assertEqual(p.allowed(), [p.dir, p.artifacts])

    def test_a_target_inside_is_allowed_and_outside_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make_project(tmp)
            self.assertTrue(p.path_allowed(p.dir / "artifacts" / "a.txt"))
            self.assertFalse(p.path_allowed(Path(tmp).parent / "elsewhere.txt"))

    def test_a_traversal_out_of_an_allowed_dir_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make_project(tmp)
            sneaky = p.dir / "artifacts" / ".." / ".." / "escaped.txt"
            self.assertFalse(p.path_allowed(sneaky))


class TestControlFlags(unittest.TestCase):
    def test_flags_come_from_control_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make_project(tmp)
            self.assertFalse(p.paused())
            p.control.write_text('{"paused": true, "stop": true}', encoding="utf-8")
            self.assertTrue(p.paused())
            self.assertTrue(p.stop_requested())

    def test_a_corrupt_control_file_reads_as_no_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make_project(tmp)
            p.control.write_text("{not json", encoding="utf-8")
            self.assertFalse(p.paused())

    def test_clear_stop_leaves_pause_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make_project(tmp)
            p.control.write_text('{"paused": true, "stop": true}', encoding="utf-8")
            p.clear_stop()
            self.assertTrue(p.paused())
            self.assertFalse(p.stop_requested())


class TestApiKey(unittest.TestCase):
    def test_key_is_read_from_the_env_file_and_only_the_label_returns(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text('MY_KEY="sekret"\n', encoding="utf-8")
            cfg = {"api_key_env": ["MY_KEY"], "env_file": str(env)}
            key, label = resolve_api_key(cfg)
            self.assertEqual(key, "sekret")
            self.assertEqual(label, "MY_KEY")

    def test_the_process_environment_wins_over_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text("MY_KEY=from-file\n", encoding="utf-8")
            os.environ["MY_KEY"] = "from-env"
            try:
                key, _ = resolve_api_key({"api_key_env": ["MY_KEY"], "env_file": str(env)})
            finally:
                del os.environ["MY_KEY"]
            self.assertEqual(key, "from-env")

    def test_no_names_configured_means_no_key(self):
        self.assertEqual(resolve_api_key({"api_key_env": []}), (None, None))

    def test_a_missing_env_file_is_not_an_error(self):
        self.assertEqual(load_env_file("C:/does/not/exist.env"), {})


class TestLock(unittest.TestCase):
    def test_a_lock_is_taken_once_then_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make_project(tmp)
            self.assertTrue(p.acquire_lock())
            self.assertFalse(p.acquire_lock())
            p.release_lock()
            self.assertTrue(p.acquire_lock())
            p.release_lock()

    def test_a_held_lock_is_kept_fresh_by_the_heartbeat(self):
        """A slow model call must not let the next cron tick steal a live lock."""
        with tempfile.TemporaryDirectory() as tmp:
            p = make_project(tmp, "quiet_window_seconds: 0.2\nheartbeat_interval: 0.2\n")
            self.assertLess(p.staleness_threshold(), 1.0)
            with p.lock_held() as mine:
                self.assertTrue(mine, "the lock was free")
                time.sleep(p.staleness_threshold() + 0.3)
                self.assertFalse(p.lock_is_stale(),
                                 "untouched for longer than the window, but the heartbeat kept it live")
            self.assertFalse(p.lock.exists(), "released when the turn ended")

    def test_a_stale_lock_is_taken_over(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = make_project(tmp)
            p.lock.write_text("{}", encoding="utf-8")
            old = time.time() - (p.staleness_threshold() + 10)
            os.utime(p.lock, (old, old))
            self.assertTrue(p.acquire_lock())
            p.release_lock()


class TestUnknownKeysAreAnnounced(unittest.TestCase):
    """A key nothing reads is a typo that does nothing — it must be said aloud."""

    def test_an_unknown_key_is_logged_and_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            import contextlib
            import io
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                p = make_project(tmp, "gate_cmd: python tools/gate.py\nmodel: m\n")
            said = buf.getvalue()
            self.assertIn("gate_cmd", said)
            self.assertIn("unknown key", said)
            self.assertEqual(p.cfg["model"], "m")
            self.assertIsNone(p.cfg["gate_command"])  # the typo did NOT set the gate

    def test_a_clean_config_says_nothing_about_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            import contextlib
            import io
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                make_project(tmp, "model: m\ngate_command: python tools/gate.py\n")
            self.assertNotIn("unknown key", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
