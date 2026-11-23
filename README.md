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
phase list below *is* the commit list — the subjects and this table are the same
list. `git log --oneline` is the table of contents.

| phase | behaviour | subject |
| --- | --- | --- |
| P0 | the repo exists, clean from commit 1 | `P0: the repo, the licence, and a tree that ignores its own runtime` |
| P1 | the project and its config contract | `P1: the project and its config contract` |
| P2 | the queue — task sections and REPEAT | `P2: the queue — task sections and REPEAT` |
| P3 | the composer, and its refusal of a blank spec | `P3: the composer, and its refusal of a blank spec` |
| P4 | the model call — local and cloud routes | `P4: the model call — local and cloud routes` |
| P5 | artifacts — the block contract and the name allowlist | `P5: artifacts — the block contract and the name allowlist` |
| P6 | the verifier — static checks as a record | `P6: the verifier — static checks as a record` |
| P7 | the gate — the acceptance step that blocks | `P7: the gate — the acceptance step that blocks` |
| P8 | failure feedback — the verdict rides forward | `P8: failure feedback — the verdict rides into the next attempt` |
| P9 | the attempt cap — block and stop (the ceiling) | `P9: the attempt cap — block and stop` |
| P10 | the planner — a bounded self-prompt | `P10: the planner — a bounded self-prompt` |
| P11 | nested loops — a parent driving a child | `P11: nested loops — a parent driving a child` |
| Pe | the example projects | `Pe: four tiny projects, each printing its own result` |
| Pz | the clean-clone test | `Pz: the clean-clone test` |

## Install

    python -m venv .venv
    .venv/Scripts/python -m pip install -r requirements.txt   # Windows
    # .venv/bin/python -m pip install -r requirements.txt      # POSIX

## Test

The suite runs against a mock endpoint, so it needs **no model running**:

    .venv/Scripts/python -m unittest discover -s tests -v

## Run the loop on an example

    .venv/Scripts/python -m autoloop.watcher --root examples/p1-succeed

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
