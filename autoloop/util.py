"""Boring, dependency-free plumbing shared by every phase.

Nothing here is interesting, which is the point: the loop's correctness lives in
the phases above it, so the plumbing stays obvious and importable on its own.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path


def now_iso() -> str:
    """UTC timestamp, the one format every file the loop writes uses."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_text(path: Path) -> str:
    """Text of a file, or "" when it is missing. Missing is normal, not an error:
    the loop's files (next.md, state.md, history.md) may legitimately not exist yet."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except (FileNotFoundError, IsADirectoryError):
        return ""


def read_json(path: Path) -> dict:
    """A JSON object, or {} for missing, empty or malformed content. A corrupt
    control file must degrade to 'no flags', never crash the worker."""
    text = read_text(path).strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def atomic_write(path: Path, text: str) -> None:
    """Write via a temp file in the SAME directory, then os.replace().

    A reader (the dashboard, an operator, a second worker) must never see a
    half-written file, and a crash must never truncate the target. The
    same-device check is the cheap guard against a tmp file landing on another
    filesystem, where os.replace is not atomic.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.tmp"
    with open(tmp, "wb") as fh:
        fh.write(text.encode("utf-8"))
        fh.flush()
        os.fsync(fh.fileno())
    if os.stat(tmp).st_dev != os.stat(path.parent).st_dev:
        tmp.unlink(missing_ok=True)
        raise OSError("temp file is on a different filesystem")
    os.replace(tmp, path)


def write_json(path: Path, data: dict) -> None:
    atomic_write(path, json.dumps(data, indent=2) + "\n")


def mtime_age(path: Path) -> float:
    """Seconds since the file was last modified, or inf when it is missing."""
    try:
        return time.time() - path.stat().st_mtime
    except FileNotFoundError:
        return float("inf")


def log(msg: str) -> None:
    """One timestamped line to stdout, flushed. The resident worker redirects
    this to its log file; tests leave it going to the terminal."""
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)
