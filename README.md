# autoloop

[![tests](https://github.com/mcarterlab/autoloop/actions/workflows/tests.yml/badge.svg)](https://github.com/mcarterlab/autoloop/actions/workflows/tests.yml)

**Status: experimental, pre-1.0.** The engine is complete and tested (175 tests), but
it is a small extracted core, not a production daemon. The config keys and the model
output contract may still move. Pin a commit if you build on it.

**Live demo:** <https://mcarterlab.github.io/autoloop/> — a playback of a real run:
the gate refuses, its verdict rides into the next attempt, and a unit that cannot pass
is stopped at the cap. Built from `demo/capture.json`, which `tools/capture_demo.py`
recorded from the shipped examples.

A file-and-folder loop that hands queued markdown tasks to a model, writes the results
to disk, and **refuses to advance until the result proves itself**.

No cron job per task, no database, no vector store. State is files in a folder, so you
can read everything it did and stop it with a `kill`. One run drains the queues it finds
and exits — put it on a timer if you want it always on.

    queue  ->  build  ->  test  ->  gate  ->  block on repeat failure  ->  human promotes

## The problem it solves

You can already ask a model to write a file. What goes wrong is what happens *next*:

- **It writes half a file and calls it done.** Nothing checks. You find out later.
- **The gate refuses, so it re-runs — with the same brief**, byte for byte, and gets
  the same defect. Forever.
- **Nobody stops it.** The GPU runs all night on a unit that cannot pass.

This loop answers those three, and they are the whole design:

| failure | answer | where |
| --- | --- | --- |
| output that was never checked | a **gate**: an ordinary command, non-zero exit = the run is refused | `gate.py` |
| the same failure repeated | **failure feedback**: the refusal's own verdict rides into the *next* attempt's prompt | `feedback.py` |
| a loop that never stops | **the ceiling**: N failures in a row → `BLOCKED.md`, the task pauses | `attempts.py` |

It is deliberately dumb about what "good" means: *you* own the gate. The harness only
guarantees the gate runs, its verdict is recorded, and its refusal reaches the next
attempt instead of being lost.

## What it looks like

A real run — `examples/feedback`, where the gate refuses the first attempt:

![A real autoloop run: the gate refuses attempt 1, its verdict rides into attempt 2, which passes](docs/run-feedback.svg)

The picture is a still of that run's actual output, captured from this checkout — the
same lines as the text below, not a mock-up. The text, because you may want to copy it:

    feedback: running — Write artifacts/hello.txt containing: hello, autoloop  and  VERSION: 2
    feedback: wrote ['hello.txt']
    feedback: RUN ['python', 'tools/gate.py']
    feedback: GATE exit 1
    feedback: FAILED (attempt 1/3) — gate refused: gate REFUSED (exit 1):
              gate: artifacts/hello.txt is missing the line: VERSION: 2
    feedback: running — Write artifacts/hello.txt containing: hello, autoloop  and  VERSION: 2
    feedback: wrote ['hello.txt']
    feedback: RUN ['python', 'tools/gate.py']
    feedback: GATE exit 0
    feedback: done — Write artifacts/hello.txt containing: hello, autoloop  and  VERSION: 2
    loop finished — 2 task(s) run

The task text is identical both times. What changed is the prompt: attempt two carries
`FAILED LAST TIME` and the gate's own words. In that example the reply only writes
`VERSION: 2` **because it saw the refusal** — that whole mechanism is one small file
(`feedback.py`), and you can read it in a minute.

## Install

Python **3.8+** (3.8 and 3.10–3.13 in CI; 3.14 also run by hand). Two dependencies: `requests` and `PyYAML`.

    git clone https://github.com/mcarterlab/autoloop.git
    cd autoloop
    python -m venv .venv
    .venv/Scripts/python -m pip install -r requirements.txt   # Windows
    # .venv/bin/python -m pip install -r requirements.txt      # macOS / Linux

Installing the package itself is optional: `pip install -e .` adds `requires-python`
enforcement and lets you run it from anywhere. The loop works straight from the
checkout either way.

## On Linux

The engine is portable — the only OS-specific line in it is a Windows no-console flag,
guarded by `os.name` — and CI runs the full suite on `ubuntu-latest` (3.10–3.13)
and on `ubuntu-22.04` (3.8, the declared floor);
that badge is the Linux proof. The walkthrough output in
[docs/first-project.md](docs/first-project.md) was captured on ubuntu.

What you need: Python **3.8+** and its venv module. On Debian/Ubuntu:

    sudo apt install python3 python3-venv
    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt

Two names to know:

- The commands in the docs say `python`. On a stock distro the binary is `python3` —
  use `python3` everywhere, or `sudo apt install python-is-python3` to get the name the
  docs use.
- `gate_command` is an ordinary command run **with no shell**, so
  `gate_command: python tools/gate.py` resolves `python` from your PATH. On a stock
  distro write `gate_command: python3 tools/gate.py`.

Everything else — the suite, the examples, the walkthrough — is identical.

## Test it

The suite runs against a mock endpoint, so it needs **no model and no network** — 175
tests in about 20 seconds:

    .venv/Scripts/python -m unittest discover -s tests

## Run an example

Each example is a small project. `--mock` serves a scripted reply from an in-process
stub endpoint, so this needs **no model and no network** either:

    .venv/Scripts/python -m autoloop.watcher --root examples/succeed --mock examples/succeed/mock.py

| example | what it shows |
| --- | --- |
| `examples/succeed` | one task, one artifact, the gate accepts it, the task advances |
| `examples/feedback` | the gate refuses the first attempt; its verdict rides into the second, which passes |
| `examples/ceiling` | a unit the gate can never pass — blocked and stopped at the attempt cap |
| `examples/slice` | the whole pipeline in one task, no gate |
| `examples/nested` | a parent task drives a paused CHILD loop inline |

Running an example consumes its queued task and writes its own `history.md`,
`artifacts/` and (if it trips the cap) `BLOCKED.md` — all gitignored. Restore the
shipped state with `git checkout -- examples/<name>`.

## Point it at a model

Any OpenAI-compatible `/v1/chat/completions` endpoint works. Two config keys do it:

    # config.yaml
    endpoint: http://127.0.0.1:11434/v1   # Ollama's OpenAI-compatible face
    model: qwen2.5-coder:14b              # a name your endpoint actually serves

**Ollama** (local): nothing else needed — a loopback endpoint needs no key.

**OpenAI, Groq, OpenRouter, any hosted API**: add where the key lives. The key itself
is never written in the repo, never logged, and only its variable *name* is reported:

    endpoint: https://api.openai.com/v1
    model: gpt-4o-mini
    api_key_env: [OPENAI_API_KEY]         # read from the environment first...
    # env_file: ~/.config/autoloop.env    # ...or from a KEY=VALUE file you own

If `endpoint` is a loopback host the project counts as **local** (one call at a time);
anything else counts as **cloud**. Override with `provider: local|cloud`.

Model names are whatever your server calls them. The default in `config.py` is the
model the author's box serves — change it, or the first call fails with "model not
found".

## Write your own project

A project is a folder with three files and, usually, a gate:

    my-project/
      config.yaml     which model, what the gate is
      next.md         the queue: `## TASK` sections, read top-first
      state.md        accumulated memory — the only thing fed back to the model
      tools/gate.py   your acceptance check (optional — but that's the point)

Full walkthrough, from empty folder to a passing gate, run against a real local model:
**[docs/first-project.md](docs/first-project.md)**.

The model is held to a fixed output contract (`## ARTIFACT … ## END_ARTIFACT`,
`## STATE_UPDATE`, `TASK_COMPLETE`). That contract is what makes a result inspectable
and gateable instead of prose. It ships as `system_prompt` and can be replaced per
project.

If you would rather keep the queue generated from a spec than write it by hand, the
composer turns `SPEC.md` + `SLICES.md` + a cursor into the next task, deterministically
(no model call) and with the same ceiling-and-feedback ideas one level up:
[docs/composer.md](docs/composer.md).

## Read this repo as a build

Every commit is **one behaviour, runnable, with the test that pins it**. The phase
table below *is* the commit list; `git log --oneline` is the table of contents.

| phase | behaviour |
| --- | --- |
| P0 | the repo, the licence, and a tree that ignores its own runtime |
| P1 | the project and its config contract |
| P2 | the queue — task sections and REPEAT |
| P3 | the composer, and its refusal of a blank spec |
| P4 | the model call — local and cloud routes |
| P5 | artifacts — the block contract and the name allowlist |
| P6 | the verifier — static checks as a record |
| P7 | the gate — the acceptance step that blocks |
| P8 | failure feedback — the verdict rides into the next attempt |
| P9 | the attempt cap — block and stop (the ceiling) |
| P10 | the resident loop — P1..P9 wired into one runnable process |
| P11 | the planner — a bounded self-prompt |
| P12 | nested loops — a parent driving a child |
| Pe | five tiny projects, each printing its own result |
| Pz | the clean-clone test |

Module names follow the same order: `util, config, queue, composer, model, prompt,
artifacts, verify, gate, feedback, attempts, watcher, planner, subloop, mock`.

## Self-prompting — the planner (opt-in)

A project can feed itself. Set `planner: true` and, when a run empties the queue, the
loop makes one extra model call that writes the next task and queues it. It is
**bounded**, and the bound is the point:

- It reads only the project state, the gate's last verdict (`artifacts/VERIFY.md`) and
  an operator-owned **plan** file (`planner_plan`, default `artifacts/PLAN.md`). It may
  only choose the plan's next unfinished item, or turn a refusal into a fix task for
  the SAME unit. **No plan file → no planning**: the queue stays empty and a line says
  why. The outside signal is mandatory — a brief with no outside signal drifts into
  writing about itself.
- It writes exactly ONE `## TASK`. A reply with none, one shorter than
  `planner_min_chars` (default 40), or one identical to the task just run is refused,
  so an empty queue is never a silent idle spin.
- The call runs at the TAIL of a task, so a self-prompting project never re-acquires
  the model just to plan. Default: off. Do not combine it with `REPEAT`: endless
  re-queues the same text, and the planner only tops up an EMPTY queue.

## Nested loops — a parent driving a child

Put a directive in a task:

    ## TASK
    Write artifacts/parent.txt …
    SUBLOOP: kid

When that task passes its own gate, the loop drives the child project `kid/`
**inline** — holding the one model slot the parent already holds, no enqueue, no new
dispatch state — up to `--max-runs` (default 3) runs. The child is looked up under the
parent's directory first (`<parent>/<kid>`), then as a sibling under the scan root.

The two sides are yours, not the loop's: you scaffold the child (its model route,
allowlist, gate); the loop only decides WHEN, from the directive in your queue.

- **A child must be PAUSED** (`kid/control.json` = `{"paused": true}`). The main scan
  dispatches every project it finds, so an unpaused child would run there *and* inline
  under its parent — two actors on one folder. The tool REFUSES an unpaused child
  (exit 2) rather than race it.
- The child's own gate is its accept; the parent's gate is separate and still judges
  the parent's artifact. A child that fails is **surfaced, not swallowed**: its verdict
  is written to the parent's `VERIFY.md` and rides into the parent's next attempt.
- The run is bounded: a child that cannot pass its own gate stops at the ceiling
  instead of hanging the parent.

The child can be driven on its own too:

    python -m autoloop.subloop kid --projects examples --mock examples/nested/mock.py

Exit is 0 only on a passing gate (1 = ran but not passing, 2 = refused).

## What this is not

- **Not a product or a framework.** It is the extracted core of a larger private build
  system. What did not come with it: a dashboard, a web UI, parallel dispatch, an agent
  step loop (commands the model may run), state compaction, and a scoring "sieve". Config
  keys that existed for those **are not in this engine** — name one and it is reported
  and ignored, never silently honoured. See [docs/config.md](docs/config.md).
- **Not a daemon.** One process drains every queue it finds and exits. Schedule it;
  don't expect it to sit and watch. Overlapping ticks are safe: a run holds the
  project's `watcher.lock` for its turn, and a second tick on the same project says so
  and skips it instead of racing the queue.
- **Not multi-user, not a service.** One folder, one model slot per project.
- **Not a sandbox.** Gate and verify commands are ordinary commands you configure, run
  with `shell=False`, with metacharacter tokens refused and path arguments confined to
  `allowed_dirs` — a convenience boundary, not a security one. Run it as a user you
  would let edit those files anyway.
- **Not clever about the model.** No agentic tool use, no retrieval. One prompt, one
  reply, one gate, one verdict.

## Docs

| file | what's in it |
| --- | --- |
| [docs/first-project.md](docs/first-project.md) | empty folder → a project with a real gate, step by step |
| [docs/config.md](docs/config.md) | every config key, the output contract, the files, the CLI |
| [docs/composer.md](docs/composer.md) | turning a SPEC + SLICES into the next task |
| [docs/troubleshooting.md](docs/troubleshooting.md) | the errors you will actually hit, and what they mean |
| [CONTRIBUTING.md](CONTRIBUTING.md) | how to run the tests, and what a good commit here looks like |

## The clean-clone test

A repo you have never cloned and run is a hope, not a repo. This clones the URL you
give it (default: this checkout's `origin`) into a fresh temporary directory, does the
install steps above, runs the suite and runs the loop on an example — then says so:

    tools/clean-clone-test.sh
    tools/clean-clone-test.sh https://github.com/mcarterlab/autoloop.git

## Layout

    autoloop/           the engine (one module per behaviour, in phase order)
    tests/              one test module per phase
    examples/           five tiny projects, each demonstrating one behaviour
    docs/               the walkthrough, the config reference, troubleshooting
    tools/              clean-clone-test.sh — the drill in Pz; capture_demo.py and
                        build_demo.py — the capture and the page made from it
    demo/capture.json   a real run, recorded (the demo page is built from this, not typed)
    docs/index.html     the demo page (generated — edit the builder, not the page)
    pyproject.toml      packaging; `pip install -e .` (optional, the checkout works)
    .github/workflows/  the suite on 3.8 + 3.10–3.13 + Windows, and the walkthrough check
    CONTRIBUTING.md     what a good change here looks like
    LICENSE             MIT

## Licence

MIT. No warranty; it runs a model in a loop and writes files — keep it in a folder you
can throw away.
