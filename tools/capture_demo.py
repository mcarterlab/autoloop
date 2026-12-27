#!/usr/bin/env python3
"""Record a real run into `demo/capture.json` — the data the demo page is built from.

The page must not invent anything, so it does not: this script drives the actual
engine over a copy of a shipped example, one task at a time, and writes down what
happened — every line the loop printed, the project's files after each attempt, and
the request body the model would have received. `tools/build_demo.py` turns that
record into `docs/index.html` and refuses to render anything the record lacks.

The loop is driven in-process, through the same `Loop.run_task` the engine's own
runner calls. That matters for `examples/ceiling`: the attempt counter is the loop's,
so the cap can be reached here — one process per attempt would reset it and the
example would never block.

No model, no network: the example's own scripted reply is served by `autoloop.mock`
from an in-process endpoint, exactly as the README's quick start does.

    python tools/capture_demo.py                 # write demo/capture.json
    python tools/capture_demo.py --out demo/x.json
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from autoloop import watcher                      # noqa: E402
from autoloop.config import Project               # noqa: E402
from autoloop.mock import serve                   # noqa: E402
from autoloop.queue import tasks                  # noqa: E402

# One chapter per example. `attempts` is the ceiling on how many tasks the recorder
# will take; a chapter ends early when the queue empties or the project blocks.
CHAPTERS = [
    {
        "slug": "feedback",
        "title": "A refusal that reaches the next attempt",
        "blurb": "The gate refuses attempt one. Its own sentence rides into attempt two, "
                 "which is the only reason the second attempt passes.",
        "attempts": 4,
    },
    {
        "slug": "succeed",
        "title": "The plain pass",
        "blurb": "One task, one artifact, a gate that accepts it, and the loop stopping.",
        "attempts": 3,
    },
    {
        "slug": "ceiling",
        "title": "The unit that cannot pass",
        "blurb": "Three refusals in a row and the ceiling stops the night: BLOCKED.md, "
                 "the task still queued, the loop moving on.",
        "attempts": 5,
    },
]

# What a snapshot carries: the files a reader can see change. history.md is left out —
# its contents are already the printed lines.
SNAPSHOT_FILES = ["next.md", "state.md", "BLOCKED.md", "artifacts/VERIFY.md"]
SNAPSHOT_GLOBS = ["artifacts/*"]


def load_example_reply(slug: str):
    """The example's own reply, plus a note of every request body the loop sends."""
    path = REPO / "examples" / slug / "mock.py"
    spec = importlib.util.spec_from_file_location(f"example_mock_{slug}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    seen: list = []

    def reply(body):
        seen.append(body)
        fn = getattr(module, "reply", None)   # an example may answer with a callable...
        if callable(fn):
            return fn(body)
        return getattr(module, "REPLY", "")   # ...or with a fixed string
    return reply, seen


def snapshot(project_dir: Path) -> dict:
    files = {}
    for name in SNAPSHOT_FILES:
        path = project_dir / name
        if path.is_file():
            files[name] = path.read_text(encoding="utf-8")
    for pattern in SNAPSHOT_GLOBS:
        for path in sorted(project_dir.glob(pattern)):
            if path.is_file() and path.suffix in {".txt", ".html", ".md", ".json"}:
                files[path.relative_to(project_dir).as_posix()] = path.read_text(encoding="utf-8")
    return files


def normalise(line: str, project_dir: Path, shown_as: str) -> str:
    """The record must carry no host paths: the scratch dir is rewritten to the example."""
    raw = str(project_dir)
    for variant in {raw, raw.replace("\\", "/"), raw.replace("/", "\\")}:
        line = line.replace(variant, shown_as)
    return line


def status_of(lines: list, project_dir: Path) -> str:
    if (project_dir / "BLOCKED.md").exists():
        return "blocked"
    if any("GATE exit 0" in ln for ln in lines):
        return "passed"
    if any("GATE exit 1" in ln or "gate REFUSED" in ln for ln in lines):
        return "refused"
    if any("task(s) run" in ln for ln in lines):
        return "idle"
    return "error"


def record(chapter: dict, tmp: Path) -> dict:
    slug = chapter["slug"]
    project_dir = tmp / slug
    shutil.copytree(REPO / "examples" / slug, project_dir)
    for junk in ["artifacts", "history.md", "BLOCKED.md"]:
        target = project_dir / junk
        if target.is_dir():
            shutil.rmtree(target)
        elif target.is_file():
            target.unlink()

    reply, seen = load_example_reply(slug)
    stub = serve(reply)
    try:
        loop = watcher.Loop([project_dir], endpoint=stub.base_url)
        project = loop.projects()[0]      # the loop's own view: endpoint applied
        steps = [{
            "label": "before the run",
            "status": "idle",
            "lines": [],
            "files": snapshot(project_dir),
            "prompt": None,
        }]
        for n in range(1, int(chapter["attempts"]) + 1):
            before = len(seen)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                loop.run_task(project)
            lines = [normalise(ln.rstrip("\r"), project_dir, f"examples/{slug}")
                     for ln in buf.getvalue().splitlines() if ln.strip()]
            steps.append({
                "label": f"task {n}",
                "status": status_of(lines, project_dir),
                "lines": lines,
                "files": snapshot(project_dir),
                "prompt": seen[-1] if len(seen) > before else None,
            })
            if steps[-1]["status"] == "blocked" or not tasks(project):
                break
    finally:
        stub.stop()

    return {
        "slug": slug,
        "title": chapter["title"],
        "blurb": chapter["blurb"],
        "root": f"examples/{slug}",
        "steps": steps,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(REPO / "demo" / "capture.json"))
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="autoloop-capture-"))
    try:
        chapters = [record(ch, tmp) for ch in CHAPTERS]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    data = {
        "note": "Recorded by tools/capture_demo.py from a real run of the shipped "
                "examples against the in-process mock endpoint: no model, no network.",
        "chapters": chapters,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n",
                   encoding="utf-8", newline="\n")
    n = sum(len(c["steps"]) - 1 for c in chapters)
    print(f"captured {len(chapters)} chapters, {n} tasks -> {out}")
    for c in chapters:
        print(f"  {c['slug']}: {[s['status'] for s in c['steps']]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
