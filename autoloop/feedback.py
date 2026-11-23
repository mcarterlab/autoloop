"""P8 — failure feedback: the verdict rides into the next attempt.

A retry that re-sends the same question gets the same answer, so a failed unit
reproduces its defect. Two mechanisms stop that, and both feed the model
something the loop MEASURED — a rejection it made, never an opinion:

  * `REJECT_NUDGE` — a reply that landed no `## ARTIFACT` and applied no edit is
    a FAILED attempt, not a finished one. The retry carries the model's own
    rejected reply plus this nudge, so the second attempt is a different
    question.
  * `failure_block()` — a REFUSED gate (a measured verdict) becomes a
    `### FAILED LAST TIME` block on the next attempt. The gate wrote the
    verdict; this module only carries it forward.

Nothing here invents a verdict. No verdict means the unit is asked exactly as it
was before.
"""
from __future__ import annotations

REJECT_NUDGE = """\
YOUR LAST REPLY WAS REJECTED. It landed no `## ARTIFACT` and applied no edit, so nothing on
disk changed and this run counts as NO PROGRESS. A reply that only talks is a wasted run.

Fix it in ONE reply, then stop:

1. Emit exactly one `## ARTIFACT name.ext` block the loop can write, closing it with
   `## END_ARTIFACT` on its own line.
2. End the reply with TASK_COMPLETE on its own line.

Never answer with prose alone.
"""

FAILURE_HEAD = (
    "### FAILED LAST TIME — this exact unit was already tried and REFUSED\n"
    "Measured by the gate, not an opinion. Fix this before anything else:\n"
)


def no_write_tail(text: str, limit: int = 1500) -> str:
    """A bounded tail of a reply that changed nothing, for the operator's record.

    The literal word FAILURE is scrubbed on the way in: the loop counts its own
    failures by that string appearing in `history.md`, so a model's prose must
    never be able to inflate the count and trip the brake early.
    """
    tail = (text or "").strip()
    if len(tail) > limit:
        tail = "...[truncated]...\n" + tail[-limit:]
    return tail.replace("FAILURE", "FAIL-URE")


def failure_block(verdict: str, limit: int = 2500) -> str:
    """The `### FAILED LAST TIME` block for the next attempt, or "" for no verdict."""
    text = (verdict or "").strip()
    if not text:
        return ""
    if len(text) > limit:
        text = text[:limit].rstrip() + "\n[truncated — see the verdict file]"
    return FAILURE_HEAD + text + "\n"


def with_feedback(messages: list[dict], verdict: str) -> list[dict]:
    """A copy of `messages` with the previous verdict injected just before the task.

    An empty verdict changes nothing — a fresh unit is asked exactly as before.
    The block is a system message so it sits with the other context, not in the
    user turn that carries the task itself.
    """
    block = failure_block(verdict)
    if not block:
        return list(messages)
    if not messages:
        return [{"role": "system", "content": block}]
    return list(messages[:-1]) + [{"role": "system", "content": block}] + [messages[-1]]
