"""P3 — the composer, and its refusal of a blank spec.

The loop cannot read a folder: a run sees only `system_prompt` + `state.md` + the
task text. So something has to turn a *work folder* into the next run's task — and
that is this module. It is fully deterministic: no model call, no network, stdlib
only. Same folder plus same cursor gives a byte-identical brief.

    input   <work-root>/<domain>/<slug>/   SPEC.md + SLICES.md + CURSOR.md
    output  <projects>/<slug>/next.md      ONE `## TASK` appended

**The cursor is the only truth.** "Done" is never counted from the artifacts
folder; it is read from `CURSOR.md`. The attempt ceiling lives there too: a slice
queued three times is marked `blocked` and refused on the fourth.

**The failure feeds back.** A byte-identical retry reproduces the same defect, so
the verifier's `VERIFY.md` for the previous attempt rides into the next brief as
`### FAILED LAST TIME`. No `VERIFY.md` means nothing to feed back.

**A blank required field is a refusal**, with the reason — never a guessed brief.
"""
from __future__ import annotations

import argparse
import glob
import re
import sys
from pathlib import Path

from .util import atomic_write, log, read_text

TASK_DELIM = "## TASK"
SLICE_RE = re.compile(r"^## SLICE[ \t]+(\d+)[ \t]*\r?$", re.MULTILINE)
MARKER_RE = re.compile(r"^<!--[ \t]*composer:([^:>\s]+):slice(\d+)[ \t]*-->[ \t]*$", re.MULTILINE)

ATTEMPT_CEILING = 3          # queues of the same slice before it is marked blocked
REQUIRED_FIELDS = ("goal", "done_when")


# ------------------------------------------------------------------ parsing

def find_work_dir(work_root: Path, slug: str, domain: str | None) -> Path | None:
    """The unique `<work_root>/<domain>/<slug>`; `domain` only disambiguates."""
    if domain:
        d = work_root / domain / slug
        return d if d.is_dir() else None
    hits = sorted(p for p in work_root.glob(f"*/{glob.escape(slug)}") if p.is_dir())
    return hits[0] if len(hits) == 1 else None


def parse_slices(text: str) -> list[dict]:
    """Slices in file order. Each: {n, goal, done_when, notes, contract, artifact, status}."""
    out: list[dict] = []
    marks = list(SLICE_RE.finditer(text))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        body = text[m.end():end]
        fields: dict[str, str] = {}
        key = None
        for line in body.splitlines():
            km = re.match(r"^([A-Za-z_]+):[ \t]*(.*)$", line)
            if km:
                key = km.group(1).lower()
                fields[key] = km.group(2).strip()
            elif key and line.strip():
                # A continuation line (a bulleted list under `contract:`, say).
                fields[key] = (fields[key] + "\n" + line.rstrip()).strip("\n")
        out.append({
            "n": int(m.group(1)),
            "goal": fields.get("goal", ""),
            "done_when": fields.get("done_when", ""),
            "notes": fields.get("notes", ""),
            "contract": fields.get("contract", ""),
            "artifact": fields.get("artifact", ""),
            "status": (fields.get("status", "") or "pending").lower(),
        })
    return out


def read_cursor(path: Path) -> dict:
    """{next_slice: int|None, attempts: int|None, raw: str}."""
    text = read_text(path)
    cur: dict = {"next_slice": None, "attempts": None, "raw": text}
    for line in text.splitlines():
        km = re.match(r"^([A-Za-z_]+):[ \t]*(.*)$", line)
        if not km:
            continue
        key, val = km.group(1).lower(), km.group(2).strip()
        if key == "next_slice" and val.isdigit():
            cur["next_slice"] = int(val)
        elif key == "attempts" and val.isdigit():
            cur["attempts"] = int(val)
    return cur


def write_cursor(path: Path, slug: str, next_slice: int | None, attempts: int,
                 status: str = "pending") -> None:
    ns = str(next_slice) if next_slice is not None else "-"
    atomic_write(path, (
        f"# CURSOR — {slug}\n"
        "\n"
        "# The only truth for what is next. The composer reads `next_slice`;\n"
        "# the verifier marks a slice `done` in SLICES.md and moves this number on.\n"
        f"# `attempts` counts queues of the CURRENT slice; at {ATTEMPT_CEILING} the\n"
        "# composer marks it blocked and refuses to re-queue it.\n"
        f"next_slice: {ns}\n"
        f"attempts: {attempts}\n"
        f"status: {status}\n"
    ))


def mark_blocked(slices_path: Path, text: str, n: int) -> None:
    """Flip slice `n`'s status line to `blocked` in place, keeping everything else."""
    marks = list(SLICE_RE.finditer(text))
    for i, m in enumerate(marks):
        if int(m.group(1)) != n:
            continue
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        body = text[m.end():end]
        new_body = re.sub(r"^status:[ \t]*.*$", "status: blocked", body,
                          count=1, flags=re.MULTILINE)
        if new_body == body:
            new_body = body.rstrip("\n") + "\nstatus: blocked\n"
        atomic_write(slices_path, text[:m.end()] + new_body + text[end:])
        return


