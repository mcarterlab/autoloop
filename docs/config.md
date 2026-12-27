# The config contract

Everything the loop reads is in a project's `config.yaml`, or is a file in that
folder. There is nothing global: no env var the engine requires, no database, no
registry. The defaults live in [`autoloop/config.py`](../autoloop/config.py).

Every key is optional. **A key the engine does not know is announced and ignored** — a
config that silently does nothing is the worst failure a config can have:

    myproj: config.yaml: unknown key 'gate_cmd' — ignored (see docs/config.md for the contract)

## What a project is

    myproj/
      config.yaml     this contract
      next.md         the queue                       (required in practice)
      state.md        accumulated memory              (required in practice)
      seed.md         a one-time first task           (optional; becomes next.md, then seed.done)
      history.md      append-only log                 (the loop writes it)
      artifacts/      everything a run wrote          (the loop writes it)
      tools/          your gate and checkers          (you write them)
      control.json    operator flags — pause/stop     (you or a UI write it)
      BLOCKED.md      the ceiling was hit             (the loop writes it; delete to resume)
      watcher.lock    one worker at a time            (see the caveat below)

The loop never reads your source tree. What it reads is `next.md`, `state.md`,
`config.yaml`, `control.json`, the plan file, and any `context_files` globs you name.

`seed.md` is the one exception to "the queue is `next.md`": if it exists and the queue
is empty, its text becomes the first queued task and the file is renamed `seed.done`.
It never clobbers a live queue, and the rename happens only after `next.md` holds the
task — a crash mid-migration just retries next run. It is a convenience for handing a
fresh project its first instruction; there is no config key for it.

## Route — which model, and how to reach it

| key | default | what it does |
| --- | --- | --- |
| `endpoint` | `http://localhost:11434/v1` | an OpenAI-compatible base URL; the code appends `/chat/completions` |
| `model` | the author's local tag | the model name your endpoint knows. **Change this** |
| `provider` | `null` | `local` or `cloud`; `null` infers it from the host (loopback = local) |
| `api_key_env` | `[]` | env var **names** tried in order; the value is never logged |
| `env_file` | `null` | a `KEY=VALUE` file to read those names from, if the env has none |
| `summarize_model` | `null` | a second model for summaries; `null` = same as `model` |

A loopback endpoint (`localhost`, `127.0.0.1`, `::1`, `0.0.0.0`) needs **no key**. Any
other host is treated as cloud and **refused before the call** if no key resolves — the
error names the variables it looked for.

## Request shaping

| key | default | what it does |
| --- | --- | --- |
| `temperature` | `0.6` | sent as-is |
| `max_tokens` | `4096` | completion budget per call |
| `timeout` | `600` | seconds, per HTTP call |
| `think` | `false` | Ollama extension: ask for reasoning tokens |
| `reasoning_effort` | `null` | sent only where supported; `null` = endpoint default |
| `keep_alive` | `null` | Ollama-only: how long the model stays loaded (`"5m"`, `0`, `-1`) |
| `extra_body` | `{}` | merged into the request body (free-SKU tags, vendor flags) |
| `retries` | `2` | extra attempts when a reply lands **no artifact** (total = retries + 1) |

Ollama-specific fields are only sent to a loopback endpoint; a cloud server gets a plain
OpenAI body.

## The loop

| key | default | what it does |
| --- | --- | --- |
| `loop_max_runs` | `1000` | hard ceiling on `REPEAT: N` |
| `stall_pause_after` | `3` | consecutive failures before the project is `BLOCKED`. `0` = off |
| `quiet_window_seconds` | `3` | the quiet half of the staleness window: a lock untouched for `max(3×quiet, 2×heartbeat)` seconds is abandoned |
| `heartbeat_interval` | `30` | how often a held lock's mtime is refreshed, so a long model call is never mistaken for a dead worker |

**One writer per project.** A run takes `watcher.lock` for the whole of a project's turn
and drops it when the turn ends. A second process that reaches the same project says
`another worker holds watcher.lock — skipped` and leaves the queue alone — which is what
makes an every-minute cron safe. A process that dies leaves its lock
behind; the next run sees it older than the staleness window, logs
`stale lock (age 812s) — taking over` and continues. That is the whole reason the lock is
refreshed by a heartbeat: without it, any run longer than the window would have a *live*
lock stolen from it.

    myproj: another worker holds watcher.lock — skipped
    myproj: stale lock (age 812s) — taking over

## What a run may touch

| key | default | what it does |
| --- | --- | --- |
| `allowed_dirs` | `[]` | `[]` = the project dir and its `artifacts/`. Any path outside is refused |
| `require_write` | `true` | a reply that lands no artifact is not a finished increment (retried, then failed) |
| `context_files` | `[]` | globs read off disk and injected before the task, budgeted by `context_max_chars` |
| `context_max_chars` | `8000` | total budget for injected context |

