"""The stub model for examples/succeed.

It answers with one `## ARTIFACT` block — the shape the loop's system prompt asks
for. No model, no network: this module is served by `autoloop.mock`.
"""
REPLY = (
    "## ARTIFACT hello.txt\n"
    "hello, autoloop\n"
    "## END_ARTIFACT\n"
    "TASK_COMPLETE\n"
)
