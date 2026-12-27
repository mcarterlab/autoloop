"""P1 — the project and its config contract.

A *project* is one directory with a `config.yaml` and four files the loop owns:

    next.md      the queue: `## TASK` sections, read top-first
    state.md     accumulated memory — the only thing fed back to the model
    history.md   append-only output, never read into context
    artifacts/   files a run wrote, confined to allowed_dirs

Every config field is optional. `DEFAULTS` below is the whole contract in one
place; a project's `config.yaml` overrides any key. The class here deliberately
covers only *identity and access* — where the files are, which paths a run may
touch, whether the operator has paused it. The queue, the model call and the
gate each get their own phase.
"""
from __future__ import annotations

import contextlib
import os
import threading
from pathlib import Path
from urllib.parse import urlparse

import yaml

from .util import log, mtime_age, now_iso, read_json, read_text, write_json

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}

DEFAULTS = {
    # --- route ---------------------------------------------------------------
    "endpoint": "http://localhost:11434/v1",  # OpenAI-compatible base URL
    "model": "qwen3.8:27b-64k-iq4xs",
    "provider": None,          # null = infer local/cloud from the endpoint host
    "api_key_env": [],         # env var names tried in order; values never logged
    "env_file": None,          # optional KEY=VALUE file to read those names from
    # --- request shaping -----------------------------------------------------
    "temperature": 0.6,
    "max_tokens": 4096,
    "timeout": 600,
    "think": False,            # Ollama extension label; see model.build_body
    "reasoning_effort": None,  # null = endpoint default ("none" when local)
    "keep_alive": None,        # Ollama-only: "5m" / 0 / -1; null = Ollama's own
    "extra_body": {},          # merged into the request body (e.g. free-SKU tags)
    "retries": 2,
    # --- the loop ------------------------------------------------------------
    "quiet_window_seconds": 3,
    "heartbeat_interval": 30,
    "summarize_model": None,   # null = same as `model`
    "loop_max_runs": 1000,     # hard ceiling on a task's REPEAT: N
    # --- what a run may touch ------------------------------------------------
    "allowed_dirs": [],        # [] = the project dir and its artifacts/
    "context_files": [],       # globs read off disk and injected before the task
    "context_max_chars": 8000,
    "run_timeout": 30,
    # --- acceptance ----------------------------------------------------------
    "verify_command": None,    # the project's own record checker; non-blocking
    "gate_command": None,      # the HARD gate; non-zero REFUSES the run
    "require_write": True,     # a run must land a file to count as done
    "stall_pause_after": 3,    # consecutive FAILED runs before auto-pause (0 = off)
    # --- the planner ---------------------------------------------------------
    "planner": False,
    "planner_plan": "artifacts/PLAN.md",
    "planner_prompt": None,
    "planner_min_chars": 40,
    # --- the contract the model is held to -----------------------------------
    "system_prompt": (
        "You are an autonomous builder working on a local project.\n"
        "You receive the project STATE (accumulated memory) and one TASK.\n"
        "Produce concrete output, not plans.\n\n"
        "Output rules:\n"
        "- To write a file, emit exactly:\n"
        "## ARTIFACT name.ext\n"
        "<file content>\n"
        "## END_ARTIFACT\n"
        "  Filenames: letters, digits, dot, dash, underscore only, and '/' may\n"
        "  separate one or more subdirectories (e.g. src/index.html, docs/SPEC.md),\n"
        "  so one run can lay down a folder skeleton. No leading dot, no '..', no\n"
        "  leading '/', never .exe .bat .cmd .ps1 .js .vbs .dll .scr.\n"
        "- To record durable memory for later tasks, emit exactly:\n"
        "## STATE_UPDATE\n"
        "## <Section name>\n"
        "<facts worth keeping>\n"
        "## END_STATE_UPDATE\n"
        "- End the reply with TASK_COMPLETE on its own line when the task is done.\n"
        "- Never ask questions. Never emit placeholder content.\n"
    ),
}


def load_env_file(path: str | None) -> dict[str, str]:
    """Read a KEY=VALUE file. Values stay inside this process and are never logged."""
    if not path or not os.path.exists(path):
        return {}
    out: dict[str, str] = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                out[key.strip()] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


def resolve_api_key(cfg: dict) -> tuple[str | None, str | None]:
    """Return (key, source_label). Only the LABEL is ever safe to log."""
    names = cfg.get("api_key_env") or []
    if isinstance(names, str):
        names = [names]
    file_env = load_env_file(cfg.get("env_file"))
    for name in names:
        value = os.environ.get(name) or file_env.get(name)
        if value:
            return value, str(name)
    return None, None


def provider_of(cfg: dict) -> str:
    """Which class a project is: `local`, `cloud`, or an explicit override.

    With no explicit `provider`, the endpoint host decides: a loopback host is
    local (it shares the one GPU and serialises), anything else is cloud (it is
    not gated and may run in parallel).
    """
    explicit = cfg.get("provider")
    if explicit in ("local", "cloud"):
        return explicit
    host = (urlparse(str(cfg.get("endpoint") or "")).hostname or "").lower()
    return "local" if host in LOCAL_HOSTS else "cloud"


