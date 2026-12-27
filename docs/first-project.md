# Your first project, end to end

Everything here was run for real while this file was written; the output blocks are
copied from the terminal, not invented. Total time: about ten minutes.

You need the repo cloned and its venv built ([README](../README.md#install)). The
commands below assume you are **in the repo root**, because `python -m autoloop...`
has to find the package.

## 1. Make the folder

A project is a directory. Nothing registers it, nothing imports it; the loop finds it
because you point `--root` at it.

    mkdir demo

Four files:

    config.yaml     what model, what gate
    next.md         the queue — `## TASK` sections, read top-first
    state.md        accumulated memory — the ONLY context fed back to the model
    tools/gate.py   the acceptance check

### next.md

One task. The delimiter is literal: a line that is exactly `## TASK`.

    ## TASK
    Write artifacts/index.html: a single self-contained page titled "Hello, autoloop".

### state.md

Free-form markdown. It starts empty and grows from `STATE_UPDATE` blocks the model
emits. It is handed to the model on every task, so keep it short — nothing trims it.

    # STATE

    (nothing yet)

### config.yaml

    model: stub                      # a stand-in now; a real model name later
    gate_command: python tools/gate.py
    stall_pause_after: 3             # the ceiling: 3 failures in a row → blocked

### tools/gate.py

This is the part that matters. A gate is **an ordinary command**. Exit 0 accepts the
run; anything else refuses it. It runs in the project directory with no shell, and it
should be cheap, deterministic and boring — never a model call.

    # The gate: exit 0 accepts the run, non-zero REFUSES it and leaves the task queued.
    import sys
    from pathlib import Path

    page = Path("artifacts/index.html")
    if not page.is_file():
        print("gate: artifacts/index.html is missing")
        sys.exit(1)
    text = page.read_text(encoding="utf-8")
    if "<title>" not in text:
        print("gate: no <title>")
        sys.exit(1)
    if "</html>" not in text.strip()[-40:]:
        print("gate: the page is cut off — it does not end with </html>")
        sys.exit(1)
    print("gate: PASS")
    sys.exit(0)

## 2. First run — with a stand-in for the model

Before wiring a model, watch the machine with the model held still. `--mock` serves a
scripted reply from an in-process endpoint, so there is no server and no network. Put
this next to `config.yaml` as `mock.py`:

    HTML = ("## ARTIFACT index.html\n"
            "<!DOCTYPE html>\n"
            "<html lang=\"en\">\n"
            "<head><title>Hello, autoloop</title></head>\n"
            "<body><h1>Hello, autoloop</h1></body>\n"
            "</html>\n"
            "## END_ARTIFACT\n"
            "TASK_COMPLETE\n")

    def reply(body):
        return HTML

Then, from the repo root:

    python -m autoloop.watcher --root demo --mock demo/mock.py

    mock endpoint at http://127.0.0.1:44397/v1 (demo/mock.py)
    demo: running — Write artifacts/index.html: a single self-contained page titled "Hello, autoloop
    demo: wrote ['index.html']
    demo: RUN ['python', 'tools/gate.py'] (cwd demo)
    demo: GATE exit 0
    demo: done — Write artifacts/index.html: a single self-contained page titled "Hello, autoloop
    loop finished — 1 task(s) run

Read the five lines in order, because they are the whole system:

1. `wrote ['index.html']` — the reply carried an `## ARTIFACT` block and the harness
   landed **only** that file. Everything the model said around it was not written.
2. `RUN ['python', 'tools/gate.py']` — your gate, run as a command.
3. `GATE exit 0` — the gate's exit code, verbatim, is the verdict.
4. `done —` — the task left the queue because it proved itself.
5. `loop finished — 1 task(s) run` — the queue was empty, so the loop stopped.

What is now on disk:

| file | who writes it | what it is |
| --- | --- | --- |
| `artifacts/index.html` | the harness, from `## ARTIFACT` | the product |
| `history.md` | the harness | append-only log, never fed to the model |
| `next.md` | the harness | the queue, with the finished task removed |
| `state.md` | the model, via `## STATE_UPDATE` | memory for later tasks |
| `artifacts/VERIFY.md` | the loop, from the gate | the last verdict, which rides into the next attempt |

Run the same command again and you get nothing to do: the queue is empty. That is the
normal end state of a project, not an error.

## 3. Watch it refuse — and then stop

A gate is only worth having if you have seen it refuse. Make it stricter: add a check
for a `<footer>` the reply never carries.

    # tools/gate.py — after the .is_file() check
    if "<footer>" not in text:
        print("gate: the page has no <footer>")
        sys.exit(1)

Put the task back in `next.md` and run again:

    demo: running — Write artifacts/index.html: a single self-contained page titled "Hello, autoloop
    demo: wrote ['index.html']
    demo: RUN ['python', 'tools/gate.py'] (cwd demo)
    demo: GATE exit 1
    demo: FAILED (attempt 1/3) — gate refused: gate REFUSED (exit 1): gate: the page has no <footer>
    demo: running — Write artifacts/index.html: a single self-contained page titled "Hello, autoloop
    demo: wrote ['index.html']
    demo: RUN ['python', 'tools/gate.py'] (cwd demo)
    demo: GATE exit 1
    demo: FAILED (attempt 2/3) — gate refused: gate REFUSED (exit 1): gate: the page has no <footer>
    demo: running — Write artifacts/index.html: a single self-contained page titled "Hello, autoloop
    demo: wrote ['index.html']
    demo: RUN ['python', 'tools/gate.py'] (cwd demo)
    demo: GATE exit 1
    demo: FAILED (attempt 3/3) — gate refused: gate REFUSED (exit 1): gate: the page has no <footer>
    demo: BLOCKED — 3 attempt(s) failed in a row: gate refused: gate REFUSED (exit 1): gate: the page has no <footer>
    loop finished — 3 task(s) run

Three things just happened, and they are the reason the tool exists:

- **The refusal reached the next attempt.** Attempt two's prompt carried `FAILED LAST
  TIME` and the gate's own sentence (`gate: the page has no <footer>`), not a generic
  "try again". With a real model that is usually enough to fix it; with this frozen
  stub it cannot be, which is the point of the demo.
- **The ceiling stopped it.** `stall_pause_after: 3` → `BLOCKED.md`, and the loop moved
  on instead of burning the night on one unit.
- **Nothing was lost.** The task is still in `next.md`. Fix the unit (or the gate),
  delete `BLOCKED.md`, and the loop will run it again.

    # BLOCKED.md
    # BLOCKED — demo

    blocked: 2026-12-27T02:36:14Z
    reason: 3 attempt(s) failed in a row: gate refused: gate REFUSED (exit 1): gate: the page has no <footer>

    The loop stopped this project's queue at the attempt cap. Fix the
    unit and delete this file to let the loop run it again.

Delete `BLOCKED.md`, restore the gate, and you have a project back in business.

## 4. Point it at a real model

Change the config and drop `--mock`:

    endpoint: http://127.0.0.1:11434/v1   # any OpenAI-compatible base URL
    model: qwen2.5-coder:3b               # a name the endpoint really serves
    temperature: 0.3
    gate_command: python tools/gate.py
    stall_pause_after: 3

    python -m autoloop.watcher --root demo

On a local Ollama with a 3B model this took about a second for the task (warm) and wrote
a real page:

    demo: running — Write artifacts/index.html: a single self-contained page titled "Hello, autoloop
    demo: 'artifacts/index.html' carries an 'artifacts/' prefix — treated as relative to artifacts/
    demo: wrote ['index.html']
    demo: RUN ['python', 'tools/gate.py'] (cwd demo)
    demo: GATE exit 0
    demo: done — Write artifacts/index.html: a single self-contained page titled "Hello, autoloop
    loop finished — 1 task(s) run

and `artifacts/index.html` held:

    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Hello, autoloop</title>
    </head>
    <body>
        <h1>Hello, autoloop</h1>
    </body>
    </html>

Note the line about the `artifacts/` prefix: a name in the model's `## ARTIFACT` line
that already starts with `artifacts/` is resolved *inside* `artifacts/`, not doubled.
That is why the task text can say `Write artifacts/index.html` — the way you would say
it to a person — and still land where the gate looks.

If the call fails here, it fails loudly and says why (`model not found`, connection
refused, no API key). See [troubleshooting.md](troubleshooting.md).

## 5. Grow the queue

More than one task is just more sections, read top-first:

    ## TASK
    Write artifacts/index.html: a landing page titled "Hello, autoloop".
    ## TASK
    Write artifacts/notes.md: one paragraph on what the page says.

Two directives are worth knowing:

- `REPEAT: N` anywhere in a task re-queues it N times in total, at the END of the
  queue, so it is the natural "improve this again" loop. `REPEAT: endless` re-queues
  forever, bounded by `loop_max_runs`.
- `SUBLOOP: <slug>` drives a whole child project after this task passes — see the
  README's nested section and `examples/nested`.

When you are happy with the queue, just run it: it drains every queue it finds and then
**exits** — it is not a daemon, so schedule it from cron or Task Scheduler if you want it
always on. Two ways to steer a run without editing the queue:

- `control.json` in the project with `{"paused": true}` — the loop skips that project the
  next time it reaches it. `{"stop": true}` stops the planner from adding work.
- Delete `BLOCKED.md` to let a capped project run again.

## 6. Now make the gate earn its keep

The gate is where the thinking goes. Useful questions to ask of your own gate:

- Would it catch the failure that actually costs you time — a truncated file, a missing
  section, a page that no longer renders, a test that fails?
- Does it fail *loudly* and say which rule broke? That sentence is what the next
  attempt reads.
- Is it under a second? Cheap enough to run on every attempt.

`python -m autoloop.verify --file <artifact>` is a ready-made checker for single-file
web artifacts (balanced tags, ends `</html>`, no external URLs, a line ceiling) that
you can call from a gate or use as a starting point.

Next: [config.md](config.md) for every key, [troubleshooting.md](troubleshooting.md)
for the errors you will meet.
