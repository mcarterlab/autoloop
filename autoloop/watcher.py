"""P10 — the resident loop: P1..P9 wired into one runnable process.

    python -m autoloop.watcher --root examples/succeed --mock examples/succeed/mock.py
    python -m autoloop.watcher --projects projects

A *project* is a directory with a `config.yaml` (P1) whose `next.md` holds
`## TASK` sections (P2). Each tick the loop takes the top task, builds the
messages (P4), calls the model with the failure-feedback retry (P8), writes the
artifacts (P5), runs the project's verifier and its gate (P6, P7) — and advances
only when the gate passes. A unit that keeps failing is BLOCKED and the loop
stops at the attempt cap (P9).

State is files: `next.md` is the queue, `state.md` is the memory fed back to the
model, `history.md` is the append-only output, `artifacts/` is what a run wrote.
No database, no daemon-required transport.

A planner-enabled project (`planner: true`, P11) that empties its queue writes its
own next task from an operator-owned plan file. A task carrying `SUBLOOP: <slug>`
(P12) drives that child project's loop inline once the task passes its own gate.

Out of scope for this walkthrough (documented, not built): the dashboard, the
agent transport, model escalation, and the sieve.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import feedback, planner, subloop
from .artifacts import extract_artifacts, write_artifacts
from .attempts import Attempts, block, blocked, cap_of
from .config import Project
from .gate import gate, verify
from .model import chat
from .prompt import build_messages
from .queue import drop_ran_task, migrate_seed, requeue_loop, task_label, tasks
from .util import atomic_write, log, now_iso, read_text

# The gate's measured verdict lives here between a refusal and the next attempt.
VERDICT_NAME = "VERIFY.md"


def verdict_path(project: Project) -> Path:
    return project.artifacts / VERDICT_NAME


def read_verdict(project: Project) -> str:
    """The previous attempt's verdict, or "" — the thing P8 carries forward."""
    return read_text(verdict_path(project))


def write_verdict(project: Project, text: str) -> None:
    atomic_write(verdict_path(project), (text or "").strip() + "\n")


def clear_verdict(project: Project) -> None:
    try:
        verdict_path(project).unlink()
    except FileNotFoundError:
        pass


def append_history(project: Project, header: str, body: str) -> None:
    with open(project.history, "a", encoding="utf-8") as fh:
        fh.write(f"\n{header}\n\n{body.strip()}\n")


def count_history(project: Project) -> tuple[int, int]:
    """(successful runs, failures). `### ` headers are checks, never runs."""
    hist = read_text(project.history)
    runs = hist.count("\n## 20")
    fails = hist.count("FAILURE")
    return max(0, runs - fails), fails


