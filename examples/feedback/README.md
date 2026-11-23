# example: feedback

Two attempts on one task. The gate refuses the first (no `VERSION: 2` line); the
verdict is fed into the second attempt, which writes it and passes.

    python -m autoloop.watcher --root examples/feedback --mock examples/feedback/mock.py

Expected tail:

    gate: artifacts/hello.txt is missing the line: VERSION: 2
    FAILED (attempt 1/3) — gate refused: ...
    wrote ['hello.txt']
    done — Write artifacts/hello.txt containing: hello, autoloop and VERSION: 2
    loop finished — 1 task(s) run

The `wrote` on the *second* attempt only happens because the mock saw
`FAILED LAST TIME` — delete the verdict (or pass a stub that ignores it) and the
task stays queued instead.

Running an example consumes its queued task and writes its own `history.md`,
`artifacts/` and (if it trips the cap) `BLOCKED.md`. To run it again from the
shipped state: `git checkout -- examples/feedback && rm -f examples/feedback/BLOCKED.md`.
