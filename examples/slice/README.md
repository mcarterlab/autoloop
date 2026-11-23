# example: slice

The whole pipeline in one task, no gate: read the queue, call the model, write the
artifact, advance.

    python -m autoloop.watcher --root examples/slice --mock examples/slice/mock.py

Expected tail:

    wrote ['notes.md']
    done — Write artifacts/notes.md with one line: the loop ran.
    loop finished — 1 task(s) run

Running an example consumes its queued task; `git checkout -- examples/slice`
restores it.
