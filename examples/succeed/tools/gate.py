"""The gate for examples/succeed — passes when the artifact carries the marker line.

A gate is an ordinary command: exit 0 accepts the run, non-zero REFUSES it and
leaves the task queued. It is run with this project's directory as the cwd.
"""
import sys
from pathlib import Path

artifact = Path("artifacts/hello.txt")
if not artifact.is_file():
    print("gate: artifacts/hello.txt is missing")
    sys.exit(1)
if "hello, autoloop" not in artifact.read_text(encoding="utf-8"):
    print("gate: artifacts/hello.txt does not say 'hello, autoloop'")
    sys.exit(1)
print("gate: PASS")
sys.exit(0)