# ------------------------------------------------------------------ the brief

BRIEF = """SLICE {n} — {slug}

### GOAL
{goal}

### DONE WHEN
{done_when}

### NOTES
{notes}
{contract}{failure}
### BUILD IT
Write this ONE slice, and nothing that belongs to a later slice. The SPEC and
SLICES.md ride in the CONTEXT FILES block — read them, do not restate them, and
do not widen the slice. Non-goals in the SPEC are binding.

Emit exactly one artifact, using these two marker lines LITERALLY — copy them
character for character:

## ARTIFACT {artifact}
<the whole file>
## END_ARTIFACT

### HARD RULES
- You have NO tools and NO file access. Everything you need is already in the
  CONTEXT FILES block above. NEVER emit `<tool_call>`, `<function=...>` or any
  other tool syntax: a reply that is a tool call writes NOTHING.
- The header is exactly `## ARTIFACT {artifact}` and the closing line is exactly
  `## END_ARTIFACT`. Any other header writes NOTHING.
- After the artifact, emit TASK_COMPLETE on its own line, then STOP. Emit the
  artifact ONCE: never a second `## ARTIFACT` block.
"""

EDITS_TAIL = """\
### BUILD IT
Do NOT re-emit the file. The CURRENT build is in the CONTEXT FILES block and this
is a small change to it, so output ONLY the edits — exactly this format:

## EDITS {artifact}
### EDIT 1
FIND:
<one or more COMPLETE lines copied VERBATIM from the current build>
REPLACE:
<those same lines, with the change made>
### EDIT 2
FIND:
...
REPLACE:
...
## END_EDITS

### HARD RULES
- You have NO tools and NO file access. Everything you need is already in the
  CONTEXT FILES block above. NEVER emit `<tool_call>` or any other tool syntax.
- ONE EDIT PER FIX in the fix list above. Every `FIND:` block must be a VERBATIM
  copy of CONSECUTIVE, COMPLETE lines that occur EXACTLY ONCE in the current
  build. A FIND that does not match, or matches twice, is a BROKEN edit and
  NOTHING from the reply is applied.
- `REPLACE:` replaces the whole FIND block, so it must carry EVERY line that is to
  remain, not only the new one.
- Do NOT emit `## ARTIFACT`. `## EDITS {artifact}` ... `## END_EDITS` is the ONLY
  block accepted for this task.
- After the edits, emit TASK_COMPLETE on its own line, then STOP.
"""

RETRY_AS_EDITS = True
BRIEF_HEAD = BRIEF.split("### BUILD IT")[0]
BRIEF_EDITS = BRIEF_HEAD + EDITS_TAIL
BRIEF_MARKER = "<!-- composer:{slug}:slice{n} -->"


def read_failure(work: Path, limit: int = 2500) -> str:
    """The verifier's verdict on the PREVIOUS attempt, from `<work>/VERIFY.md`.

    A byte-identical retry reproduces the same defect class, so the reason a slice
    failed rides into the next brief. The verifier writes VERIFY.md; this module
    only reads it, and its absence simply means there is nothing to feed back.
    """
    text = read_text(work / "VERIFY.md").strip()
    if not text:
        return ""
    if len(text) > limit:
        text = text[:limit].rstrip() + "\n[truncated - see VERIFY.md in the work root]"
    return text


def build_brief(slug: str, slices: list[dict], cursor: dict, failure: str = "",
                retry: bool = False) -> str:
    s = slices[cursor["slice_index"]]
    contract = s["contract"].strip()
    contract_block = (
        "\n### CONTRACT (later slices build on this — do not break it)\n"
        + contract + "\n"
    ) if contract else ""
    failure_block = (
        "\n### FAILED LAST TIME — the verifier RAN the previous attempt\n"
        "Measured, not an opinion. Fix these before anything else:\n"
        + failure + "\n"
    ) if failure else ""
    template = BRIEF_EDITS if (retry and RETRY_AS_EDITS) else BRIEF
    return (
        TASK_DELIM + "\n"
        + BRIEF_MARKER.format(slug=slug, n=s["n"]) + "\n"
        + template.format(
            n=s["n"], slug=slug.upper(),
            goal=s["goal"], done_when=s["done_when"],
            notes=s["notes"] or "(none)",
            artifact=s["artifact"] or "output.txt",
            contract=contract_block,
            failure=failure_block,
        )
    )


def queued_slice(text: str) -> int | None:
    """The slice number already queued (the marker), if present."""
    m = MARKER_RE.search(text or "")
    return int(m.group(2)) if m else None


# ------------------------------------------------------------------ driver

