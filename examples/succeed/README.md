# example: succeed

One task. The model writes an artifact; the project's gate accepts it; the task
advances.

    python -m autoloop.watcher --root examples/succeed --mock examples/succeed/mock.py

Expected tail:

    wrote ['hello.txt']
    done — Write artifacts/hello.txt containing the line: hello, autoloop
    loop finished — 1 task(s) run

Running an example consumes its queued task and writes its own `history.md` and
`artifacts/`. To run it again from the shipped state: `git checkout -- examples/succeed`.
