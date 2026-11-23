"""P9 — the attempt cap: block and stop (the ceiling).

A FAILURE leaves its unit queued on purpose, so it can be retried — which means
nothing used to count the failures. A unit the gate cannot pass re-ran for ever,
spending a model call each time. The cap counts CONSECUTIVE failed attempts on a
project and, at the ceiling, BLOCKS it: the unit is not retried and the loop
stops, leaving a marker the operator can see and clear.

The count is per project and resets the moment a run passes, so this is a brake
on a STUCK unit, never a lifetime quota on a busy project.
"""
from __future__ import annotations

from .config import Project
from .util import atomic_write, log, now_iso

BLOCKED_NAME = "BLOCKED.md"
DEFAULT_CAP = 3


def cap_of(project: Project) -> int:
    """The project's attempt cap. Reads `stall_pause_after`; a missing or bad value
    falls back to DEFAULT_CAP, and 0 (the source's "off") is treated as the default
    rather than as an infinite loop — a public walkthrough should not ship an
    uncapped brake by accident."""
    try:
        value = int(project.cfg.get("stall_pause_after", DEFAULT_CAP) or DEFAULT_CAP)
    except (TypeError, ValueError):
        return DEFAULT_CAP
    return value if value > 0 else DEFAULT_CAP


class Attempts:
    """Consecutive failed attempts on one project."""

    def __init__(self, cap: int = DEFAULT_CAP):
        self.cap = max(1, int(cap))
        self.count = 0

    def fail(self) -> int:
        """Count one refused/failed attempt; return the running total."""
        self.count += 1
        return self.count

    def ok(self) -> None:
        """A passing run clears the streak."""
        self.count = 0

    def spent(self) -> bool:
        return self.count >= self.cap


def blocked(project: Project) -> bool:
    """True when the project carries the durable BLOCKED marker."""
    return (project.dir / BLOCKED_NAME).exists()


def block(project: Project, reason: str) -> None:
    """Write the durable BLOCKED marker and say why. The unit is NOT retried.

    The task is deliberately left in `next.md`: clearing this file (after fixing
    the unit) is the operator's way to let the loop run it again.
    """
    atomic_write(project.dir / BLOCKED_NAME,
                 f"# BLOCKED — {project.slug}\n"
                 "\n"
                 f"blocked: {now_iso()}\n"
                 f"reason: {reason}\n"
                 "\n"
                 "The loop stopped this project's queue at the attempt cap. Fix the\n"
                 "unit and delete this file to let the loop run it again.\n")
    log(f"{project.slug}: BLOCKED — {reason}")