def compose(slug: str, work_root: Path, projects_dir: Path, domain: str | None,
            dry_run: bool) -> int:
    work = find_work_dir(work_root, slug, domain)
    if work is None:
        log(f"REFUSED: no work-root folder for slug {slug!r} under {work_root}")
        return 2
    spec_path, slices_path, cursor_path = work / "SPEC.md", work / "SLICES.md", work / "CURSOR.md"
    mailbox = projects_dir / slug
    if not (mailbox / "config.yaml").exists():
        log(f"REFUSED: no autoloop project at {mailbox} (config.yaml missing) — "
            f"the composer queues into an existing project, it does not invent one")
        return 2

    if not read_text(spec_path).strip():
        log(f"REFUSED: {spec_path} is missing or blank — the SPEC is required "
            f"(a brief is not written from a folder with no spec)")
        return 2

    slices_text = read_text(slices_path)
    if not slices_text.strip():
        log(f"no-op: {slices_path} is missing or blank — nothing to queue")
        return 0

    slices = parse_slices(slices_text)
    if not slices:
        log(f"no-op: {slices_path} carries no `## SLICE n` sections — nothing to queue")
        return 0

    cursor = read_cursor(cursor_path)
    if cursor["next_slice"] is None:
        log(f"REFUSED: {cursor_path} is missing or has no `next_slice:` line — the "
            f"cursor is the only truth for what is next; author it, do not guess")
        return 2
    attempts = cursor["attempts"] or 0

    by_n = {s["n"]: s for s in slices}
    n = cursor["next_slice"]
    if n not in by_n:
        log(f"REFUSED: cursor says next_slice {n} but SLICES.md has no slice {n}")
        return 2

    # Walk forward past slices already marked done. A blocked slice STOPS the
    # walk and is refused — never silently skipped over.
    order = [s["n"] for s in slices]
    target = None
    for num in order[order.index(n):]:
        status = by_n[num]["status"]
        if status == "done":
            continue
        if status == "blocked":
            log(f"REFUSED: slice {num} is BLOCKED in SLICES.md — not re-queued")
            return 2
        target = num
        break
    if target is None:
        log(f"no-op: every slice from {n} on is done — the list is exhausted")
        return 0

    s = by_n[target]
    for field in REQUIRED_FIELDS:
        if not s[field].strip():
            log(f"REFUSED: slice {target} has a blank `{field}:` field — a blank "
                f"required field is a refusal, never a guessed brief")
            return 2

    next_path = mailbox / "next.md"
    already = queued_slice(read_text(next_path))
    if already is not None:
        log(f"no-op: slice {already} is already queued at the head of {next_path} "
            f"(marker present) — not queued twice")
        return 0

    if attempts >= ATTEMPT_CEILING:
        mark_blocked(slices_path, slices_text, target)
        write_cursor(cursor_path, slug, target, attempts, status="blocked")
        log(f"REFUSED: slice {target} has been queued {attempts} times "
            f"(ceiling {ATTEMPT_CEILING}) — marked `blocked`, not re-queued")
        return 2

    cursor["slice_index"] = order.index(target)
    # Feedback belongs to a RETRY, never a fresh slice: attempts 0 means the slice
    # has not been built yet, so a leftover VERIFY.md is about a slice already
    # closed and must not be injected here.
    failure = read_failure(work) if attempts > 0 else ""
    brief = build_brief(slug, slices, cursor, failure=failure, retry=attempts > 0)

    if dry_run:
        log(f"dry-run: slice {target} (attempt {attempts + 1}/{ATTEMPT_CEILING}) "
            f"— nothing written")
        log("----8<---- brief ----8<----")
        log(brief)
        return 0

    existing = read_text(next_path).rstrip("\n")
    atomic_write(next_path, (existing + "\n\n" if existing else "") + brief.rstrip("\n") + "\n")
    write_cursor(cursor_path, slug, target, attempts + 1)
    log(f"queued: slice {target} of {slug} ({len(brief)} chars"
        + (f", failure block {len(failure)} chars" if failure else "")
        + f") -> {next_path}")
    log(f"cursor: next_slice {target}, attempts {attempts + 1}/{ATTEMPT_CEILING}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Compose the next slice brief for a work folder.")
    ap.add_argument("--slug", required=True, help="the project slug")
    ap.add_argument("--work-root", default="work", help="the work tree root (default ./work)")
    ap.add_argument("--projects-dir", default="projects", help="where the loop's projects live")
    ap.add_argument("--domain", default=None, help="disambiguate when a slug sits in two domains")
    ap.add_argument("--dry-run", action="store_true", help="print the brief, write nothing")
    args = ap.parse_args(argv)
    try:
        return compose(args.slug, Path(args.work_root), Path(args.projects_dir),
                       args.domain, args.dry_run)
    except OSError as exc:
        log(f"REFUSED: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