`context_files` is the only way the model sees your files: the loop does not hand it the
folder. A glob outside `allowed_dirs` is rejected; a pattern that matches nothing is a
logged no-op, never a silent success.

## Acceptance — the gate

| key | default | what it does |
| --- | --- | --- |
| `gate_command` | `null` | the HARD gate. **Non-zero exit refuses the run** and the task stays queued |
| `verify_command` | `null` | a softer checker that runs after a write and corrects the record; it does not block |

Both are ordinary commands, run with `shell=False` in the project directory. Tokens
carrying `; | & < > $ % ^` or a backtick are refused rather than reinterpreted, and any
path-shaped argument must resolve inside `allowed_dirs` — so a gate cannot be talked into
touching another project. Beyond that, the command is whatever you name: a script you
wrote, another interpreter, a test runner.

    gate_command: python tools/gate.py
    gate_command: python -m autoloop.verify --file artifacts/src/index.html
    gate_command: node tools/gate.js

## Planner (opt-in)

| key | default | what it does |
| --- | --- | --- |
| `planner` | `false` | let an emptied queue be topped up by one model-written task |
| `planner_plan` | `artifacts/PLAN.md` | the operator-owned plan it may only choose from |
| `planner_prompt` | `null` | replaces the built-in planner prompt |
| `planner_min_chars` | `40` | a shorter task is refused (an empty queue must never look like progress) |

## The output contract

`system_prompt` (a long string in `config.py`) holds the model to this, and the harness
enforces the shape:

    ## ARTIFACT index.html
    <file content>
    ## END_ARTIFACT

    ## STATE_UPDATE
    ## Notes
    <facts worth keeping>
    ## END_STATE_UPDATE

    TASK_COMPLETE

Rules that are actually enforced:

- Only `## ARTIFACT` blocks are written. Prose around them is discarded — that is why a
  chatty model cannot litter your folder.
- Names are letters, digits, dot, dash, underscore, and `/` may separate one or more
  subdirectories. No leading dot, no `..`, no leading `/`. Never `.exe .bat .cmd .ps1
  .js .vbs .dll .scr`.
- A name already starting with `artifacts/` resolves inside `artifacts/` (not doubled).
- A `## STATE_UPDATE` block is appended to `state.md`; a reply without one leaves state
  untouched.

## Task directives

Inside a `## TASK` section:

- `REPEAT: N` — run this task N times in total, re-queued at the END each time.
  `REPEAT: endless` (`forever`, `infinite`, `inf`) re-queues unchanged; capped by
  `loop_max_runs`.
- `SUBLOOP: <slug>` — after this task passes its gate, drive the child project inline.
  Only the first `SUBLOOP` line counts.

The delimiter is literal and case-sensitive: a line that is exactly `## TASK`.

## Operator flags — `control.json`

    {"paused": true}     # skip this project entirely
    {"stop": true}       # stop the planner from adding new work

Both are read when the loop reaches the project, so they take effect at the next scan,
not mid-task.

## The CLI

    python -m autoloop.watcher --root demo                # one project
    python -m autoloop.watcher --root a --root b          # several
    python -m autoloop.watcher --projects examples        # every child dir is a project
    python -m autoloop.watcher                            # default: ./projects
    python -m autoloop.watcher --root demo --mock reply.py  # stub model, no network
    python -m autoloop.watcher --root demo --max-tasks 2    # stop after 2 tasks

    python -m autoloop.subloop kid --projects projects        # drive one child directly
    python -m autoloop.verify --file artifacts/index.html    # structural checks on one artifact
    python -m autoloop.verify --file new.html --input old.html   # byte-identical retry = FAIL

`--mock` takes a `.py` with a `reply(body)` function, or a `.md` whose text *is* the
reply — the second is the quickest way to pin a fixed answer.

The watcher **drains every queue and exits**; it is not a daemon. Run it on a timer
(cron, Task Scheduler, a `while true; do ...; sleep 60; done`) if you want it always on.

## Keys that do not exist here

The source project this engine was extracted from had more: parallel dispatch
(`max_parallel`), a polled loop (`poll_interval`), agent step runs (`run_commands`,
`run_max_steps`), state compaction (`state_max_chars`, `keep_last_n_sections`), a
`strict_edits` mode and a backoff (`backoff_base`). **None of those keys exist in this
engine**, and naming one gets you a line on stdout rather than a silent no-op:

    myproj: config.yaml: unknown key 'max_parallel' — ignored (see docs/config.md for the contract)

That is deliberate: a config key that does nothing is a lie about what the tool
controls. If you need one of them to have an effect, that is a feature request.
