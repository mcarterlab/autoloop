"""P6 — the verifier: the deterministic checks that decide a build is whole.

This is the step between a finished build and a promotion. The loop writes an
artifact and verifies nothing; this harness decides whether a build is even
structurally a candidate, before a human (or the gate) grades its `done_when`.

    python -m autoloop.verify --file artifacts/src/index.html
    python -m autoloop.verify --file artifacts/src/index.html --input artifacts/src/index.html.prev
    python -m autoloop.verify --file artifacts/src/index.html --rules gate_rules.json --json

Exit 0 = PASS, 1 = FAIL, 2 = the artifact does not exist.

Two families of check:

1. **Static checks** — mechanical, stdlib only, no browser. They catch the one
   failure the loop cannot see: a file cut off mid-write. Balanced delimiters,
   ends `</html>`, no `fetch`, no external URL, no `type="module"`, the line
   ceiling, no `<script src>`, no `Math.random` (the determinism rule), and no
   ad-SDK string.

2. **The echo check** — a retry handed the current build and asked to re-emit it
   can land BYTE-IDENTICAL to its input, which the loop's "did it write?" veto
   cannot tell from work. Pass `--input <the file the run was handed>` and an
   artifact equal to it is a FAIL that names the reason, not a silent stall.

**A harness must not carry one project's contract.** Which checks run, and the
ceiling they run against, come from a rules mapping overridable per project with
`--rules <json>`. A check the rules disable is OMITTED from the report, never
shown green — a skipped check must never read as a pass.

A PASS here means "structurally whole". It is NOT a verdict on the slice.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

# The line ceiling is one number that moves with a project's output budget. 800 is
# the measured default for the single-file web artifact this harness grew up on:
# 800 lines is ~10.5k tokens, inside a 12k completion budget with headroom.
LINE_CEILING = 800

AD_MARKERS = (
    "crazygames", "poki", "adsbygoogle", "googletag", "adbreak",
    "window.ads", "adsdk", "gamepix", "y8.com", "adcash",
)

DEFAULT_RULES: dict = {
    "require_ends_html": True,          # artifact must end </html>
    "line_ceiling": LINE_CEILING,       # 0 disables the ceiling check
    "balanced_delimiters": True,        # braces / parens / brackets
    "no_fetch": True,
    "no_xhr_or_socket": True,
    "no_module": True,
    "no_script_src": True,
    "no_math_random": True,             # the determinism rule
    "no_external_url": True,
    "no_ad_code": True,
    "ad_markers": list(AD_MARKERS),
    "no_duplicate_definitions": True,
}


def load_rules(path) -> dict:
    """Rules merged over the defaults from a JSON file, or {} when absent/unreadable."""
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - a bad rules file is a warning, not a crash
        print(f"WARNING: could not read rules file {path}: {exc}", file=sys.stderr)
        return {}
    return data if isinstance(data, dict) else {}


def strip_js(text: str) -> str:
    """Code with comments and string/template contents removed, delimiters kept.

    A heuristic, not a parser: it makes `{`/`(`/`[` counts meaningful on a file
    truncated mid-write. Regex literals are not modelled, so a regex carrying an
    unbalanced bracket can false-positive — which is why the check reports the
    counts, so a human can see it.
    """
    out = []
    i, n = 0, len(text)
    state = None  # None | 'line' | 'block' | "'" | '"' | '`'
    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if state is None:
            if c == "/" and nxt == "/":
                state = "line"; i += 2; continue
            if c == "/" and nxt == "*":
                state = "block"; i += 2; continue
            if c in ("'", '"', "`"):
                state = c; out.append(" "); i += 1; continue
            out.append(c); i += 1; continue
        if state == "line":
            if c == "\n":
                state = None; out.append(c)
            i += 1; continue
        if state == "block":
            if c == "*" and nxt == "/":
                state = None; i += 2; continue
            i += 1; continue
        # inside a string/template literal
        if c == "\\":
            i += 2; continue
        if c == state:
            state = None; i += 1; continue
        i += 1
    return "".join(out)


def _balanced(code: str, open_ch: str, close_ch: str) -> tuple[int, int]:
    return code.count(open_ch), code.count(close_ch)


def check_static(text: str, rules: dict | None = None) -> list[dict]:
    """Every static check as {name, ok, detail}. Order is the report's order.

    A check disabled by the rules is OMITTED rather than reported green.
    """
    r = {**DEFAULT_RULES, **(rules or {})}
    checks: list[dict] = []
    code = strip_js(text)
    lines = text.count("\n") + (0 if text.endswith("\n") else 1)

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    stripped = text.rstrip()
    if r.get("require_ends_html", True):
        add("ends_html", stripped.endswith("</html>"),
            "ends with </html>" if stripped.endswith("</html>")
            else "last 24 chars: " + repr(stripped[-24:]))

    try:
        ceiling = int(r.get("line_ceiling", LINE_CEILING) or 0)
    except (TypeError, ValueError):
        ceiling = LINE_CEILING
    if ceiling > 0:
        add("line_ceiling", lines <= ceiling, f"{lines} lines (ceiling {ceiling})")

    if r.get("balanced_delimiters", True):
        for name, op, cl in (("balanced_braces", "{", "}"),
                             ("balanced_parens", "(", ")"),
                             ("balanced_brackets", "[", "]")):
            a, b = _balanced(code, op, cl)
            add(name, a == b, f"{a} {op} / {b} {cl}")

    for name, pat, label in (
        ("no_fetch", r"\bfetch\s*\(", "fetch("),
        ("no_xhr_or_socket", r"\b(XMLHttpRequest|WebSocket|EventSource)\b",
         "XMLHttpRequest/WebSocket/EventSource"),
        ("no_module", r"""type\s*=\s*["']module["']""", 'type="module"'),
        ("no_script_src", r"<script[^>]*\bsrc\s*=", "<script src>"),
        ("no_math_random", r"\bMath\s*\.\s*random\s*\(", "Math.random("),
    ):
        if not r.get(name, True):
            continue
        m = re.search(pat, text)
        add(name, m is None, "none" if m is None else f"found at offset {m.start()}")

    if r.get("no_external_url", True):
        urls = re.findall(r"(?:https?:)?//[^\s\"'<>)]+", text)
        add("no_external_url", not urls,
            "none" if not urls else f"{len(urls)}: " + ", ".join(sorted(set(urls))[:4]))

    if r.get("no_ad_code", True):
        markers = [str(x).lower() for x in (r.get("ad_markers") or AD_MARKERS)]
        hits = sorted({w for w in markers if w and w in text.lower()})
        add("no_ad_code", not hits, "none" if not hits else "markers: " + ", ".join(hits))

    if r.get("no_duplicate_definitions", True):
        counts: dict = {}
        for _name in re.findall(
                r"(?m)^(?:async\s+)?(?:function|class|const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)",
                code):
            counts[_name] = counts.get(_name, 0) + 1
        dupes = sorted(n for n, c in counts.items() if c > 1)
        add("no_duplicate_definitions", not dupes,
            "none" if not dupes else "duplicated top-level names: "
            + ", ".join(f"{n} x{counts[n]}" for n in dupes))

    return checks


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def check_echo(artifact: Path, prev: Path | None) -> dict | None:
    """An artifact byte-identical to the file the run was handed did no work."""
    if prev is None:
        return None
    if not prev.exists():
        return {"name": "not_echoed", "ok": False,
                "detail": f"--input {prev} does not exist"}
    a, b = sha256_file(artifact), sha256_file(prev)
    return {"name": "not_echoed", "ok": a != b,
            "detail": "artifact differs from the input it was handed" if a != b
            else f"ECHOED: byte-identical to {prev} (sha256 {a[:12]}) -- this run "
                 f"wrote its own input back and did no work"}


