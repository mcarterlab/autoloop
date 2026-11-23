"""P12 — nested loops: a parent project driving a CHILD loop, inline and bounded.

Rung 3 of "how much happens inside one run". Rung 1 is up to `run_max_steps`
model calls inside one run; rung 2 is a whole agent per run, whose own loop is
INVISIBLE to the files and dies with the process. Rung 3 is this: the inner loop
is a real project with its own folder and files (`next.md`, `state.md`,
`history.md`, gate), so it RESUMES, is inspectable, and can be handed back to.
The files carry it — which is the whole point of this design.

A parent drives a child **inline**: it holds the one model slot and calls the
child's `run_task` repeatedly, then reads the child's result. No new dispatch
state, no lock changes — the parent already holds the slot, and the child is
never enqueued.

The two sides are the OPERATOR's, not the loop's:

  * **The child exists because the operator scaffolded it.** Its exact,
    load-bearing config (model route, allowlist, `allowed_dirs`, gate) is owned by
    the operator. Letting a run write a sibling project's config would need a
    widened `allowed_dirs` — a hard rule this repo does not bend.
  * **The parent says WHEN, in its own queue.** A task carrying a line

        SUBLOOP: <child-slug>

    drives that child once, after the task passes its own gate. The loop picks
    WHEN; the operator picked WHAT equipment.

Guards, all non-negotiable:

  * **A child must be PAUSED** (`control.json {"paused": true}`). The main loop
    dispatches every project it scans, so an unpaused child would run there AND
    inline under its parent — two actors on one folder. This module REFUSES an
    unpaused child rather than race it.
  * **A `--max-runs` ceiling** (default 3): a child that cannot pass its own gate
    STOPS rather than hanging the parent.
  * **The child's own gate is its accept**; the parent's gate is separate and
    still judges the parent's artifact. A child that fails is SURFACED — its
    verdict is written to the parent's `VERIFY.md` so it rides into the parent's
    next attempt (P8) — never silently consumed.

    python -m autoloop.subloop <child-slug> --projects projects [--max-runs 3]
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .attempts import blocked
from .config import Project
from .queue import has_work, tasks
from .util import log, read_text

# `SUBLOOP:` is parsed exactly like `REPEAT:` — a literal, case-insensitive
# directive on its own line inside a task section. Only the FIRST one counts: one
# child per task (finish one unit first), matching the source's "started with ONE".
SUBLOOP_RE = re.compile(r"^[ \t]*subloop:[ \t]*([^\s#]+)", re.IGNORECASE | re.MULTILINE)

DEFAULT_MAX_RUNS = 3
VERIFY_NAME = "VERIFY.md"


class Refused(Exception):
    """The child must not be driven: it is unknown, or not paused."""


@dataclass
class SubloopResult:
    """What one child drive produced, in the shape the parent records."""

    slug: str
    runs: int
    gate: str                       # PASS | REFUSED | none
    queued_left: int
    artifacts: list = field(default_factory=list)
    verify: str = ""                # the child's VERIFY.md head, when it has one

    @property
    def summary(self) -> str:
        """The one-line, bounded result — the thing the parent carries."""
        return (f"SUBLOOP {self.slug}: runs={self.runs} gate={self.gate} "
                f"queued_left={self.queued_left}")

    @property
    def header(self) -> str:
        return self.summary

    def body(self) -> str:
        """The summary plus the child's artifact list and (when present) its fix list."""
        lines = [self.summary]
        lines.append("artifacts: " + (", ".join(self.artifacts) if self.artifacts else "(none)"))
        if self.verify:
            lines.append("")
            lines.append(f"--- child {VERIFY_NAME} ---")
            lines.append(self.verify)
        return "\n".join(lines)


# ---------------------------------------------------------------- parsing

def child_slug(task_text: str) -> str:
    """The child slug on a task's `SUBLOOP:` line, or "" when it carries none."""
    match = SUBLOOP_RE.search(task_text or "")
    return match.group(1).strip() if match else ""


# ---------------------------------------------------------------- the child

def resolve_child(parent: Project | None, slug: str, roots: list) -> Path | None:
    """The child project directory for `slug`, or None.

    Searched parent-first — a child nested under its parent
    (`<parent>/<slug>`) — then as a sibling under each scan root
    (`<root>/<slug>`). A directory only counts when it holds a `config.yaml`.
    """
    candidates: list[Path] = []
    if parent is not None:
        candidates.append(parent.dir / slug)
    candidates += [Path(r) / slug for r in roots]
    for candidate in candidates:
        if (candidate / "config.yaml").exists():
            return candidate
    return None


