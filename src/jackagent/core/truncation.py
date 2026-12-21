from __future__ import annotations

from dataclasses import dataclass

HEAD_RATIO = 0.6


@dataclass(frozen=True)
class TruncationResult:
    text: str
    truncated: bool
    original_chars: int
    omitted_chars: int


def truncate_text(text: str, max_chars: int) -> TruncationResult:
    if max_chars <= 0:
        raise ValueError("max_chars 必须大于 0")
    original_chars = len(text)
    if original_chars <= max_chars:
        return TruncationResult(
            text=text,
            truncated=False,
            original_chars=original_chars,
            omitted_chars=0,
        )
    head_chars = int(max_chars * HEAD_RATIO)
    tail_chars = max_chars - head_chars
    omitted_chars = original_chars - head_chars - tail_chars
    marker = f"\n...（已省略 {omitted_chars} 个字符）...\n"
    head = text[:head_chars]
    tail = text[-tail_chars:] if tail_chars > 0 else ""
    return TruncationResult(
        text=f"{head}{marker}{tail}",
        truncated=True,
        original_chars=original_chars,
        omitted_chars=omitted_chars,
    )
