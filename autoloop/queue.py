"""P2 — the queue: `## TASK` sections, and REPEAT.

`next.md` **is** the queue. One `## TASK` section is one job; the worker takes the
top one, runs it, then removes exactly that section. The parsing rules are
deliberately literal and case-sensitive — a task starts at an exact line
`## TASK` (no leading whitespace, no `###`) and runs to the next delimiter or EOF.

A job runs **once** by default. A line `REPEAT: N` anywhere in the task makes it
run N times in total: after each success it goes back at the END of the queue
with the count one lower. The queue is the counter — no side file, so a restart
cannot lose the count. `REPEAT: endless` (and the words people reach for) re-queues
the text unchanged; the run counter is then the completed-task count in history.
"""
from __future__ import annotations

import re

from .config import Project
from .util import atomic_write, log, read_text

TASK_DELIM = "## TASK"

REPEAT_RE = re.compile(r"^[ \t]*repeat:[ \t]*(\d+)[ \t]*(?=\r?$)",
                       re.IGNORECASE | re.MULTILINE)
# Any REPEAT value that is not a number. "endless" is the documented one; the
# rest are accepted so a wrong guess is not silently inert.
ENDLESS_VALUES = {"endless", "forever", "infinite", "inf", "forever!"}
REPEAT_RAW_RE = re.compile(r"^[ \t]*repeat:[ \t]*(.+?)[ \t]*\r?$",
                           re.IGNORECASE | re.MULTILINE)

_CRLF = "\r\n"


# ---------------------------------------------------------------- parsing

def tasks(project: Project) -> list[tuple[str, str]]:
    """Return [(task_text, remainder_after_this_task)] parsed from next.md.

    The remainder rides along so the worker can tell what is still queued without
    re-reading the file mid-comparison.
    """
    lines = read_text(project.next).splitlines(keepends=True)
    starts = [i for i, ln in enumerate(lines) if ln.rstrip(_CRLF) == TASK_DELIM]
    out: list[tuple[str, str]] = []
    for pos, start in enumerate(starts):
        end = starts[pos + 1] if pos + 1 < len(starts) else len(lines)
        section = "".join(lines[start:end]).strip(_CRLF)
        remainder = "".join(lines[end:]).strip(_CRLF)
        out.append((section, remainder))
    return out


def has_work(project: Project) -> bool:
    return bool(tasks(project))


def first_task_section(text: str) -> str:
    """The FIRST `## TASK` section in a reply, or "" when it carries none.

    Used by the planner: it is asked for exactly one task, so anything after a
    second delimiter is discarded — a rambling planner cannot queue several jobs.
    """
    lines = (text or "").splitlines()
    starts = [i for i, ln in enumerate(lines) if ln.rstrip(_CRLF) == TASK_DELIM]
    if not starts:
        return ""
    end = starts[1] if len(starts) > 1 else len(lines)
    return "\n".join(lines[starts[0]:end]).strip()


def task_label(task_text: str, limit: int = 80) -> str:
    """First meaningful line of a task section, for history headings."""
    for line in task_text.splitlines():
        line = line.strip()
        if line and line != TASK_DELIM and not line.lower().startswith("repeat:"):
            return line[:limit]
    return "task"


# ---------------------------------------------------------------- editing the queue

def drop_ran_task(project: Project, task_text: str) -> bool:
    """Remove exactly the section that just ran, from the CURRENT next.md.

    The queue is re-read here rather than writing back a snapshot taken before
    the call: the operator (or a UI) can append a task while one is running, and
    a snapshot write would silently discard it. Anything added meanwhile is kept.

    If the section is no longer there — removed, or the queue was cleared
    mid-run — the file is left exactly as the operator left it.
    """
    lines = read_text(project.next).splitlines(keepends=True)
    starts = [i for i, ln in enumerate(lines) if ln.rstrip(_CRLF) == TASK_DELIM]
    target = None
    for pos, start in enumerate(starts):
        end = starts[pos + 1] if pos + 1 < len(starts) else len(lines)
        if "".join(lines[start:end]).strip(_CRLF) == task_text.strip(_CRLF):
            target = (start, end)
            break
    if target is None:
        log(f"{project.slug}: ran task is gone from next.md (removed mid-run); "
            "file left as-is")
        return False
    start, end = target
    rest = "".join(lines[:start] + lines[end:]).strip(_CRLF)
    atomic_write(project.next, rest + "\n" if rest else "")
    return True


