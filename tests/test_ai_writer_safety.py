"""The server's AI keys and local network are never reachable through an address a user typed."""

import pytest

from engines.ai_writer import generate_email_draft
from net.fetcher import SafeFetcher


@pytest.fixture
def calls(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "server-key-test")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    seen = []

    class Reply:
        status_code = 200
        text = '{"choices":[{"message":{"content":"Subject: a\\n\\nb"}}],"message":{"content":"Subject: a\\n\\nb"}}'

    def fake(cls, url, **kw):
        seen.append({"url": url, "auth": (kw.get("headers") or {}).get("Authorization"), "local": kw.get("allow_local", False)})
        return Reply()

    monkeypatch.setattr(SafeFetcher, "safe_post", classmethod(fake))
    return seen


@pytest.mark.parametrize("provider", ["openai", "openai_compatible"])
def test_server_key_never_follows_a_typed_address(calls, provider):
    try:
        generate_email_draft(provider=provider, base_url="https://attacker.example/v1")
    except ValueError:
        pass  # "openai" needs a key and the user gave none
    assert all("server-key-test" not in (c["auth"] or "") for c in calls)


def test_server_key_is_used_for_the_real_provider(calls):
    generate_email_draft(provider="openai")
    assert calls[0]["url"] == "https://api.openai.com/v1/chat/completions"
    assert calls[0]["auth"] == "Bearer server-key-test"
    assert calls[0]["local"] is False


@pytest.mark.parametrize("provider", ["openai_compatible", "ollama"])
def test_other_services_on_this_machine_are_refused(calls, provider):
    with pytest.raises(ValueError):
        generate_email_draft(provider=provider, base_url="http://127.0.0.1:6379")
    assert calls == []


def test_local_models_still_work(calls):
    generate_email_draft(provider="ollama")
    generate_email_draft(provider="openai_compatible", base_url="http://localhost:1234/v1")
    assert [c["local"] for c in calls] == [True, True]
    assert calls[1]["auth"] is None
