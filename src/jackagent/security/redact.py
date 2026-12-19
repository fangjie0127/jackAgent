from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

REDACTED = "***"

_SECRET_SEGMENTS = frozenset(
    {
        "secret",
        "secrets",
        "token",
        "password",
        "passwd",
        "credential",
        "credentials",
        "authorization",
    }
)
_SECRET_SUBSTRINGS = ("api_key", "apikey", "private_key", "access_key", "secret_key")

_URL_USERINFO_RE = re.compile(r"(?P<scheme>[A-Za-z][A-Za-z0-9+.-]*://)(?P<userinfo>[^/\s@]+)@")
_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_TOKEN_PATTERNS = (
    re.compile(r"\b(?:sk|rk)-[A-Za-z0-9_-]{8,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{8,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{8,}"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{8,}"),
    re.compile(r"\bAKIA[0-9A-Z]{8,}"),
)


def is_secret_key(key: str) -> bool:
    lowered = key.lower()
    if lowered.endswith("_env"):
        return False
    if any(part in lowered for part in _SECRET_SUBSTRINGS):
        return True
    segments = set(lowered.split("_"))
    return bool(segments & _SECRET_SEGMENTS)


def redact_string(value: str) -> str:
    result = _URL_USERINFO_RE.sub(r"\g<scheme>***@", value)
    result = _BEARER_RE.sub("Bearer ***", result)
    for pattern in _TOKEN_PATTERNS:
        result = pattern.sub(REDACTED, result)
    return result


def redact_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return redact_mapping(value)
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, str):
        return redact_string(value)
    return value


def redact_mapping(mapping: Mapping[str, Any]) -> dict[str, Any]:
    redacted: dict[str, Any] = {}
    for key, value in mapping.items():
        if is_secret_key(key):
            redacted[key] = REDACTED
        else:
            redacted[key] = redact_value(value)
    return redacted