class Loop:
    """Drives every project it is handed, one task at a time, until each queue drains."""

    def __init__(self, roots: list, endpoint: str | None = None, max_tasks: int = 0):
        self.roots = [Path(r) for r in roots]
        self.endpoint = endpoint
        self.max_tasks = max_tasks
        self.attempts: dict[str, Attempts] = {}
        self.last_task: dict[str, str] = {}   # P11: the task just run, per project

    def projects(self) -> list[Project]:
        dirs: list[Path] = []
        for root in self.roots:
            if (root / "config.yaml").exists():
                dirs.append(root)                       # a project dir itself
            elif root.is_dir():
                dirs += [d for d in sorted(root.iterdir())
                         if d.is_dir() and (d / "config.yaml").exists()]
        out = []
        for d in dirs:
            project = Project(d)
            if self.endpoint:
                project.cfg = {**project.cfg, "endpoint": self.endpoint}
            out.append(project)
        return out

    def counter(self, project: Project) -> Attempts:
        return self.attempts.setdefault(project.slug, Attempts(cap_of(project)))

    def run(self) -> int:
        """Drain every queue. Returns the number of tasks run.

        A planner-enabled project that empties its queue is topped up with ONE
        planner-written task and drained again; that project's turn ends the moment
        the planner writes nothing — no plan file, a refused reply, or the task just
        run — so an empty queue is never a silent idle spin.
        """
        done = 0
        for project in self.projects():
            if blocked(project):
                log(f"{project.slug}: BLOCKED ({project.dir / 'BLOCKED.md'}) — skipped")
                continue
            if project.paused():
                # A paused project is the OPERATOR's: its queue must not advance.
                # (A child loop is paused for exactly this reason — it is driven by
                # its parent, never by the main scan. P12.)
                log(f"{project.slug}: paused — skipped")
                continue
            # One worker per project. The README tells the operator to schedule this
            # on a timer; a tick that fires while the previous run is still in a slow
            # model call is the normal way a file-based loop corrupts its own queue.
            # The lock is taken for the whole turn and refreshed by a heartbeat, so
            # "live" means live and "stale" means a dead process.
            with project.lock_held() as mine:
                if not mine:
                    log(f"{project.slug}: another worker holds watcher.lock — skipped")
                    continue
                # A `seed.md` is a one-time first task: it becomes next.md and retires
                # as seed.done. It ran in the queue module and its tests — and nothing
                # called it, so a fresh project seeded itself and sat there empty.
                migrate_seed(project)
                while True:
                    if blocked(project):
                        break
                    if tasks(project):
                        if self.max_tasks and done >= self.max_tasks:
                            return done
                        self.run_task(project)
                        done += 1
                        continue
                    if self.max_tasks and done >= self.max_tasks:
                        break
                    # The queue is empty: a planner-enabled project (P11) may write its
                    # own next task. No task back -> done planning.
                    if not planner.maybe_plan(project, verdict=read_verdict(project),
                                              last_task=self.last_task.get(project.slug, "")):
                        break
        return done

    def run_task(self, project: Project) -> bool:
        """Run the top task once. True on a passing gate, False when the unit failed."""
        queue = tasks(project)
        if not queue:
            return False
        task_text, _ = queue[0]
        label = task_label(task_text)
        state_text = read_text(project.state)
        verdict = read_verdict(project)          # P8: the previous attempt's verdict
        log(f"{project.slug}: running — {label}")

        try:
            model_text, written = self.attempt(project, state_text, task_text, verdict)
        except Exception as exc:                  # a failed model call is a failed attempt
            self.record_failure(project, task_text, str(exc))
            return False

        append_history(project, f"## {now_iso()} · {project.slug} · {label}", model_text)
        if written:
            log(f"{project.slug}: wrote {written}")
        apply_state_update(project, model_text)

        if written and project.cfg.get("verify_command"):
            log(f"{project.slug}: {verify(project)}")

        ok, gate_note = gate(project) if written else (True, "")
        if not ok:
            # Record the refusal as its own check line, the way a pass is recorded.
            # P12's subloop reads a child's verdict from exactly this line; a `###`
            # header is neither a run nor a failure (the loop counts those separately).
            append_history(project, f"### {now_iso()} · {project.slug} · GATE REFUSED",
                           gate_note or "refused")
            self.record_failure(project, task_text, "gate refused: " + gate_note)
            return False

        clear_verdict(project)
        removed = drop_ran_task(project, task_text)
        loop_note = requeue_loop(project, task_text, removed)
        self.counter(project).ok()
        self.last_task[project.slug] = task_text     # P11: the planner's repeat guard
        append_history(project, f"### {now_iso()} · {project.slug} · GATE PASS",
                       gate_note or "no gate")
        log(f"{project.slug}: done — {label}" + (f" ({loop_note})" if loop_note else ""))
        self.drive_subloop(project, task_text)       # P12: a `SUBLOOP:` task drives its child
        return True

    def drive_subloop(self, project: Project, task_text: str) -> str:
        """P12: a task carrying `SUBLOOP: <slug>` drives that child inline, once it passed.

        The child runs INLINE, holding the model slot the parent already holds — no
        enqueue, no new dispatch state. The child's own gate is its accept; the
        parent's gate has already judged the parent's artifact. A child that
        REFUSED is surfaced, never swallowed: its fix list is written to the
        parent's VERIFY.md so it rides into the parent's next attempt (P8).
        """
        slug = subloop.child_slug(task_text)
        if not slug:
            return ""
        try:
            result = subloop.drive(project, slug, self, roots=self.roots)
        except subloop.Refused as exc:
            append_history(project,
                           f"### {now_iso()} · {project.slug} · SUBLOOP {slug} REFUSED", str(exc))
            log(f"{project.slug}: SUBLOOP {slug} REFUSED — {exc}")
            return ""
        append_history(project, f"### {now_iso()} · {project.slug} · {result.header}", result.body())
        if result.gate == "REFUSED":
            write_verdict(project, result.body())    # the child's verdict rides forward (P8)
            log(f"{project.slug}: child {slug} REFUSED — its verdict rides into the next attempt")
        return result.summary

    def attempt(self, project: Project, state_text: str, task_text: str,
                verdict: str) -> tuple[str, list[str]]:
        """One reply, retried. A run only SUCCEEDS when it landed a file (P5).

        The retry is a NEW question: the model's own rejected reply rides back with
        the REJECT_NUDGE (P8), so a prose-only answer is answered differently instead
        of being re-asked until the attempts run out.
        """
        messages = build_messages(project, state_text, task_text)
        messages = feedback.with_feedback(messages, verdict)
        attempts = int(project.cfg["retries"]) + 1
        require_write = bool(project.cfg.get("require_write", True))
        last = "no response from model"
        for n in range(attempts):
            text, _meta = chat(project, messages)
            written = write_artifacts(project, extract_artifacts(text))
            if written:
                return text, written
            if not require_write and "TASK_COMPLETE" in text:
                return text, written
            last = ("no progress: the reply landed no artifact and applied no edit "
                    "(a prose-only reply is not a finished increment)")
            log(f"{project.slug}: {last} (attempt {n + 1}/{attempts})")
            append_history(project, f"### {now_iso()} · {project.slug} · REPLIED-WITHOUT-A-WRITE",
                           "nothing was written; the reply ended with:\n\n"
                           + feedback.no_write_tail(text))
            if n < attempts - 1:
                messages = messages + [{"role": "assistant", "content": text[-4000:]},
                                       {"role": "user", "content": feedback.REJECT_NUDGE}]
        raise RuntimeError(last)

    def record_failure(self, project: Project, task_text: str, reason: str) -> None:
        """A FAILURE leaves the unit queued; the cap counts them and blocks at the ceiling."""
        counter = self.counter(project)
        n = counter.fail()
        write_verdict(project, reason)            # so the next attempt is a different question
        append_history(project, f"## {now_iso()} · {project.slug} · FAILURE",
                       f"{reason} (attempt {n}/{counter.cap})\n\n{task_text.strip()[:2000]}")
        log(f"{project.slug}: FAILED (attempt {n}/{counter.cap}) — {reason}")
        if counter.spent():
            block(project, f"{n} attempt(s) failed in a row: {reason}")


