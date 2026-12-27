# Troubleshooting — the things that actually go wrong

Every message below is one the code really prints. If something here is wrong or missing,
that is a bug in the docs — open an issue.

## The loop did nothing

    loop finished — 0 task(s) run

The queue was empty, the project was paused, or the project was blocked. In order:

1. Is there a task? `next.md` must contain a line that is **exactly** `## TASK`.
   `### TASK`, `## Task`, or an indented ` ## TASK` are all not delimiters.
2. Is the project paused? `cat control.json` → `{"paused": true}` means skipped.
3. Is it blocked? A `BLOCKED.md` in the project means the cap was hit. Fix the unit and
   delete that file.
4. Is the folder actually a project? It needs `config.yaml`; a directory without one is
   not scanned.

<!-- -->
    myproj: paused — skipped
    myproj: BLOCKED (.../BLOCKED.md) — skipped

## "unknown key … — ignored"

    myproj: config.yaml: unknown key 'gate_cmd' — ignored (see docs/config.md for the contract)

A typo, or a key from a different tool. The value is **not** applied. The common one is
`gate_cmd` for `gate_command`. Check the spelling against [config.md](config.md).

## "model not found" / connection refused / 401

The endpoint is reachable but the request is wrong.

- `model not found` → `model:` names something your server does not serve. The default in
  `config.py` is the author's local tag; list yours (`ollama list`, `GET /v1/models`) and
  put one of those in.
- connection refused → nothing is listening at `endpoint`. For Ollama, the `/v1` suffix
  matters: `http://127.0.0.1:11434/v1`.
- 401 / 403 → a cloud endpoint with a bad or missing key. The loop refuses **before** the
  call when no key resolves and names the variables it tried:

      no API key found for a cloud endpoint; set one of: OPENAI_API_KEY

  Remember `api_key_env` holds the **name** of the variable, not the key itself.

## "REPLIED-WITHOUT-A-WRITE" / "no progress: the reply landed no artifact"

The model answered with prose, or with a wrong marker. The harness only writes what is
inside `## ARTIFACT name` … `## END_ARTIFACT` — anything else is discarded, by design.
The retry is not the same question: the reply goes back with a nudge saying what was
missing, so a chatty model usually corrects itself on attempt two.

If it never does: emphasise the markers in the task text, or copy the `system_prompt`
contract into your own and paste an example of the exact block you want.

## "REJECTED artifact …"

    REJECTED artifact '.env': component '.env' has a leading dot
    REJECTED artifact 'src/../../escape.html': unsafe path component '..'
    REJECTED artifact 'run.js': blocked extension .js

Names are allowlisted on purpose: letters, digits, dot, dash, underscore, with `/` for
subdirectories. `.exe .bat .cmd .ps1 .js .vbs .dll .scr` are never written, whatever the
model says. If you genuinely need one, that is a change to `autoloop/artifacts.py`, not a
config.

## "GATE REFUSED …" (metacharacter / path)

    GATE REFUSED "'python a.py; rm -rf x'": 'a.py;' contains shell metacharacter(s) ';' - no shell is involved here
    GATE REFUSED "'python ../other/tool.py'": argument '../other/tool.py' may not climb out of the project

Commands run with **no shell**, so `;`, `|`, `&`, `>`, `<`, `$`, `%`, `^` and backticks
are refused rather than interpreted, and path-shaped arguments must stay inside the
project. Write the gate as a script and call the script; don't inline shell. Absolute
paths and `..` in an argument are refused too — keep gate arguments relative to the
project directory.

## "gate: … is missing" and the task never advances

Your gate is refusing, which is its job. Read the line after `FAILED (attempt n/3)` — it
is your gate's own stdout, and it is also what the model reads next. Two sane responses:

- the model can fix it → let the retry run;
- the model cannot (missing input, a rule that contradicts the task) → fix the task, then
  delete `BLOCKED.md` if the cap tripped.

## It blocked at 3 attempts and I want it to keep going

    myproj: BLOCKED — 3 attempt(s) failed in a row: gate refused ...

By design. `stall_pause_after: 3` is the ceiling; raise it per project if you trust a
unit, and delete `BLOCKED.md` to resume. A unit that cannot pass should cost you one
decision, not one night of GPU.

## "state.md updated" never appears / the model forgets between tasks

The model only writes memory when it emits a `## STATE_UPDATE` … `## END_STATE_UPDATE`
block, and only that block is appended to `state.md`. If your task text is terse and the
model never does it, say so in the task ("record what you learned in a STATE_UPDATE") or
in your own `system_prompt`. Nothing trims `state.md` — keep it short yourself.

## Two runs at once, or "it ran the same task twice"

There is no runtime lock in this engine: one process drains and exits. If you schedule it
(cron, Task Scheduler), guard against overlap — `flock` on Linux, a single-instance check
on Windows — or use one process per project folder.

## `--mock` complains about the module

    cannot load mock reply module: demo/mock.py

`--mock` takes either a `.py` that defines `reply(body)` (returns the reply text) or a
`.md` whose entire content **is** the reply. A `.py` without a `reply` function, or a
path that does not exist, fails here.
