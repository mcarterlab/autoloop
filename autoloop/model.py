"""P4 — the model call: one request body, two routes.

There is exactly one place that shapes a request (`build_body`) and one place
that sends it (`chat`). Keeping them separate is what makes the routing rule — an
Ollama extension goes only to a local endpoint, a cloud server gets plain OpenAI
JSON — testable without a server.

A cloud endpoint with no reachable key is refused *before* the call. A localhost
endpoint that is merely *labelled* cloud (a test rig) does not need one.
"""
from __future__ import annotations

from urllib.parse import urlparse

import requests

from .config import LOCAL_HOSTS, Project, provider_of, resolve_api_key
from .util import log


def build_body(project: Project, messages: list[dict], model: str | None = None,
               max_tokens: int | None = None) -> dict:
    """The request body for one call."""
    cfg = project.cfg
    think = bool(cfg["think"])
    host = (urlparse(str(cfg["endpoint"])).hostname or "").lower()
    is_local_endpoint = host in LOCAL_HOSTS
    body = {
        "model": model or cfg["model"],
        "messages": messages,
        "temperature": float(cfg["temperature"]),
        "max_tokens": int(max_tokens or cfg["max_tokens"]),
        "stream": False,
    }
    # `think` and `reasoning_effort` are Ollama extensions. Cloud servers reject
    # them (a Nous free SKU 400s on reasoning_effort "none": reasoning is mandatory
    # there), so they are only sent to a local endpoint unless the config asks for
    # them explicitly.
    effort = cfg.get("reasoning_effort")
    if is_local_endpoint:
        body["think"] = think
        body["reasoning_effort"] = effort or ("none" if not think else None)
        if body["reasoning_effort"] is None:
            body.pop("reasoning_effort")
    elif effort:
        body["reasoning_effort"] = effort
    keep = cfg.get("keep_alive")
    if keep is not None and is_local_endpoint:
        # Seconds (int) or a duration string; 0 unloads right after the call,
        # -1 pins it. Only Ollama understands this.
        body["keep_alive"] = keep
    extra = cfg.get("extra_body") or {}
    if isinstance(extra, dict):
        body.update(extra)
    return body


def chat(project: Project, messages: list[dict], model: str | None = None,
         max_tokens: int | None = None) -> tuple[str, dict]:
    """One completion. Returns (text, meta); raises on any failure.

    The caller owns retries — this function makes exactly one attempt, so the
    retry policy lives in the loop, not in two places.
    """
    cfg = project.cfg
    url = str(cfg["endpoint"]).rstrip("/") + "/chat/completions"
    body = build_body(project, messages, model=model, max_tokens=max_tokens)
    host = (urlparse(str(cfg["endpoint"])).hostname or "").lower()
    is_local_endpoint = host in LOCAL_HOSTS
    headers = {"Content-Type": "application/json"}
    key, source = resolve_api_key(cfg)
    if key:
        headers["Authorization"] = "Bearer " + key
    elif provider_of(cfg) == "cloud" and not is_local_endpoint:
        # Guard a REAL cloud call without credentials.
        names = cfg.get("api_key_env") or ["api_key_env"]
        raise RuntimeError(
            "no API key found for a cloud endpoint; set one of: "
            + ", ".join(str(n) for n in names))

    resp = requests.post(url, headers=headers, json=body, timeout=float(cfg["timeout"]))
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:400]}")
    data = resp.json()
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"malformed API response: {exc}") from exc
    usage = data.get("usage") or {}
    return (message.get("content") or ""), {
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "key_source": source,
    }
