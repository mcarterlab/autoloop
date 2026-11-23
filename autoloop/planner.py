"""P11 — the planner: a BOUNDED self-prompt.

A project can feed itself. With `planner: true`, when a run empties the queue the
loop makes one extra model call that WRITES the next task and queues it — no
operator authoring every step. The bound is the whole point:

  * **The plan file is mandatory.** The planner reads only an operator-owned
    `planner_plan` file (default `artifacts/PLAN.md`) and may choose ONLY its next
    unfinished item. No plan file -> no planning; the queue stays empty and a line
    says why. A brief with no outside signal drifts into writing about itself
    (measured: 196 files, zero that shipped), so the outside signal is not optional.
  * **One task per empty queue.** A reply is asked for exactly one `## TASK`
    section; anything after a second delimiter is discarded, so a rambling planner
    cannot queue several jobs from one call.
  * **Three refusals**: no task at all, a task shorter than `planner_min_chars`
    (the blank/echo guard), or a task identical to the one just run.

The planner never judges work and never invents goals — it turns the operator's
plan, plus the gate's last verdict when there is one, into the next task text. It
runs at the TAIL of a task (while the caller still holds the slot) so a
self-prompting project never re-acquires the model just to plan. Off by default.
"""
from __future__ import annotations

from pathlib import Path

from .config import Project
from .model import chat
from .queue import append_task, first_task_section, has_work, task_label
from .util import log, now_iso, read_text

PLANNER_PROMPT = (
    "You are the PLANNER of a build loop that works ONE task at a time. A unit just "
    "finished and the queue is now empty. Your ONLY job is to write the NEXT task.\n"
    "RULES:\n"
    "- The PLAN below is the ONLY source of what to do. Choose its next unfinished item. "
    "NEVER invent work outside the plan.\n"
    "- If the LAST GATE VERDICT is REFUSED, the next task is to FIX exactly what it lists, "
    "for the SAME unit — do not move on until that unit passes.\n"
    "- The worker sees ONLY the task text, the project state and the plan; it does not see "
    "this exchange. Make the task self-contained: name the ONE unit and what 'done' means "
    "for it.\n"
    "- FORCE A BLOCK. The task you write MUST require the worker to do the work in ONE reply: "
    "state that its reply must contain exactly ONE `## ARTIFACT` block, that the block comes "
    "FIRST, and that the reply ends with TASK_COMPLETE. A task that lets the worker "
    "investigate instead of committing produces empty replies and the run fails.\n"
    "- Output EXACTLY ONE `## TASK` section and nothing else. No preamble, no commentary, "
    "no second task. Never restate the plan."
)


def plan_path(project: Project) -> Path | None:
    """The operator's plan file, or None when the project names none."""
    rel = str(project.cfg.get("planner_plan") or "").strip()
    return (project.dir / rel) if rel else None


def plan_next(project: Project, verdict: str = "", last_task: str = "") -> str:
    """Ask the model for the next task, or "" when it may not / does not write one.

    `verdict` is the gate's last refusal (the caller reads it — this module never
    guesses at the watcher's file layout); `last_task` is the task just run, so a
    planner that simply repeats it is refused.
    """
    path = plan_path(project)
    rel = str(project.cfg.get("planner_plan") or "unset")
    if path is None or not path.is_file():
        log(f"{project.slug}: planner ON but no plan file ({rel}) — queue left empty")
        return ""

    messages = [
        {"role": "system",
         "content": str(project.cfg.get("planner_prompt") or PLANNER_PROMPT)},
        {"role": "system",
         "content": "PROJECT STATE\n" + read_text(project.state)[:6000]},
        {"role": "system",
         "content": f"THE PLAN ({rel}) - the only source of what to do\n"
                    + read_text(path)[:8000]},
    ]
    verdict_text = (verdict or "").strip()
    if verdict_text:
        messages.append({"role": "system",
                         "content": "LAST GATE VERDICT\n" + verdict_text[:2500]})
    messages.append({"role": "user",
                     "content": "Write the next task now: one `## TASK` section, nothing else."})

    try:
        text, _meta = chat(project, messages)
    except Exception as exc:
        log(f"{project.slug}: planner call failed: {exc}")
        return ""

    task = first_task_section(text)
    floor = int(project.cfg.get("planner_min_chars") or 0)
    if len(task.strip()) < floor:
        log(f"{project.slug}: planner produced no usable task ({len(task.strip())} chars) "
            f"— queue left empty")
        return ""
    if last_task.strip() and task.strip() == last_task.strip():
        log(f"{project.slug}: planner repeated the last task verbatim — refused")
        return ""
    _record(project, f"### {now_iso()} · {project.slug} · PLANNER wrote the next task", task)
    log(f"{project.slug}: planner wrote the next task — {task_label(task)}")
    return task


def maybe_plan(project: Project, verdict: str = "", last_task: str = "") -> str:
    """Top an EMPTY queue up with ONE planner-written task. "" when it does not.

    Silent unless `planner` is on, the project is not paused or stopped, and the
    queue is empty. The task it returns is also queued here, so the caller only has
    to ask whether anything came back.
    """
    if not project.cfg.get("planner") or project.paused() or project.stop_requested():
        return ""
    if has_work(project):
        return ""
    task = plan_next(project, verdict=verdict, last_task=last_task)
    if task:
        append_task(project, task)
    return task


def _record(project: Project, header: str, body: str) -> None:
    """Append a `###` line to history.md.

    A `###` header, never `##`: the loop counts its own runs by `\\n## 20` and its
    failures by the literal FAILURE, and a planning step is neither a run nor a
    failure.
    """
    with open(project.history, "a", encoding="utf-8") as fh:
        fh.write(f"\n{header}\n\n{body.strip()}\n")
