"""The gate for examples/nested (the parent) — passes when its own artifact is right.

The parent's gate judges the PARENT's artifact. The child's gate is separate and
judges the child's; a child that fails is surfaced into the parent's next attempt,
but the parent is never refused on the child's behalf.
"""
import sys
from pathlib import Path

artifact = Path("artifacts/parent.txt")
if not artifact.is_file():
    print("gate: artifacts/parent.txt is missing")
    sys.exit(1)
if "parent ran" not in artifact.read_text(encoding="utf-8"):
    print("gate: artifacts/parent.txt does not say 'parent ran'")
    sys.exit(1)
print("gate: PASS")
sys.exit(0)
