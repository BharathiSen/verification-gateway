"""The LLM providers (Gemini, Groq, Anthropic Claude), called with stdlib urllib only.

Every call_* returns {"text", "model"} where "model" is the name the API itself
reports in its response, not the name we asked for: the run log must show
the exact model that answered (in the Stage 4 probe, gemini-3.5-flash was
answered by "gemini-3.6-flash"). Any problem (no key, HTTP error, timeout,
empty answer) raises LLMError so the caller can record it and fall back.

Raw HTTP instead of the providers' SDKs: root's python3 (needed by Mininet)
has no pip packages, and every request field stays visible here.

The HTTP request is one function (post_json) that callers can replace, so the
offline tests never touch the network.
"""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

# Model slots a run can choose: name -> (provider, .env variable, default id).
# A and B: two Gemini sizes of one generation (Stage 4). groq and claude: two
# more model families for per-model results (user decision after Gemini model
# A ran out of quota). .env overrides the ids, because model catalogues change.
MODEL_SLOTS = {
    "A": ("gemini", "GEMINI_MODEL_A", "gemini-3.5-flash"),
    "B": ("gemini", "GEMINI_MODEL_B", "gemini-3.5-flash-lite"),
    "groq": ("groq", "GROQ_MODEL", "openai/gpt-oss-120b"),
    "claude": ("anthropic", "ANTHROPIC_MODEL", "claude-haiku-5-5"),
}
# ANTHROPIC_API_KEY is the standard name; CLAUDE_API_KEY is accepted because
# that is the name already used in this repo's .env.
KEY_NAMES = {"gemini": ("GEMINI_API_KEY",), "groq": ("GROQ_API_KEY",),
             "anthropic": ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY")}
ENV_KEYS = tuple(k for ks in KEY_NAMES.values() for k in ks) + \
    tuple(v for _, v, _ in MODEL_SLOTS.values())
# gemini-3.5-flash took ~24 s for a one-line prompt in the probe, so 30 s
# would time out on the real prompt; 60 s still bounds a demo run.
TIMEOUT_S = 60
# Long enough to show which quota a 429 refers to (300 cut it off in Stage 7).
ERROR_CHARS = 600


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


def configured_models(env):
    """The two Gemini models of Stage 4: [A, B], from .env or defaults."""
    return [resolve(slot, env)[1] for slot in ("A", "B")]


def resolve(model, env):
    """(provider, model id) for a slot name ("A", "groq"...), "provider:id",
    or a bare id, which means Gemini (as in Stages 4-7)."""
    if model in MODEL_SLOTS:
        provider, var, default = MODEL_SLOTS[model]
        return provider, env.get(var) or default
    provider, sep, mid = str(model).partition(":")
    return (provider, mid) if sep and provider in KEY_NAMES else ("gemini", model)


def _key(provider, env):
    key = next((env[k] for k in KEY_NAMES[provider] if env.get(k)), None)
    if not key:
        raise LLMError(f"no {' or '.join(KEY_NAMES[provider])}")
    return key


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
        # Keep the provider's error message (quota, retired model...) for the log.
        body = e.read().decode(errors="replace")[:ERROR_CHARS]
        raise LLMError(f"HTTP {e.code}: {body}") from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise LLMError(f"{type(e).__name__}: {e}") from None


def call_llm(provider, system, user, model, env, schema=None, post=post_json):
    """One request to one provider. `schema` is used only where the API needs
    one to return JSON (Anthropic); Gemini and Groq have a plain JSON mode."""
    fn = {"gemini": call_gemini, "groq": call_groq, "anthropic": call_anthropic}[provider]
    return fn(system, user, model, env, schema=schema, post=post)


def call_gemini(system, user, model, env, schema=None, post=post_json):
    key = _key("gemini", env)
    reply = post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                 # Key in a header, not the URL, so it never shows up in error text.
                 {"x-goog-api-key": key},
                 {"systemInstruction": {"parts": [{"text": system}]},
                  "contents": [{"role": "user", "parts": [{"text": user}]}],
                  # JSON mode asks the API for bare JSON, so we never have to
                  # strip markdown fences or otherwise "repair" the answer.
                  "generationConfig": {"temperature": 0,
                                       "responseMimeType": "application/json"}})
    try:
        parts = reply["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts)
    except (KeyError, IndexError, TypeError):
        raise LLMError(f"unexpected Gemini reply: {str(reply)[:ERROR_CHARS]}") from None
    if not text:
        raise LLMError("empty Gemini answer")
    return {"text": text, "model": reply.get("modelVersion", "?")}


def call_groq(system, user, model, env, schema=None, post=post_json):
    """Groq's OpenAI-compatible chat endpoint, with its JSON mode."""
    key = _key("groq", env)
    try:
        reply = post("https://api.groq.com/openai/v1/chat/completions",
                     {"Authorization": f"Bearer {key}"},
                     {"model": model, "temperature": 0,
                      "response_format": {"type": "json_object"},
                      "messages": [{"role": "system", "content": system},
                                   {"role": "user", "content": user}]})
    except LLMError as e:
        # Groq rejects an answer that is not valid JSON with HTTP 400
        # json_validate_failed. That is the model's own wrong answer, not an
        # outage, so it is returned as the answer (validate() then marks it
        # invalid -> ESCALATE, counted against the model) instead of letting
        # the stub answer and hide the model error.
        if "json_validate_failed" in str(e):
            return {"text": str(e), "model": model}
        raise
    try:
        text = reply["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise LLMError(f"unexpected Groq reply: {str(reply)[:ERROR_CHARS]}") from None
    if not text:
        raise LLMError("empty Groq answer")
    return {"text": text, "model": reply.get("model", "?")}


def call_anthropic(system, user, model, env, schema=None, post=post_json):
    """Anthropic Messages API. Claude has no plain JSON mode, so JSON output is
    requested with the answer's schema (output_config.format). No temperature:
    current Claude models reject sampling parameters (400), so runs can vary.
    Thinking stays at the model default (adaptive); effort is set explicitly
    so the log does not depend on a default that may change."""
    key = _key("anthropic", env)
    body = {"model": model, "max_tokens": 16000, "system": system,
            "messages": [{"role": "user", "content": user}],
            "output_config": {"effort": "medium"}}
    if schema:
        body["output_config"]["format"] = {"type": "json_schema", "schema": schema}
    reply = post("https://api.anthropic.com/v1/messages",
                 {"x-api-key": key, "anthropic-version": "2026-10-21"}, body)
    try:
        # content also holds thinking blocks; only text blocks are the answer.
        text = "".join(b.get("text", "") for b in reply["content"] if b.get("type") == "text")
    except (KeyError, TypeError):
        raise LLMError(f"unexpected Anthropic reply: {str(reply)[:ERROR_CHARS]}") from None
    if not text:
        raise LLMError(f"empty Anthropic answer (stop_reason {reply.get('stop_reason')})")
    return {"text": text, "model": reply.get("model", "?")}
