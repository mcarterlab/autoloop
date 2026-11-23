"""The stub model for examples/feedback.

It answers DIFFERENTLY once the gate's verdict is in the messages: only when it
sees `FAILED LAST TIME` does it write the line the gate asked for. That is the whole
point of the example — the refusal is fed forward and changes the next attempt.
"""
import json

BROKEN = (
    "## ARTIFACT hello.txt\n"
    "hello, autoloop\n"
    "## END_ARTIFACT\n"
    "TASK_COMPLETE\n"
)
FIXED = (
    "## ARTIFACT hello.txt\n"
    "hello, autoloop\n"
    "VERSION: 2\n"
    "## END_ARTIFACT\n"
    "TASK_COMPLETE\n"
)


def reply(body):
    return FIXED if "FAILED LAST TIME" in json.dumps(body) else BROKEN
