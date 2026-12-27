# The composer — turning a spec into the next task

The loop never reads your project folder. A run sees only `system_prompt` + `state.md` +
the task text. So *something* has to turn a plan into that task, and that something is
the composer. It is fully deterministic — no model call, no network, stdlib only. The
same folder plus the same cursor gives a byte-identical brief.

    input   <work-root>/<domain>/<slug>/    SPEC.md + SLICES.md + CURSOR.md
    output  <projects>/<slug>/next.md       ONE `## TASK` appended

If you only ever write tasks by hand, you can ignore this file entirely. It is for the
case where a job has more than a handful of slices and you are tired of copy-pasting.

## The three files

`SPEC.md` — what the whole thing is. Free prose. It is not parsed; it is handed to the
model as context.

`SLICES.md` — the work, one `## SLICE n` section each, with fields the composer parses:

    ## SLICE 1
    goal: write the page shell
    done_when: artifacts/index.html ends with </html> and has a <title>
    artifact: artifacts/index.html
    notes: keep it under 60 lines total
    status: pending

`goal` and `done_when` are **required**; a blank one is a refusal with the reason, never a
guessed brief. `artifact` names the file the slice is supposed to produce. `status` is
`pending`, `done` or `blocked`.

`CURSOR.md` — **the only truth** for what is next. "Done" is never counted from the
artifacts folder:

    # CURSOR — demo-site
    next_slice: 1
    attempts: 0
    status: pending

`attempts` counts queues of the *current* slice. At 3 the composer marks that slice
`blocked` in `SLICES.md` and refuses to re-queue it on the fourth — the same ceiling idea
as the gate, one level up. The failure feeds back too: the previous attempt's
`artifacts/VERIFY.md` rides into the new brief as `### FAILED LAST TIME`.

## Running it

    python -m autoloop.composer --slug demo-site --work-root work --projects-dir projects
    python -m autoloop.composer --slug demo-site --work-root work --dry-run     # print, write nothing

    dry-run: slice 1 (attempt 1/3) — nothing written
    queued: slice 1 of demo-site (1100 chars) -> projects/demo-site/next.md
    cursor: next_slice 1, attempts 1/3

A slug found under two domains is a refusal unless you pass `--domain`; that is the only
ambiguity the composer will not guess at.

## The one thing to configure

The brief refers to a **CONTEXT FILES** block — the SPEC and SLICES the model needs to
read. That block comes from the project's own config, so pair the composer with:

    # projects/demo-site/config.yaml
    context_files: [SPEC.md, SLICES.md]
    context_max_chars: 12000

Without `context_files` the brief still says "read the SPEC above" and there is no SPEC
above — the model will invent one. The loop logs how much context it injected
(`context_files: 2 file(s), 3400/12000 chars`), so this is checkable, not assumed.

The composed task also carries `<!-- composer:demo-site:slice1 -->`, which is how the
composer knows later whether *this* slice is already queued at the head of `next.md`.
