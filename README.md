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
| P11 | the planner — a bounded self-prompt | planned |
| P12 | nested loops — a parent driving a child | planned |
| Pe | four tiny projects, each printing its own result | planned |
| Pz | the clean-clone test | planned |

Commit subjects: `P<n>: <the behaviour>`, e.g.
`P7: the gate — the acceptance step that blocks`.

## Install

    python -m venv .venv
    .venv/Scripts/python -m pip install -r requirements.txt   # Windows
    # .venv/bin/python -m pip install -r requirements.txt      # POSIX

## Test

The suite runs against a mock endpoint, so it needs **no model running**:

    .venv/Scripts/python -m unittest discover -s tests -v

## Run the loop

    .venv/Scripts/python -m autoloop.watcher --projects projects
    .venv/Scripts/python -m autoloop.watcher --root <a-project-dir> --mock <reply.py>

`--mock` serves a scripted reply from an in-process stub endpoint, so the loop
runs with **no model and no network** — the same way the tests run. Without it,
the loop calls whatever `endpoint` the project's `config.yaml` names. The
runnable example projects land in **Pe**.

## Layout

    autoloop/           the engine (one module per behaviour, in phase order)
    tests/              one test module per phase
    examples/           four tiny projects, each demonstrating one behaviour
    README.md           this file
    LICENSE             MIT

## Configuration

See `autoloop/config.py` for the contract and `examples/` for worked configs.
Every field is optional; the loop falls back to built-in defaults. There is no
`.env` and no secret in this repo — a cloud route reads its key from the process
environment or a file you point it at, and never logs it.
