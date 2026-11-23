"""P7 — the gate: the acceptance step that BLOCKS.

A project may require that a build PROVE itself before the loop advances. Set
`gate_command` in the project config; a non-zero exit REFUSES the run — the task
stays queued and a FAILURE is recorded, and the loop does not advance. That is
what makes a gate load-bearing instead of a report.

`verify_command` is the softer sibling: it runs the project's own record checker
after a run that wrote a file and merely corrects the record — it does not block.
Both are deterministic and project-owned: nothing about the artifact is assumed
here, the project's command decides and its exit code is the verdict. No model is
ever asked to judge its own output.

Commands run **without a shell** (`shell=False`), so a token carrying a shell
metacharacter (`; | & < > $ % ^` or a backtick) is REFUSED, not passed through as
an argument. Every path-shaped argument must resolve inside `allowed_dirs`.
"""
from __future__ import annotations

import os
import shlex
import subprocess

from .config import Project
from .util import log

# A token containing one of these is REFUSED, never reinterpreted: no shell is
# involved, so `;` and `>` are inert anyway — but a command that meant a pipeline
# must be told, not silently handed a junk argument.
RUN_META = set(";|&<>`$%^")


def _same_token(got: str, want: str) -> bool:
    """`node` == `node.exe`, and case does not matter on Windows."""
    def norm(token: str) -> str:
        token = token.lower()
        return token[:-4] if token.endswith(".exe") else token
    return norm(got) == norm(want)


def _prefix_allowed(argv: list[str], allow: list[str]) -> str | None:
    """The allowlist entry this command starts with, or None."""
    for entry in allow:
        try:
            want = shlex.split(str(entry), posix=True)
        except ValueError:
            continue
        if not want or len(want) > len(argv):
            continue
        if all(_same_token(a, b) for a, b in zip(argv, want)):
            return " ".join(want)
    return None


def parse_command(project: Project, command: str,
                  extra_allow: list[str] | None = None) -> tuple[list[str] | None, str | None]:
    """`(argv, None)` when the command may run, else `(None, why not)`.

    `run_commands` holds command PREFIXES, matched token by token against the head
    of the command (`node --check`, never bare `node`, or `node -e "<anything>"`
    becomes arbitrary execution with a friendly name). A gate's or verifier's own
    command is passed through `extra_allow` so the operator can point it anywhere.
    """
    allow = ([str(x) for x in (project.cfg.get("run_commands") or [])]
             + [str(x) for x in (extra_allow or [])])
    if not allow:
        return None, "this project has no run_commands allowlist"
    text = command.strip()
    if not text:
        return None, "empty command"
    if "\n" in text or "\r" in text:
        return None, "one command per block"
    try:
        argv = shlex.split(text, posix=True)
    except ValueError as exc:
        return None, f"unparseable command: {exc}"
    if not argv:
        return None, "empty command"
    for token in argv:
        bad = RUN_META & set(token)
        if bad:
            return None, (f"{token!r} contains shell metacharacter(s) "
                          f"{''.join(sorted(bad))!r} - no shell is involved here")
    if _prefix_allowed(argv, allow) is None:
        return None, (f"{text!r} does not start with an allowlisted command "
                      f"({' / '.join(allow)})")
    for token in argv[1:]:
        if token.startswith("-"):
            continue                      # a flag, not a path
        if not any(ch in token for ch in ("/", ".")):
            continue                      # a bare word; only the program reads it
        parts = [p for p in token.replace("\\", "/").split("/") if p]
        if ".." in parts:
            return None, f"argument {token!r} may not climb out of the project"
        if token.startswith(("/", "\\")) or ":" in token:
            return None, f"argument {token!r} must be a relative path inside the project"
        if not project.path_allowed(project.dir / token):
            return None, f"argument {token!r} is outside allowed_dirs"
    return argv, None


def run_project_command(project: Project, raw: str,
                        extra_allow: list[str] | None = None) -> tuple[object, str, str | None]:
    """Run one command with cwd = the project dir.

    Returns `(code, output, refusal)`. `code` is the exit code (int), or the
    strings "timeout"/"spawn-failed". `refusal` is set (and nothing ran) when the
    command was not allowed.
    """
    argv, why = parse_command(project, raw, extra_allow=extra_allow)
    if argv is None:
        return None, "", why
    run_kwargs: dict = {}
    if os.name == "nt":
        run_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    log(f"{project.slug}: RUN {argv!r} (cwd {project.dir})")
    try:
        proc = subprocess.run(argv, cwd=str(project.dir), capture_output=True,
                              text=True, timeout=float(project.cfg["run_timeout"]),
                              shell=False, **run_kwargs)
        return proc.returncode, (proc.stdout or "") + (proc.stderr or ""), None
    except subprocess.TimeoutExpired:
        return "timeout", f"exceeded {project.cfg['run_timeout']}s", None
    except OSError as exc:
        return "spawn-failed", str(exc), None


def gate(project: Project) -> tuple[bool, str]:
    """Run the project's HARD acceptance gate.

    Returns `(accepted, message)`. A project with no `gate_command` is accepted
    with an empty message — it behaves exactly as before a gate existed.
    """
    raw = str(project.cfg.get("gate_command") or "").strip()
    if not raw:
        return True, ""
    code, out, refusal = run_project_command(project, raw, extra_allow=[raw])
    if refusal is not None:
        log(f"{project.slug}: GATE REFUSED {raw!r}: {refusal}")
        return False, f"gate command refused: {refusal}"[:200]
    ok = code == 0
    verdict = "PASS" if ok else f"REFUSED (exit {code})"
    log(f"{project.slug}: GATE exit {code}")
    first = out.strip().splitlines()
    return ok, (f"gate {verdict}: {first[0][:200]}" if first else f"gate {verdict}")


def verify(project: Project) -> str:
    """Run the project's own record checker. Non-blocking: returns a one-line note."""
    raw = str(project.cfg.get("verify_command") or "").strip()
    if not raw:
        return ""
    code, out, refusal = run_project_command(project, raw, extra_allow=[raw])
    if refusal is not None:
        log(f"{project.slug}: VERIFY REFUSED {raw!r}: {refusal}")
        return f"verify refused: {refusal}"[:200]
    if isinstance(code, int) and code != 0:
        log(f"{project.slug}: COMPLIANCE - the run's own record did not match the "
            f"live artifact; the checker corrected it (exit {code})")
    log(f"{project.slug}: VERIFY exit {code}")
    verdict = "OK" if code == 0 else f"DISAGREED (exit {code})"
    first = out.strip().splitlines()
    return (f"verify {verdict}: {first[0][:160]}" if first else f"verify {verdict}")