def verify(artifact: Path, prev: Path | None = None,
           rules: dict | None = None) -> dict:
    """Run every check on one artifact and return the report."""
    text = artifact.read_text(encoding="utf-8", errors="replace")
    checks = check_static(text, rules)
    echo = check_echo(artifact, prev)
    if echo is not None:
        checks = checks + [echo]
    ok = all(c["ok"] for c in checks)
    return {
        "artifact": str(artifact),
        "bytes": len(text.encode("utf-8")),
        "lines": text.count("\n") + (0 if text.endswith("\n") else 1),
        "sha256": sha256_file(artifact),
        "rules": {**DEFAULT_RULES, **(rules or {})},
        "checks": checks,
        "verdict": "PASS" if ok else "FAIL",
        "ok": ok,
    }


def print_human(rep: dict) -> None:
    print(f"{rep['verdict']}: {rep['artifact']} "
          f"({rep['lines']} lines, {rep['bytes']} bytes, sha256 {rep['sha256'][:12]})")
    for c in rep["checks"]:
        print(f"  [{'ok ' if c['ok'] else 'FAIL'}] {c['name']}: {c['detail']}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify one build artifact.")
    ap.add_argument("--file", required=True, help="the artifact to verify")
    ap.add_argument("--input", default=None,
                    help="the file the run was handed -- an artifact equal to it is an ECHO")
    ap.add_argument("--rules", default=None,
                    help="JSON file overriding which static checks run; omitted keys keep the default")
    ap.add_argument("--json", action="store_true", help="print the report as JSON")
    args = ap.parse_args(argv)

    artifact = Path(args.file)
    if not artifact.is_file():
        print(f"REFUSED: no such artifact: {artifact}", file=sys.stderr)
        return 2

    rep = verify(artifact,
                 prev=Path(args.input) if args.input else None,
                 rules=load_rules(args.rules))

    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print_human(rep)
        failed = [c["detail"] for c in rep["checks"] if not c["ok"]]
        if failed:
            print("--- verdict: FAIL ---", file=sys.stderr)
            for f in failed:
                print("  " + f, file=sys.stderr)
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
