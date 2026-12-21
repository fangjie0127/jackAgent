from __future__ import annotations

import pytest

from jackagent.core.truncation import truncate_text


def test_truncate_text_returns_unchanged_within_limit() -> None:
    result = truncate_text("hello", 5)

    assert result.text == "hello"
    assert result.truncated is False
    assert result.original_chars == 5
    assert result.omitted_chars == 0


def test_truncate_text_keeps_head_60_percent_and_tail_40_percent() -> None:
    text = "".join(str(index % 10) for index in range(250))
    result = truncate_text(text, 100)

    omitted = 250 - 100
    marker = f"\n...（已省略 {omitted} 个字符）...\n"
    assert result.truncated is True
    assert result.original_chars == 250
    assert result.omitted_chars == omitted
    assert result.text == f"{text[:60]}{marker}{text[-40:]}"


def test_truncate_text_rejects_non_positive_limit() -> None:
    with pytest.raises(ValueError):
        truncate_text("abc", 0)
    with pytest.raises(ValueError):
        truncate_text("abc", -1)
