"""The stub model for examples/nested — one endpoint answers BOTH projects.

The only thing the stub needs to tell the two apart is the `SUBLOOP:` directive:
the parent's task carries it, the child's does not. So the parent writes
parent.txt and the child writes kid.txt. No model, no network.
"""
import json

PARENT = (
    "## ARTIFACT parent.txt\n"
    "parent ran\n"
    "## END_ARTIFACT\n"
    "TASK_COMPLETE\n"
)
CHILD = (
    "## ARTIFACT kid.txt\n"
    "child ran\n"
    "## END_ARTIFACT\n"
    "TASK_COMPLETE\n"
)


def reply(body):
    return PARENT if "SUBLOOP" in json.dumps(body) else CHILD
