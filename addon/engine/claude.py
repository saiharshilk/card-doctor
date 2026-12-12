"""A small client for the Claude Messages API.

This calls the HTTP API directly with the standard library instead of the
official `anthropic` SDK. An Anki add-on ships as a plain zip with no
installer, and the SDK depends on compiled packages that differ per
operating system, so it can't be bundled reliably.
"""

from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"
RETRY_STATUSES = {429, 500, 502, 503, 504, 529}

# transport(url, headers, body_bytes, timeout) -> (status, body_bytes, headers)
Transport = Callable[[str, dict, bytes, float], "tuple[int, bytes, dict]"]


class ClaudeError(Exception):
    """A problem talking to Claude, with a message fit to show the learner."""


class ClaudeRefused(ClaudeError):
    pass


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi  # bundled with some Anki builds

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def urllib_transport(url: str, headers: dict, body: bytes, timeout: float):
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=_ssl_context()) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as err:
        return err.code, err.read(), dict(err.headers or {})
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        reason = getattr(err, "reason", err)
        raise ClaudeError(f"Couldn't reach Claude: {reason}. Check your internet connection.") from err


def _error_message(status: int, body: bytes) -> str:
    try:
        detail = json.loads(body)["error"]["message"]
    except (ValueError, KeyError, TypeError):
        detail = body[:200].decode("utf-8", "replace")
    if status == 401:
        return "Your Anthropic API key was rejected. Check it in Card Doctor's settings."
    if status == 403:
        return f"This API key isn't allowed to use that model ({detail})."
    if status == 404:
        return f"Model not found. Check the model name in Card Doctor's settings ({detail})."
    if status == 429:
        return "Rate limited by Anthropic. Wait a minute and try again."
    if status in (500, 502, 503, 504, 529):
        return "Claude is busy right now. Try again in a minute."
    return f"Claude returned an error ({status}): {detail}"


def ask_json(
    *,
    api_key: str,
    system: str,
    user: str,
    schema: dict,
    model: str = DEFAULT_MODEL,
    effort: str = DEFAULT_EFFORT,
    max_tokens: int = 16000,
    timeout: float = 180,
    retries: int = 2,
    transport: Transport = urllib_transport,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Send one request and return the reply parsed as JSON matching `schema`."""
    if not api_key:
        raise ClaudeError("Add your Anthropic API key in Card Doctor's settings first.")
    body = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": [{"role": "user", "content": user}],
        "output_config": {
            "effort": effort,
            "format": {"type": "json_schema", "schema": schema},
        },
        # If a safety check declines the request, let the API retry it on a
        # suitable fallback model instead of failing.
        "fallbacks": "default",
    }
    headers = {
        "content-type": "application/json",
        "x-api-key": api_key,
        "anthropic-version": API_VERSION,
        "anthropic-beta": FALLBACK_BETA,
    }
    payload = json.dumps(body).encode()

    for attempt in range(retries + 1):
        status, raw, resp_headers = transport(API_URL, headers, payload, timeout)
        if status == 200:
            break
        if status in RETRY_STATUSES and attempt < retries:
            retry_after = resp_headers.get("retry-after") or resp_headers.get("Retry-After")
            try:
                wait = min(float(retry_after), 30.0)
            except (TypeError, ValueError):
                wait = 2.0 * (attempt + 1)
            sleep(wait)
            continue
        raise ClaudeError(_error_message(status, raw))

    try:
        message = json.loads(raw)
    except ValueError as err:
        raise ClaudeError("Claude sent a reply that couldn't be read.") from err

    stop = message.get("stop_reason")
    if stop == "refusal":
        raise ClaudeRefused("Claude declined to work on this card.")
    if stop == "max_tokens":
        raise ClaudeError("Claude's answer was cut off. Try again, or try a shorter card.")

    text = "".join(
        block.get("text", "") for block in message.get("content", []) if block.get("type") == "text"
    )
    try:
        return json.loads(text)
    except ValueError as err:
        raise ClaudeError("Claude's answer wasn't in the expected format. Try again.") from err
