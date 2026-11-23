# example: nested

A PARENT project driving a CHILD loop. The parent's task carries a line
`SUBLOOP: kid`; when that task passes its own gate, the loop drives the child
project `kid/` inline and records a bounded summary in the parent's history.

The child is paused (`kid/control.json`), so the main scan never runs it — only
its parent does. That is the guard that stops two actors working one folder.

    python -m autoloop.watcher --root examples/nested --mock examples/nested/mock.py

Expected tail:

    wrote ['parent.txt']
    done — Write artifacts/parent.txt with the line: parent ran
    SUBLOOP kid: runs=1 gate=PASS queued_left=0
    loop finished — 1 task(s) run

The parent's `history.md` gains a line for the sub-build:

    ### <ts> · nested · SUBLOOP kid: runs=1 gate=PASS queued_left=0

(`nested` is the parent's folder name — the project's slug is its directory name.)

You can drive the child on its own too, without running the parent:

    python -m autoloop.subloop kid --projects examples/nested --mock examples/nested/mock.py

Both drives need the child paused; the tool refuses an unpaused child (exit 2).

Running the example consumes both queued tasks and writes their `history.md` and
`artifacts/`. To run it again from the shipped state:
`git checkout -- examples/nested` and remove the generated files.
