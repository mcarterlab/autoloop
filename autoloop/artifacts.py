"""P5 — artifacts: the write contract, and the name allowlist.

A run's product is files. It emits them as text blocks:

    ## ARTIFACT name.ext
    <body>
    ## END_ARTIFACT

The name is RELATIVE to the project's `artifacts/` directory, and every component
is held to `^[A-Za-z0-9._-]+$` — no `..`, no leading dot, no leading slash, no
drive letter, no backslash, and a blocked extension set. A `/` may separate
components, so one run can lay down a real folder skeleton (`src/index.html`).
A bad name writes nothing and is logged; it never reaches the disk.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

from .config import Project
from .util import atomic_write, log

ARTIFACT_RE = re.compile(
    r"^## ARTIFACT[\t ]+([\S]+)[\t ]*\r?\n(.*?)^## END_ARTIFACT[\t ]*$",
    re.MULTILINE | re.DOTALL,
)
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
BLOCKED_EXT = {
    ".exe", ".bat", ".cmd", ".ps1", ".js",
    ".vbs", ".dll", ".scr", ".com", ".msi", ".jar",
}


def validate_artifact_name(name: str) -> str | None:
    """None when the name is safe, else the reason it is refused."""
    if not name or name != name.strip():
        return "empty or padded filename"
    parts = name.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            return f"unsafe path component {part!r}"
        if not NAME_RE.match(part):
            return f"component {part!r} fails allowlist ^[A-Za-z0-9._-]+$"
        if part.startswith("."):
            return f"component {part!r} has a leading dot"
    suffix = Path(parts[-1]).suffix.lower()
    if suffix in BLOCKED_EXT:
        return f"blocked extension {suffix}"
    return None


def extract_artifacts(text: str) -> list[tuple[str, str]]:
    return [(m.group(1).strip(), m.group(2)) for m in ARTIFACT_RE.finditer(text)]


def strip_artifacts_prefix(project: Project, name: str) -> str:
    """A block name is relative to artifacts/. A model that writes `artifacts/...`
    anyway would nest into `artifacts/artifacts/...` and land nothing, so the
    engine tolerates the slip and says so."""
    if name.startswith("artifacts/"):
        log(f"{project.slug}: {name!r} carries an 'artifacts/' prefix — "
            f"treated as relative to artifacts/")
        return name[len("artifacts/"):]
    return name


def write_artifacts(project: Project, pairs: list[tuple[str, str]]) -> list[str]:
    """Write each accepted block; return the names that landed."""
    project.artifacts.mkdir(parents=True, exist_ok=True)
    written = []
    for name, body in pairs:
        name = strip_artifacts_prefix(project, name)
        problem = validate_artifact_name(name)
        if problem is not None:
            log(f"{project.slug}: REJECTED artifact {name!r}: {problem}")
            continue
        target = project.artifacts / name
        if not project.path_allowed(target):
            log(f"{project.slug}: REJECTED artifact {name!r}: outside allowed_dirs")
            continue
        # A subpath stays under artifacts/; atomic_write creates the parent, so say
        # so in the log — a new folder appearing should never be a surprise.
        parent = target.parent
        if not parent.exists():
            log(f"{project.slug}: artifact {name!r} created directory "
                f"{parent.relative_to(project.artifacts).as_posix()!r}")
        atomic_write(target, body if body.endswith("\n") else body + "\n")
        written.append(name)
    return written


def artifact_digests(project: Project, written: list[str]) -> dict[str, str]:
    """{name: sha1 of the bytes on disk} for the artifacts a run just wrote."""
    digests: dict[str, str] = {}
    for name in written or []:
        try:
            data = (project.artifacts / name).read_bytes()
        except OSError:
            continue
        digests[name] = hashlib.sha1(data).hexdigest()
    return digests
