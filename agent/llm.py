"""The LLM provider (Gemini), called with stdlib urllib only.

call_gemini returns {"text", "model"} where "model" is the name the API itself
reports in its response, not the name we asked for: the run log must show
the exact model that answered (in the Stage 4 probe, gemini-3.5-flash was
answered by "gemini-3.6-flash"). Any problem (no key, HTTP error, timeout,
empty answer) raises LLMError so the caller can record it and fall back.

The HTTP request is one function (post_json) that callers can replace, so the
offline tests never touch the network.
"""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

# Two models of one generation and two sizes, so per-model results compare
# "bigger vs smaller" (both answered the live probe; pro models got 429
# quota on this key). .env overrides them, because model catalogues change.
DEFAULT_MODELS = {"GEMINI_MODEL_A": "gemini-3.5-flash", "GEMINI_MODEL_B": "gemini-3.5-flash-lite"}
ENV_KEYS = ("GEMINI_API_KEY", *DEFAULT_MODELS)
# gemini-3.5-flash took ~24 s for a one-line prompt in the probe, so 30 s
# would time out on the real prompt; 60 s still bounds a demo run.
TIMEOUT_S = 60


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
    """The two models a run can choose from: [A, B], from .env or defaults."""
    return [env.get(k) or default for k, default in DEFAULT_MODELS.items()]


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
        raise LLMError(f"HTTP {e.code}: {e.read().decode(errors='replace')[:300]}") from None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise LLMError(f"{type(e).__name__}: {e}") from None


def call_gemini(system, user, model, env, post=post_json):
    key = env.get("GEMINI_API_KEY")
    if not key:
        raise LLMError("no GEMINI_API_KEY")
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
        raise LLMError(f"unexpected Gemini reply: {str(reply)[:300]}") from None
    if not text:
        raise LLMError("empty Gemini answer")
    return {"text": text, "model": reply.get("modelVersion", "?")}
