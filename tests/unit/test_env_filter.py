from __future__ import annotations

import pytest

from jackagent.security.env import filter_subprocess_env, is_secret_env_name


@pytest.mark.parametrize(
    "name",
    [
        "OPENAI_API_KEY",
        "deepseek_key",
        "GITHUB_TOKEN",
        "DROPBOX_ACCESS_TOKEN",
        "DB_PASSWORD",
        "MY_SECRET",
        "PrivateSecret",
        "TOKENIZERS_PARALLELISM",
        "KEYBOARD_LAYOUT",
    ],
)
def test_names_containing_secret_markers_are_filtered(name: str) -> None:
    assert is_secret_env_name(name) is True
    assert filter_subprocess_env({name: "v"}, ()) == {}


@pytest.mark.parametrize(
    "name", ["PATH", "HOME", "USER", "LANG", "SHELL", "TERM", "SSH_AUTH_SOCK", "GPG_TTY", "API"]
)
def test_ordinary_names_are_kept(name: str) -> None:
    assert is_secret_env_name(name) is False
    assert filter_subprocess_env({name: "v"}, ()) == {name: "v"}


def test_passthrough_restores_named_variables_without_affecting_others() -> None:
    env = {"PATH": "/bin", "OPENAI_API_KEY": "sk-a", "GITHUB_TOKEN": "ghp_b", "NO_COLOR": "1"}

    assert filter_subprocess_env(env, ("OPENAI_API_KEY",)) == {
        "PATH": "/bin",
        "OPENAI_API_KEY": "sk-a",
        "NO_COLOR": "1",
    }
    assert filter_subprocess_env(env, ()) == {"PATH": "/bin", "NO_COLOR": "1"}
    assert filter_subprocess_env({}, ("OPENAI_API_KEY",)) == {}