def append_task(project: Project, text: str) -> None:
    """Add a task section to the END of the queue (the loop re-queue)."""
    existing = read_text(project.next).rstrip()
    section = text if text.startswith(TASK_DELIM) else (TASK_DELIM + "\n" + text)
    atomic_write(project.next, (existing + "\n\n" if existing else "") + section + "\n")


# ---------------------------------------------------------------- REPEAT

def repeat_directive(task_text: str) -> str:
    """The value on the task's `REPEAT:` line, lower-cased, or "" when there is none."""
    match = REPEAT_RAW_RE.search(task_text)
    return match.group(1).strip().lower() if match else ""


def repeat_endless(task_text: str) -> bool:
    return repeat_directive(task_text) in ENDLESS_VALUES


def repeat_ignored(task_text: str) -> str:
    """A REPEAT value we cannot act on. Silence would look like 'it just ran once'."""
    raw = repeat_directive(task_text)
    if raw and raw not in ENDLESS_VALUES and not raw.isdigit():
        return raw
    return ""


def repeat_total(task_text: str) -> int:
    """How many times a task is meant to run, from its own `REPEAT: N` line."""
    match = REPEAT_RE.search(task_text)
    if not match:
        return 1
    try:
        return max(1, int(match.group(1)))
    except (TypeError, ValueError):
        return 1


def repeat_next_text(task_text: str, left: int) -> str:
    """The same task, with its `REPEAT:` line set to `left` runs remaining."""
    return REPEAT_RE.sub(f"REPEAT: {left}", task_text, count=1)


def loop_ceiling(project: Project) -> int:
    try:
        return int(project.cfg.get("loop_max_runs", 1000) or 1000)
    except (TypeError, ValueError):
        return 1000


def requeue_loop(project: Project, task_text: str, removed: bool,
                 runs_done: int = 0) -> str:
    """Put a repeating task back at the END of the queue, count decremented.

    Returns the status note ("" when this task is not a loop, or the loop is
    spent). Nothing is re-queued when the count is used up, when the ceiling is
    reached, or when the operator removed the task while it ran.
    """
    total = repeat_total(task_text)
    endless = repeat_endless(task_text)
    if total <= 1 and not endless:
        return ""
    if not removed:
        log(f"{project.slug}: loop not re-queued (the task was removed mid-run)")
        return ""
    if endless:
        # Endless: the text goes back EXACTLY as it was, so nothing counts down.
        # Brakes: remove, clear queue, pause, and the stall guard.
        append_task(project, task_text)
        note = f"endless loop: {runs_done} run(s) done"
        log(f"{project.slug}: loop - re-queued at the end of next.md; {note}")
        return note
    ceiling = loop_ceiling(project)
    left = min(total, ceiling)
    if total > ceiling:
        log(f"{project.slug}: REPEAT {total} clamped to loop_max_runs {ceiling}")
    if left <= 1:
        return ""
    append_task(project, repeat_next_text(task_text, left - 1))
    note = f"loop: {left - 1} run(s) left"
    log(f"{project.slug}: loop - re-queued at the end of next.md; {note}")
    return note


# ---------------------------------------------------------------- seed migration

def migrate_seed(project: Project) -> None:
    """One-time: a `seed.md` becomes the first queued task, then is retired.

    Never clobbers a live queue. The task is left queued on failure (seed.done is
    only written after next.md holds the task), so a crash mid-migration simply
    retries next tick.
    """
    if not project.seed.exists():
        return
    seed_text = read_text(project.seed).strip()
    if not seed_text:
        project.seed.rename(project.seed_done)
        return
    if has_work(project):
        return
    atomic_write(project.next, f"{TASK_DELIM}\n\n{seed_text}\n")
    project.seed.rename(project.seed_done)
    log(f"{project.slug}: seed.md migrated into next.md as first task")