class Project:
    """One project directory: its config, its files, and who may touch them."""

    def __init__(self, directory: Path):
        self.dir = directory
        self.slug = directory.name
        raw = yaml.safe_load(read_text(directory / "config.yaml")) or {}
        if not isinstance(raw, dict):
            raise ValueError(f"{self.slug}: config.yaml is not a mapping")
        self.cfg = {**DEFAULTS, **raw}
        # A key the engine does not read is a typo that silently does nothing —
        # the worst failure a config can have. Say it out loud, once per load.
        for key in sorted(set(raw) - set(DEFAULTS)):
            log(f"{self.slug}: config.yaml: unknown key {key!r} — ignored "
                f"(see docs/config.md for the contract)")
        if not self.cfg.get("summarize_model"):
            self.cfg["summarize_model"] = self.cfg["model"]
        self.state = directory / "state.md"
        self.next = directory / "next.md"
        self.history = directory / "history.md"
        self.lock = directory / "watcher.lock"
        self.artifacts = directory / "artifacts"
        self.seed = directory / "seed.md"
        self.seed_done = directory / "seed.done"
        self.control = directory / "control.json"

    @property
    def provider(self) -> str:
        return provider_of(self.cfg)

    # -- paths -----------------------------------------------------------------
    def allowed(self) -> list[Path]:
        dirs = self.cfg.get("allowed_dirs") or [str(self.dir), str(self.artifacts)]
        return [Path(d) for d in dirs]

    def path_allowed(self, target: Path) -> bool:
        """True when `target` is inside an allowed dir. Compared on realpath so a
        symlink or a `..` cannot walk out of the project."""
        tgt = os.path.normcase(os.path.realpath(target))
        for allowed in self.allowed():
            base = os.path.normcase(os.path.realpath(allowed))
            if tgt == base or tgt.startswith(base + os.sep):
                return True
        return False

    # -- control flags, written by the operator (or a UI) as a file -------------
    def flags(self) -> dict:
        return read_json(self.control)

    def paused(self) -> bool:
        return bool(self.flags().get("paused"))

    def stop_requested(self) -> bool:
        return bool(self.flags().get("stop"))

    def clear_stop(self) -> None:
        data = self.flags()
        if data.pop("stop", None):
            write_json(self.control, data)

    # -- lock ------------------------------------------------------------------
    def staleness_threshold(self) -> float:
        """How long a lock may sit untouched before it is considered abandoned.

        A live worker refreshes it once per heartbeat, so the floor must be wider
        than a heartbeat or we would steal a lock from a slow, live task.
        """
        quiet = float(self.cfg["quiet_window_seconds"])
        beat = float(self.cfg["heartbeat_interval"])
        return max(3 * quiet, 2 * beat)

    def lock_is_stale(self) -> bool:
        return mtime_age(self.lock) > self.staleness_threshold()

    def acquire_lock(self) -> bool:
        """Take the per-project lock, or return False if a live one is held.
        A stale lock (an earlier worker that died) is taken over and logged."""
        try:
            fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if not self.lock_is_stale():
                return False
            log(f"{self.slug}: stale lock (age {mtime_age(self.lock):.0f}s) — taking over")
            try:
                self.lock.unlink()
            except OSError:
                pass
            try:
                fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except OSError:
                return False
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write('{"pid": %d, "started": "%s"}\n' % (os.getpid(), now_iso()))
        return True

    def release_lock(self) -> None:
        try:
            self.lock.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            log(f"{self.slug}: could not remove lock: {exc}")

    @contextlib.contextmanager
    def lock_held(self):
        """Hold this project for the duration of one loop turn.

        Yields True when the lock is ours and False when another process holds a
        live one — the caller skips the project, it does not wait. A crashed run
        leaves its lock behind; the next loop finds it stale and takes it over.

        While held, a background thread touches the file once per `heartbeat`, so a
        lock cannot go stale merely because a model call is slow. That heartbeat is
        the reason the lock is safe to take at all: without it, every run longer than
        `staleness_threshold()` would have its lock stolen mid-flight by the next
        cron tick, which is worse than no lock.
        """
        if not self.acquire_lock():
            yield False
            return
        stop = threading.Event()
        beat = max(0.05, float(self.cfg["heartbeat_interval"]))

        def keep_fresh() -> None:
            while not stop.wait(beat):
                try:
                    os.utime(self.lock, None)
                except OSError:
                    return

        beater = threading.Thread(target=keep_fresh, name=f"lock-{self.slug}", daemon=True)
        beater.start()
        try:
            yield True
        finally:
            stop.set()
            beater.join(timeout=beat + 1.0)
            self.release_lock()
