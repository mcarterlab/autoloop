"""The gate for examples/nested/kid — the CHILD's own accept.

A gate is an ordinary command run with the project's directory as the cwd, so the
child is judged by its own artifact, independently of its parent.
"""
import sys
from pathlib import Path

artifact = Path("artifacts/kid.txt")
if not artifact.is_file():
    print("gate: artifacts/kid.txt is missing")
    sys.exit(1)
if "child ran" not in artifact.read_text(encoding="utf-8"):
    print("gate: artifacts/kid.txt does not say 'child ran'")
    sys.exit(1)
print("gate: PASS")
sys.exit(0)
