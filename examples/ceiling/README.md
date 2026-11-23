# example: ceiling

The unit cannot pass its gate. Three attempts, then the loop blocks and stops.

    python -m autoloop.watcher --root examples/ceiling --mock examples/ceiling/mock.py

Expected tail:

    FAILED (attempt 1/3) — gate refused: ...
    FAILED (attempt 2/3) — gate refused: ...
    FAILED (attempt 3/3) — gate refused: ...
    BLOCKED — 3 attempt(s) failed in a row: ...
    loop finished — 3 task(s) run

`examples/ceiling/BLOCKED.md` now holds the reason; the task is still in
`next.md`. To run it again: `rm examples/ceiling/BLOCKED.md` and
`git checkout -- examples/ceiling`.