def apply_state_update(project: Project, model_text: str) -> bool:
    """Fold a reply's `## STATE_UPDATE` block into `state.md`, the memory the next
    attempt is fed. Absent markers are a no-op — a reply that carries none leaves
    state exactly as it was."""
    start_mark, end_mark = "## STATE_UPDATE", "## END_STATE_UPDATE"
    if start_mark not in model_text or end_mark not in model_text:
        return False
    block = model_text[model_text.index(start_mark) + len(start_mark):
                       model_text.index(end_mark, model_text.index(start_mark))]
    block = block.strip()
    if not block:
        return False
    state_text = read_text(project.state).rstrip()
    sep = "\n\n" if state_text else ""
    atomic_write(project.state, f"{state_text}{sep}{start_mark}\n{block}\n{end_mark}\n")
    log(f"{project.slug}: state.md updated")
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run the autoloop over one or more projects.")
    ap.add_argument("--root", action="append", default=[],
                    help="a project directory (repeatable); default: scan ./projects")
    ap.add_argument("--projects", default=None,
                    help="a directory whose children are projects (default ./projects)")
    ap.add_argument("--mock", default=None,
                    help="serve a scripted reply (.py or .md) from an in-process stub endpoint")
    ap.add_argument("--max-tasks", type=int, default=0, help="stop after N tasks (0 = drain)")
    args = ap.parse_args(argv)

    roots = list(args.root)
    if args.projects:
        roots.append(args.projects)
    if not roots:
        roots = ["projects"]

    mock = None
    if args.mock:
        from .mock import load_reply, serve
        mock = serve(load_reply(args.mock))
        log(f"mock endpoint at {mock.base_url} ({args.mock})")

    loop = Loop(roots, endpoint=mock.base_url if mock else None, max_tasks=args.max_tasks)
    try:
        done = loop.run()
    finally:
        if mock:
            mock.stop()
    log(f"loop finished — {done} task(s) run")
    return 0


if __name__ == "__main__":
    sys.exit(main())
