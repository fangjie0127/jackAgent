from __future__ import annotations

import pytest

from jackagent.security.redact import REDACTED, is_secret_key, redact_mapping, redact_string


@pytest.mark.parametrize(
    "key",
    [
        "api_key",
        "openai_api_key",
        "secret",
        "client_secret",
        "token",
        "access_token",
        "password",
        "db_password",
        "credential",
        "credentials",
        "authorization",
    ],
)
def test_secret_keys_are_redacted(key: str) -> None:
    assert is_secret_key(key)
    assert redact_mapping({key: "value"}) == {key: REDACTED}


@pytest.mark.parametrize(
    "key",
    [
        "api_key_env",
        "token_env",
        "max_output_tokens",
        "recall_max_tokens",
        "name",
        "base_url",
    ],
)
def test_non_secret_keys_are_visible(key: str) -> None:
    assert not is_secret_key(key)
    assert redact_mapping({key: "value"}) == {key: "value"}


def test_url_userinfo_redacted() -> None:
    result = redact_string("https://user:pass@proxy.example.com/path")
    assert result == "https://***@proxy.example.com/path"


def test_url_without_userinfo_unchanged() -> None:
    assert redact_string("https://api.deepseek.com") == "https://api.deepseek.com"


def test_bearer_token_redacted() -> None:
    assert redact_string("Authorization: Bearer abc123.def-456") == "Authorization: Bearer ***"


@pytest.mark.parametrize(
    "token",
    [
        "sk-1234567890abcdef",
        "ghp_1234567890abcdef",
        "github_pat_1234567890abcdef",
        "xoxb-1234567890-abcdef",
        "AKIAIOSFODNN7EXAMPLE",
    ],
)
def test_common_token_prefixes_redacted(token: str) -> None:
    assert redact_string(f"key={token}") == f"key={REDACTED}"


def test_nested_mapping_and_list_redacted() -> None:
    data = {
        "model": {
            "api_key": "secret",
            "api_key_env": "JACKAGENT_API_KEY",
            "base_url": "https://u:p@host",
        },
        "tokens": ["sk-1234567890abcdef", "plain"],
    }
    result = redact_mapping(data)
    assert result["model"] == {
        "api_key": REDACTED,
        "api_key_env": "JACKAGENT_API_KEY",
        "base_url": "https://***@host",
    }
    assert result["tokens"] == [REDACTED, "plain"]
