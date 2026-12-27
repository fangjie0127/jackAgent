from __future__ import annotations

from collections.abc import Collection, Mapping

SECRET_ENV_MARKERS = ("KEY", "SECRET", "TOKEN", "PASSWORD")


def is_secret_env_name(name: str) -> bool:
    upper = name.upper()
    return any(marker in upper for marker in SECRET_ENV_MARKERS)


def filter_subprocess_env(env: Mapping[str, str], passthrough: Collection[str]) -> dict[str, str]:
    return {
        name: value
        for name, value in env.items()
        if name in passthrough or not is_secret_env_name(name)
    }
