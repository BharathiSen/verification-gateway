"""The one LLM: Anthropic Claude (Haiku 5.5), called with stdlib urllib only.

call_claude() returns {"text", "model", "input_tokens", "output_tokens",
"stop_reason", "effort"}. "model" is the name the API itself reports in its
response, not the name we asked for: the run log must show the exact model that
answered. Any problem (no key, HTTP error, timeout, empty answer, refusal,
cut-off answer) raises LLMError, so the caller records "no answer" and nothing
is ever repaired or hidden.

Raw HTTP instead of the SDK: root's python3 (needed by Mininet) has no pip
packages, and every request field stays visible here.

The HTTP request is one function (post_json) that callers can replace, so the
offline tests never touch the network. Claude has not been run live in this
project yet; only offline tests check the request shape.
"""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

from config import (CLAUDE_EFFORT, PRICE_USD_PER_MTOK_INPUT, PRICE_USD_PER_MTOK_OUTPUT)

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

DEFAULT_MODEL = "claude-haiku-5-5"
# .env can override the id, because model catalogues change (ANTHROPIC_MODEL).
KEY_NAME = "ANTHROPIC_API_KEY"
ENV_KEYS = (KEY_NAME, "ANTHROPIC_MODEL")
TIMEOUT_S = 60
# Long enough to show which limit an HTTP error refers to.
ERROR_CHARS = 600
# Room for thinking plus the answer; a cut-off answer (max_tokens) is an error.
MAX_TOKENS = 16000


class LLMError(Exception):
    pass


def load_env(path=ENV_FILE):
    """Read KEY=VALUE lines from .env; real environment variables win.

    A ten-line parser instead of python-dotenv, so root's python3 needs no pip.
    Values are never printed or logged anywhere.
    """
    env = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip().strip('"').strip("'")
    for key in ENV_KEYS:
        if os.environ.get(key):
            env[key] = os.environ[key]
    return env


def model_id(env):
    """The model a run asks for: ANTHROPIC_MODEL or the default."""
    return env.get("ANTHROPIC_MODEL") or DEFAULT_MODEL


def post_json(url, headers, body, timeout=TIMEOUT_S):
    """POST a JSON body, return the decoded JSON reply, or raise LLMError."""
    # An explicit User-Agent: some API front ends reject urllib's default one.
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "verifix/0.1", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        # Keep the provider's error message (credit, retired model...) for the log.
        body = e.read().decode(errors="replace")[:ERROR_CHARS]
        raise LLMError(f"HTTP {e.code}: {body}") from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise LLMError(f"{type(e).__name__}: {e}") from None


def cost_usd(input_tokens, output_tokens):
    """Estimated bill of one call from the API's token counts (None counts as 0).
    Why here: the batch budget and the run log use the same prices."""
    return ((input_tokens or 0) * PRICE_USD_PER_MTOK_INPUT
            + (output_tokens or 0) * PRICE_USD_PER_MTOK_OUTPUT) / 1_000_000


def call_claude(system, user, model, env, schema=None, post=post_json, effort=None):
    """One request to the Anthropic Messages API.

    Claude has no plain JSON mode, so the answer's shape is enforced with a JSON
    schema (output_config.format). No temperature or other sampling parameter:
    current Claude models reject them (400), so runs can vary. The thinking
    effort is always sent (config.CLAUDE_EFFORT unless `effort` is given, which
    only the Stage 14 pilot does) so a run does not depend on a default that may
    change; it is recorded with every answer.
    """
    key = env.get(KEY_NAME)
    if not key:
        raise LLMError(f"no {KEY_NAME}")
    effort = effort or CLAUDE_EFFORT
    body = {"model": model, "max_tokens": MAX_TOKENS, "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {"effort": effort}}
    if schema:
        body["output_config"]["format"] = {"type": "json_schema", "schema": schema}
    # Key in a header, not the URL, so it never shows up in error text.
    reply = post("https://api.anthropic.com/v1/messages",
                 {"x-api-key": key, "anthropic-version": "2026-10-21"}, body)
    try:
        # content also holds thinking blocks; only text blocks are the answer.
        text = "".join(b.get("text", "") for b in reply["content"] if b.get("type") == "text")
    except (KeyError, TypeError, AttributeError):
        raise LLMError(f"unexpected Anthropic reply: {str(reply)[:ERROR_CHARS]}") from None
    usage = reply.get("usage") or {}
    # output_tokens includes thinking tokens; both counts are what the run cost.
    tokens = {"input_tokens": usage.get("input_tokens"),
              "output_tokens": usage.get("output_tokens")}
    stop = reply.get("stop_reason")
    spent = f"input {tokens['input_tokens']}, output {tokens['output_tokens']} tokens"
    # These two are checked before the empty text: a refusal or a cut-off answer
    # is the model's behaviour and must be named as such, not as "empty".
    if stop == "refusal":
        raise LLMError(f"refusal: the model declined to answer ({spent})")
    if stop == "max_tokens":
        raise LLMError(f"max_tokens: answer cut off at {MAX_TOKENS} tokens ({spent})")
    if not text:
        raise LLMError(f"empty Anthropic answer (stop_reason {stop}; {spent})")
    return {"text": text, "model": reply.get("model", "?"), **tokens,
            "stop_reason": stop, "effort": effort}
