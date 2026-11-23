# autoloop

A resident, file-based loop that hands queued markdown tasks to a model, writes
the results back to disk, and **gates** them — a build only advances when it
proves itself. No cron, no terminal-per-job, no database. State is files.

Strip the words out and it is the CI/CD shape:

    queue  ->  build  ->  test  ->  gate  ->  block on repeat failure  ->  human promotes

The interesting parts are the two that stop a loop burning a GPU for nothing:

- **failure feedback** — the failed attempt's own verdict rides into the *next*
  brief. Without it the next brief is byte-identical and reproduces the same
  defect.
- **the attempt cap** — a unit that cannot pass its gate is blocked and the
  walk stops, instead of re-running the same broken unit forever.

## Read this repo as a build, not a dump

Every commit is **one behaviour, runnable, with the test that pins it**. The
phase list below *is* the commit list — the **built** subjects and this table are
the same list, in order. `git log --oneline` is the table of contents. Phases
still marked `planned` are the rest of the walkthrough, landed in order.

| phase | behaviour | state |
| --- | --- | --- |
| P0 | the repo, the licence, and a tree that ignores its own runtime | built |
| P1 | the project and its config contract | built |
| P2 | the queue — task sections and REPEAT | built |
| P3 | the composer, and its refusal of a blank spec | built |
| P4 | the model call — local and cloud routes | built |
| P5 | artifacts — the block contract and the name allowlist | built |
| P6 | the verifier — static checks as a record | built |
| P7 | the gate — the acceptance step that blocks | built |
| P8 | failure feedback — the verdict rides into the next attempt | built |
| P9 | the attempt cap — block and stop (the ceiling) | built |
| P10 | the resident loop — P1..P9 wired into one runnable process | built |
| P11 | the planner — a bounded self-prompt | built |
| P12 | nested loops — a parent driving a child | planned |
| Pe | four tiny projects, each printing its own result | built |
| Pz | the clean-clone test | built |

Commit subjects: `P<n>: <the behaviour>`, e.g.
`P7: the gate — the acceptance step that blocks`.

## Install

    python -m venv .venv
    .venv/Scripts/python -m pip install -r requirements.txt   # Windows
    # .venv/bin/python -m pip install -r requirements.txt      # POSIX

## Test

The suite runs against a mock endpoint, so it needs **no model running**:

    .venv/Scripts/python -m unittest discover -s tests -v

## Run the loop on an example

Each example is a small project. `--mock` serves a scripted reply from an
in-process stub endpoint, so this needs **no model and no network** — the same
way the tests run:

    .venv/Scripts/python -m autoloop.watcher --root examples/succeed --mock examples/succeed/mock.py

Run without `--mock` and the loop calls whatever `endpoint` the project's
`config.yaml` names (a real model server), which is how this box runs it.

| example | what it shows |
| --- | --- |
| `examples/succeed` | one task, one artifact, the gate accepts it, the task advances |
| `examples/feedback` | the gate refuses the first attempt; its verdict rides into the second, which passes |
| `examples/ceiling` | a unit the gate can never pass — blocked and stopped at the attempt cap |
| `examples/slice` | the whole pipeline in one task, no gate |

Running an example consumes its queued task and writes its own `history.md`,
`artifacts/` and (if it trips the cap) `BLOCKED.md` — all ignored. Restore the
shipped state with `git checkout -- examples/<name>` and remove the generated
files.

## Self-prompting — the planner (opt-in)

A project can feed itself. Set `planner: true` and, when a run empties the queue,
the loop makes one extra model call that WRITES the next task and queues it — no
operator authoring each step, no endless re-run of the same text. It is BOUNDED,
and the bound is the point:

- The planner reads only the project state, the gate's last verdict
  (`artifacts/VERIFY.md`) and an operator-owned **`planner_plan`** file (default
  `artifacts/PLAN.md`). It may
  only choose the plan's next unfinished item, and turn a refusal into a fix task
  for the SAME unit. **No plan file → no planning**: the queue stays empty and a
  line says why. The outside signal is mandatory — a brief with no outside signal
  drifts into writing about itself.
- It writes exactly ONE `## TASK`; a reply with none, one shorter than
  `planner_min_chars` (default 40), or one identical to the task just run is
  refused, so an empty queue is never a silent idle spin.
- The call runs at the TAIL of a task, so a self-prompting project never
  re-acquires the model just to plan. Off by default.

    # a project whose config.yaml sets `planner: true` and carries artifacts/PLAN.md
    .venv/Scripts/python -m autoloop.watcher --root examples/<name> --mock examples/<name>/mock.py

Do not combine it with `REPEAT` for the same task: endless re-queues the same
text, and the planner only tops up an EMPTY queue.

## The clean-clone test

A repo you have never cloned and run is a hope, not a repo. This clones the URL
you give it (default: this checkout's `origin`) into a fresh temporary directory,
does the install steps above, runs the suite and runs the loop on an example —
then says so:

    tools/clean-clone-test.sh
    tools/clean-clone-test.sh https://github.com/mcarterlab/autoloop.git

## Layout

    autoloop/           the engine (one module per behaviour, in phase order)
    tests/              one test module per phase
    examples/           four tiny projects, each demonstrating one behaviour
    tools/              clean-clone-test.sh — the drill in `Pz`
    README.md           this file
    LICENSE             MIT

## Configuration

See `autoloop/config.py` for the contract and `examples/` for worked configs.
Every field is optional; the loop falls back to built-in defaults. There is no
`.env` and no secret in this repo — a cloud route reads its key from the process
environment or a file you point it at, and never logs it.
