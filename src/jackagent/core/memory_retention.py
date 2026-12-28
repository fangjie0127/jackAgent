from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from jackagent.security.redact import redact_string

RetentionMode = Literal["durable", "raw_debug"]
RetentionInputSource = Literal["chat", "model"]
RetentionSource = Literal["chat", "model", "user", "raw_debug"]
RetentionOutcome = Literal["accepted", "rejected"]

REASON_TOO_LONG = "too_long"
REASON_CREDENTIAL = "credential"
REASON_NO_DURABLE_CONTENT = "no_durable_content"

SOURCE_TAGS: dict[RetentionSource, str] = {
    "chat": "source:chat",
    "user": "source:user",
    "model": "source:model",
    "raw_debug": "source:raw_debug",
}

_WHITESPACE_RE = re.compile(r"[ \t]+")
_SENTENCE_BOUNDARY_RE = re.compile(r"(?<=[。！？!?；;\n])")
_REMEMBER_PREFIX_RE = re.compile(
    r"^\s*(?:请|帮我|帮我一下|麻烦)?(?:记住|记一下|记下来|remember(?:\s+this)?)\s*[：:，,、]?\s*",
    re.IGNORECASE,
)
_CREDENTIAL_LABEL_RE = re.compile(
    r"(?i)\b(?:api[_ ]?key|access[_ ]?key|secret[_ ]?key|private[_ ]?key"
    r"|token|password|passwd|credential|authorization|bearer)\b"
    r"|密码|密钥|令牌|凭据|授权码"
)
_DURABLE_RE = re.compile(
    r"偏好|喜欢|习惯|总是|从不|惯用|首选|倾向于|默认(?:使用|用)"
    r"|项目(?:使用|用|采用|基于|运行|部署|构建|测试|依赖|需要|要求)"
    r"|仓库|代码库|约定|规范|部署|构建工具|包管理|测试框架"
    r"|prefer|always|never|favorite"
)
_REJECT_RE = re.compile(
    r"/tmp/|/var/folders|临时|\.scratch|现在|今天|刚才|这次|本次|暂时|这会儿"
    r"|接下来|待办|帮我|请帮我|修一下|修复一下|写一下|创建一个|跑一下|执行一下|看一下|看看"
    r"|这个文件|该文件|上面|刚才提到|这个 bug|这个任务|这个需求"
    r"|可能|也许|大概|或许|猜测|不确定"
    r"|currently|right now|for now|maybe|perhaps|probably|might be"
)


@dataclass(frozen=True)
class RetentionDecision:
    outcome: RetentionOutcome
    source: RetentionSource
    facts: tuple[str, ...]
    reason: str | None
    candidate_count: int = 0

    @property
    def retained_count(self) -> int:
        return len(self.facts) if self.outcome == "accepted" else 0

    @property
    def discarded_count(self) -> int:
        return self.candidate_count - self.retained_count


def plan_retention(
    turn_text: str,
    *,
    mode: RetentionMode,
    source: RetentionInputSource,
    max_retain_chars: int,
    max_fact_chars: int,
) -> RetentionDecision:
    normalized = _normalize_text(turn_text)
    if not normalized:
        return _rejected(REASON_NO_DURABLE_CONTENT, source)
    if len(normalized) > max_retain_chars:
        return _rejected(REASON_TOO_LONG, source)
    redacted = redact_string(normalized)
    if _CREDENTIAL_LABEL_RE.search(redacted):
        return _rejected(REASON_CREDENTIAL, source)
    if mode == "raw_debug":
        return RetentionDecision("accepted", "raw_debug", (redacted,), None, candidate_count=1)
    if source == "model":
        return RetentionDecision(
            "accepted",
            "model",
            (_truncate(redacted, max_fact_chars),),
            None,
            candidate_count=1,
        )
    return _plan_durable_turn(redacted, max_fact_chars=max_fact_chars)


def _plan_durable_turn(redacted: str, *, max_fact_chars: int) -> RetentionDecision:
    remember = _REMEMBER_PREFIX_RE.match(redacted)
    if remember is not None:
        remember_text = redacted[remember.end() :].strip().rstrip("？?")
        fact = _frame_fact(_truncate(remember_text, max_fact_chars))
        if not fact:
            return _rejected(REASON_NO_DURABLE_CONTENT, "user")
        return RetentionDecision("accepted", "user", (fact,), None, candidate_count=1)
    facts: list[str] = []
    candidate_count = 0
    for candidate in _SENTENCE_BOUNDARY_RE.split(redacted):
        stripped = candidate.strip()
        if not stripped:
            continue
        candidate_count += 1
        chunk = stripped.rstrip("。！？!?；;")
        if not chunk or len(chunk) > max_fact_chars:
            continue
        if not _is_durable_candidate(stripped):
            continue
        fact = _frame_fact(chunk)
        if fact and fact not in facts:
            facts.append(fact)
    if not facts:
        return _rejected(REASON_NO_DURABLE_CONTENT, "chat", candidate_count)
    return RetentionDecision("accepted", "chat", tuple(facts), None, candidate_count)


def _rejected(
    reason: str,
    source: RetentionSource,
    candidate_count: int = 1,
) -> RetentionDecision:
    return RetentionDecision("rejected", source, (), reason, candidate_count)


def _normalize_text(text: str) -> str:
    collapsed = _WHITESPACE_RE.sub(" ", text.strip())
    return re.sub(r" ?\n ?", "\n", collapsed)


def _truncate(text: str, limit: int) -> str:
    return text[:limit].strip()


def _is_durable_candidate(candidate: str) -> bool:
    if "```" in candidate:
        return False
    if candidate.endswith(("？", "?")):
        return False
    if _REJECT_RE.search(candidate):
        return False
    return bool(_DURABLE_RE.search(candidate))


def _frame_fact(candidate: str) -> str:
    if candidate.startswith(("我们", "用户", "项目", "仓库", "代码库")):
        return candidate
    if candidate.startswith("我"):
        return f"用户{candidate[1:]}"
    return candidate
