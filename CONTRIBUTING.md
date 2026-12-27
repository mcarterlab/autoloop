# Contributing

This is a small engine with a strong idea about what it is: **one behaviour per commit,
each pinned by a test that runs with no model and no network.** That shape is the
contribution guide.

## Before you send anything

    python -m venv .venv
    .venv/Scripts/python -m pip install -r requirements.txt     # Windows
    .venv/bin/python -m pip install -r requirements.txt          # macOS / Linux
    .venv/Scripts/python -m unittest discover -s tests

The suite must be green, and it must stay model-free: if your change needs an LLM to
test, test the part around the LLM instead (that is what `mock.py` and the stub endpoint
are for). Tests live next to the behaviour they pin: `tests/test_<module>.py`.

## What a good change looks like

- **One behaviour, one commit, one test.** Commit subject in the existing style:
  `P13: <the behaviour>`, or `docs: …` / `fix: …` for something that is not a phase.
- **Explain the refusal, not just the rule.** This codebase is full of deliberate
  refusals (blank spec, unpaused child, unknown config key, unsafe artifact name). If you
  add one, say why in the message it prints and in the commit body.
- **No new dependency without an argument.** Two today: `requests`, `PyYAML`. Everything
  else is stdlib.
- **Don't widen the contract silently.** A config key must be read by something, or it
  must not exist.

## Docs are part of the change

`docs/config.md` is the contract; if you add or drop a config key, update it in the same
commit. `README.md`'s phase table is the commit list — if you add a phase, add its row.

`docs/first-project.md` is checked, not trusted: `.github/workflows/walkthrough.yml`
rebuilds the walkthrough's project on a clean runner and asserts the three outcomes the
doc prints (the accepted run, the three refusals carrying the gate's verdict, the cap
writing `BLOCKED`). Change the engine's steps or the doc's steps and that job tells you —
a red walkthrough means the doc has started lying. It also re-captures the terminal
transcript the doc quotes: dispatch it from the Actions tab and download the artifact.

## Reporting a bug

Include: what you ran, the project's `config.yaml`, the loop's output, and whether you
used a real endpoint or `--mock`. A minimum reproduction is usually a five-line project —
`examples/succeed` copied and edited is a good starting point.

## Security

Do not open a public issue with a credentials problem. Mail the address in the git log
instead. Never include a key, token or `.env` content in an issue or a PR.
