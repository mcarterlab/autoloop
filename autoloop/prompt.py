"""P4 — what a run is fed.

A run sees `system_prompt` + `state.md` + the task text, and nothing else — the
loop does not read the folder for the model. `context_files:` is the one
deliberate exception: globs resolved relative to the project dir, read off disk
and injected as an extra system message, under a hard character budget. A project
that names no context files builds exactly the message list it built before.
"""
from __future__ import annotations

import glob
import os
from pathlib import Path

from .config import Project
from .util import log, read_text

CONTEXT_HEADER = "## CONTEXT FILES (read from disk for this run)"


def build_context_block(project: Project) -> tuple[str, dict] | None:
    """Assemble the optional context block injected before the task.

    Every match inside `allowed_dirs` is read and concatenated under
    `context_max_chars`. Returns `(text, meta)`, or None when the project has no
    `context_files:` key or nothing was collected.

    The budget is ENFORCED AND LOGGED: what went in, how many chars it took, and
    what was dropped (over budget, outside allowed_dirs, or a glob matching
    nothing).
    """
    patterns = project.cfg.get("context_files") or []
    if not isinstance(patterns, list) or not patterns:
        return None
    budget = int(project.cfg.get("context_max_chars") or 0)
    if budget <= 0:
        log(f"{project.slug}: context_files: context_max_chars is {budget} - nothing injected")
        return None

    meta = {"budget": budget, "chars": 0, "included": [],
            "truncated": [], "skipped": []}
    parts = [CONTEXT_HEADER + "\n"]
    used = len(parts[0])

    for raw in patterns:
        pattern = str(raw)
        if Path(pattern).is_absolute():
            meta["skipped"].append(pattern)
            log(f"{project.slug}: context_files: {pattern!r} IGNORED - "
                f"patterns are relative to the project dir")
            continue
        # Path.glob silently returns nothing for a pattern containing '..', so the
        # pattern is resolved lexically first and matched with the glob module.
        resolved = os.path.normpath(str(project.dir / pattern))
        matches = sorted(Path(p) for p in glob.glob(resolved, recursive=True)
                         if Path(p).is_file())
        if not matches:
            log(f"{project.slug}: context_files: {pattern!r} matched nothing (no-op)")
            continue
        for path in matches:
            rel = Path(os.path.relpath(path, project.dir)).as_posix()
            if not project.path_allowed(path):
                meta["skipped"].append(rel)
                log(f"{project.slug}: context_files: REJECTED {rel!r}: outside allowed_dirs")
                continue
            text = read_text(path).rstrip("\n")
            if not text.strip():
                log(f"{project.slug}: context_files: {rel!r} is empty (skipped)")
                continue
            chunk = f"## FILE {rel}\n{text}\n"
            remaining = budget - used
            if remaining <= 0:
                meta["truncated"].append(rel)
                log(f"{project.slug}: context_files: budget {budget} chars already spent - "
                    f"DROPPED {rel!r} ({len(chunk)} chars)")
                continue
            if len(chunk) > remaining:
                meta["truncated"].append(rel)
                parts.append(chunk[:remaining])
                used += remaining
                log(f"{project.slug}: context_files: {rel!r} TRUNCATED to {remaining} "
                    f"of {len(chunk)} chars (budget {budget})")
                continue
            parts.append(chunk)
            used += len(chunk)
            meta["included"].append(rel)

    meta["chars"] = used
    if not meta["included"] and not meta["truncated"]:
        log(f"{project.slug}: context_files: nothing collected from "
            f"{len(patterns)} pattern(s) - no block injected")
        return None
    dropped = meta["skipped"] + meta["truncated"]
    log(f"{project.slug}: context_files: {len(meta['included'])} file(s), {used}/{budget} chars"
        f"{'; dropped=' + repr(dropped) if dropped else ''}")
    return "".join(parts), meta


def build_messages(project: Project, state_text: str, task_text: str) -> list[dict]:
    """The message list for one run: system prompt, state, optional context, task."""
    messages = [
        {"role": "system", "content": str(project.cfg["system_prompt"])},
        {"role": "system", "content": state_text},
    ]
    context = build_context_block(project)
    if context:
        messages.append({"role": "system", "content": context[0]})
    messages.append({"role": "user", "content": task_text})
    return messages
