"""An error while a store computer uploads must not carry the file (it
can hold cashiers' codes) or the key to Sentry."""
import copy

import sentry_sdk

from api.Core.Observability import sentry


def _event(url):
    return {
        "request": {"url": url, "method": "POST", "data": {"content_base64": "x"}},
        "exception": {"values": [{"type": "E", "stacktrace": {"frames": [
            {"function": "f", "vars": {"content": "x"}}, {"function": "g"},
        ]}}]},
    }


def test_a_store_computers_body_and_variables_are_left_out():
    out = sentry.drop_agent_payload(
        _event("https://x/api/v2/posimport/agent/upload-boinbox"), {})
    assert out["request"] == {
        "url": "https://x/api/v2/posimport/agent/upload-boinbox", "method": "POST"}
    assert out["exception"]["values"][0]["stacktrace"]["frames"] == [
        {"function": "f"}, {"function": "g"}]


def test_every_other_event_is_untouched():
    for event in (_event("https://x/api/v2/transfers"), {"message": "m"}):
        assert sentry.drop_agent_payload(copy.deepcopy(event), {}) == event


def test_sentry_is_started_with_it(monkeypatch):
    asked = {}
    monkeypatch.setattr(sentry, "_INITIALISED", False)
    monkeypatch.setattr(sentry.settings, "sentry_dsn", "https://k@example.test/1")
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: asked.update(kw))
    assert sentry.init_sentry() is True
    assert asked["before_send"] is sentry.drop_agent_payload
    assert asked["before_send_transaction"] is sentry.drop_agent_payload
