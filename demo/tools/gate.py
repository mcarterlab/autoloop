# The gate: exit 0 accepts the run, non-zero REFUSES it and leaves the task queued.
import sys
from pathlib import Path

page = Path("artifacts/index.html")
if not page.is_file():
    print("gate: artifacts/index.html is missing")
    sys.exit(1)
text = page.read_text(encoding="utf-8")
if "<title>" not in text:
    print("gate: no <title>")
    sys.exit(1)
if "</html>" not in text.strip()[-40:]:
    print("gate: the page is cut off — it does not end with </html>")
    sys.exit(1)
print("gate: PASS")
sys.exit(0)
