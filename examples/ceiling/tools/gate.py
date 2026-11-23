"""The gate for examples/ceiling — it always wants the line the model never writes."""
import sys
from pathlib import Path

artifact = Path("artifacts/hello.txt")
if not artifact.is_file():
    print("gate: artifacts/hello.txt is missing")
    sys.exit(1)
if "VERSION: 2" not in artifact.read_text(encoding="utf-8"):
    print("gate: artifacts/hello.txt is missing the line: VERSION: 2")
    sys.exit(1)
print("gate: PASS")
sys.exit(0)