def verdict_of(child: Project) -> str:
    """The child's OWN verdict, from its history, not from a file it may not have.

    The loop writes `### <ts> · <slug> · GATE PASS` (or `GATE REFUSED`) for ANY
    `gate_command`, so this works whatever the child's gate is. A child with no
    gate was never judged: `none`.
    """
    lines = [ln for ln in read_text(child.history).splitlines() if "· GATE " in ln]
    if not lines:
        return "none"
    last = lines[-1]
    if "GATE PASS" in last:
        return "PASS"
    if "GATE REFUSED" in last:
        return "REFUSED"
    return "none"


def artifacts_of(child: Project, limit: int = 20) -> list:
    """The child's artifacts, relative to `artifacts/`, bounded and dot-file-free."""
    if not child.artifacts.is_dir():
        return []
    out = sorted(p.relative_to(child.artifacts).as_posix()
                 for p in child.artifacts.rglob("*")
                 if p.is_file() and not p.name.startswith("."))
    return out[:limit]


def _verify_head(child: Project, limit: int = 1200) -> str:
    path = child.artifacts / VERIFY_NAME
    return read_text(path)[:limit].strip() if path.is_file() else ""


def run_child(child: Project, loop, max_runs: int = DEFAULT_MAX_RUNS,
              *, allow_unpaused: bool = False) -> int:
    """Drive the child's `run_task` inline until its queue drains, the cap bites,
    or it blocks. Returns the number of runs it did.

    Raises `Refused` — before running anything — when the child is not paused (a
    live worker would race it) unless `allow_unpaused` is set.
    """
    if not child.paused() and not allow_unpaused:
        raise Refused(
            f"child {child.slug!r} is not paused — the main loop would run it too; "
            "set control.json {\"paused\": true}. A child is driven only by its parent.")
    if loop.endpoint:
        # the child inherits the parent's endpoint, so one mock (or one live server)
        # reaches both without a second configuration
        child.cfg = {**child.cfg, "endpoint": loop.endpoint}
    if blocked(child):
        log(f"{child.slug}: BLOCKED — subloop skipped")
        return 0
    ran = 0
    for _ in range(max(0, int(max_runs))):
        if blocked(child) or not has_work(child):
            break
        loop.run_task(child)
        ran += 1
    return ran


def drive(parent: Project, slug: str, loop, roots: list,
          max_runs: int = DEFAULT_MAX_RUNS, *, allow_unpaused: bool = False) -> SubloopResult:
    """Resolve, guard, drive and summarise one child. Raises `Refused` on a guard.

    `loop` is a `watcher.Loop`; the child inherits the parent's `endpoint` so a
    mock (or a live server) reaches both without a second configuration.
    """
    child_dir = resolve_child(parent, slug, roots)
    if child_dir is None:
        raise Refused(f"no child project {slug!r} (looked under {parent.dir} and {roots})")
    child = Project(child_dir)
    ran = run_child(child, loop, max_runs, allow_unpaused=allow_unpaused)
    result = SubloopResult(slug=child.slug, runs=ran, gate=verdict_of(child),
                           queued_left=len(tasks(child)),
                           artifacts=artifacts_of(child), verify=_verify_head(child))
    log(f"{result.summary}")
    return result


# ---------------------------------------------------------------- the CLI

def main(argv: list[str] | None = None) -> int:
    """Drive a child loop inline and report it. Exit 0 only on a PASSING gate.

    Exit 2 is a refusal (unknown or unpaused child) — the parent's caller sees it
    as a refusal, never as a swallowed failure. Exit 1 is "ran, but the child did
    not end on a passing gate".
    """
    ap = argparse.ArgumentParser(description="Drive a child loop inline (rung 3).")
    ap.add_argument("slug")
    ap.add_argument("--projects", default="projects",
                    help="the root whose children are projects (default ./projects)")
    ap.add_argument("--parent", default=None,
                    help="the parent project directory (a child may live under it)")
    ap.add_argument("--max-runs", type=int, default=DEFAULT_MAX_RUNS,
                    help="ceiling on child runs; a child that cannot pass STOPS (default 3)")
    ap.add_argument("--mock", default=None,
                    help="serve a scripted reply from an in-process stub endpoint")
    ap.add_argument("--allow-unpaused", action="store_true",
                    help="drive an unpaused child anyway (NOT for a live worker: it will race)")
    args = ap.parse_args(argv)

    from .watcher import Loop

    parent = Project(Path(args.parent)) if args.parent else None
    roots = [Path(args.projects)]

    mock = None
    endpoint = None
    if args.mock:
        from .mock import load_reply, serve
        mock = serve(load_reply(args.mock))
        endpoint = mock.base_url
        log(f"mock endpoint at {endpoint} ({args.mock})")

    loop = Loop([], endpoint=endpoint)
    try:
        result = drive(parent if parent is not None else Project(roots[0]),
                       args.slug, loop, roots, max_runs=args.max_runs,
                       allow_unpaused=args.allow_unpaused)
    except Refused as exc:
        print(f"SUBLOOP REFUSED: {exc}")
        return 2
    finally:
        if mock:
            mock.stop()

    print(result.body())
    return 0 if result.gate == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
