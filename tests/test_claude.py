import json

import pytest

from addon.engine.claude import API_VERSION, ClaudeError, ClaudeRefused, ask_json


class FakeTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append((url, headers, json.loads(body)))
        return self.responses.pop(0)


def ok(payload, stop="end_turn"):
    message = {
        "content": [
            {"type": "thinking", "thinking": ""},
            {"type": "text", "text": json.dumps(payload)},
        ],
        "stop_reason": stop,
    }
    return 200, json.dumps(message).encode(), {}


def call(transport, **kw):
    return ask_json(api_key="sk-test", system="sys", user="hi", schema={"type": "object"},
                    transport=transport, sleep=lambda s: None, **kw)


def test_request_shape_and_parsed_reply():
    t = FakeTransport(ok({"action": "keep"}))
    assert call(t) == {"action": "keep"}
    url, headers, body = t.calls[0]
    assert url == "https://api.anthropic.com/v1/messages"
    assert headers["x-api-key"] == "sk-test"
    assert headers["anthropic-version"] == API_VERSION
    assert body["model"] == "claude-opus-5-5"
    assert body["output_config"] == {
        "effort": "medium",
        "format": {"type": "json_schema", "schema": {"type": "object"}},
    }
    assert body["fallbacks"] == "default"
    assert "temperature" not in body and "thinking" not in body


def test_retries_when_busy_then_succeeds():
    busy = (529, b'{"error": {"message": "Overloaded"}}', {"retry-after": "1"})
    t = FakeTransport(busy, ok({"action": "keep"}))
    assert call(t) == {"action": "keep"}
    assert len(t.calls) == 2


@pytest.mark.parametrize(
    "response, error, message",
    [
        ((401, b'{"error": {"message": "invalid x-api-key"}}', {}), ClaudeError, "key was rejected"),
        ((400, b'{"error": {"message": "bad thing"}}', {}), ClaudeError, "bad thing"),
        (ok({}, stop="refusal"), ClaudeRefused, "declined"),
        (ok({}, stop="max_tokens"), ClaudeError, "cut off"),
        ((200, json.dumps({"content": [{"type": "text", "text": "not json"}],
                           "stop_reason": "end_turn"}).encode(), {}), ClaudeError, "expected format"),
    ],
)
def test_errors_have_readable_messages(response, error, message):
    with pytest.raises(error, match=message):
        call(FakeTransport(response))


def test_missing_key_fails_before_any_request():
    t = FakeTransport()
    with pytest.raises(ClaudeError, match="API key"):
        ask_json(api_key="", system="", user="", schema={}, transport=t)
    assert t.calls == []
