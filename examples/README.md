# examples — five tiny projects

Each one is a real project directory the loop can run. They exist to show one behaviour
each, deterministically: every example ships a `mock.py` that stands in for the model,
so none of them needs a model server or a network.

    python -m autoloop.watcher --root examples/<name> --mock examples/<name>/mock.py

| example | behaviour it pins |
| --- | --- |
| [`succeed`](succeed/) | one task, one artifact, the gate accepts it, the task advances |
| [`feedback`](feedback/) | the gate refuses attempt 1; its verdict rides into attempt 2, which passes |
| [`ceiling`](ceiling/) | a unit the gate can never pass — blocked at the attempt cap, task stays queued |
| [`slice`](slice/) | the whole pipeline inside one task, no gate |
| [`nested`](nested/) | a parent task drives a paused CHILD loop inline (`SUBLOOP: kid`) |

Read them in that order: `succeed` → `feedback` → `ceiling` is the whole argument for the
design in three runs.

## Running one changes it

A run consumes the queued task and writes `history.md`, `artifacts/` and possibly
`BLOCKED.md` into the example's directory — all gitignored. To get back to the shipped
state:

    git checkout -- examples/<name>
    rm -rf examples/<name>/artifacts examples/<name>/history.md examples/<name>/BLOCKED.md

The one exception is `examples/nested/kid/control.json`, which ships **paused on
purpose** (the child must be paused for the parent to drive it inline). It is tracked, so
`git checkout` restores it.

## Writing your own

See [../docs/first-project.md](../docs/first-project.md) — empty folder to a passing gate,
with the real output.
