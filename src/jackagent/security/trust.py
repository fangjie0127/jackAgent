from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from jackagent.security.redact import REDACTED, is_secret_key, redact_value

TRUST_STORE_DIR = ".jackagent"
TRUST_STORE_FILE_NAME = "trusted_projects.json"
TRUST_STORE_VERSION = 1

PRIORITY_CONFIG_KEYS: tuple[str, ...] = (
    "agent.approval",
    "agent.workspace_extra_dirs",
    "tools.enabled",
    "mcp.servers",
    "model.provider",
    "model.name",
    "model.base_url",
    "model.api_key_env",
    "model.profiles",
    "model.supports_vision",
    "model.context_window",
    "model.max_output_tokens",
    "model.temperature",
    "observability.provider",
    "observability.trace_dir",
    "observability.redact",
    "observability.capture_tool_io",
    "memory.provider",
    "memory.base_url",
    "memory.bank",
    "memory.project_identity",
    "memory.auto_recall",
    "memory.auto_retain",
    "web.search_provider",
    "web.base_url",
    "web.api_key_env",
)


class TrustStoreError(Exception):
    pass


class TrustStatus(StrEnum):
    NONE = "none"
    UNTRUSTED = "untrusted"
    CHANGED = "changed"
    TRUSTED = "trusted"
    THIS_RUN = "this_run"


_STATUS_LABELS = {
    TrustStatus.NONE: "没有项目配置",
    TrustStatus.UNTRUSTED: "未信任",
    TrustStatus.CHANGED: "已变化",
    TrustStatus.TRUSTED: "已信任",
    TrustStatus.THIS_RUN: "仅本次",
}


class TrustChoice(StrEnum):
    DISTRUST = "distrust"
    THIS_RUN = "this_run"
    REMEMBER = "remember"


@dataclass(frozen=True)
class TrustRecord:
    sha256: str
    trusted_at: str


@dataclass(frozen=True)
class ProjectTrust:
    path: Path
    status: TrustStatus
    trusted_at: str | None = None
    # 确认信任时校验过的原始字节；加载必须用同一份内容，避免确认与加载之间文件被替换。
    raw: bytes | None = None

    @property
    def label(self) -> str:
        return _STATUS_LABELS[self.status]

    @property
    def loads_config(self) -> bool:
        return self.status in {TrustStatus.TRUSTED, TrustStatus.THIS_RUN}


def trust_status_label(trust: ProjectTrust | None) -> str:
    if trust is None:
        return _STATUS_LABELS[TrustStatus.NONE]
    return f"{trust.label}（{trust.path}）"


@dataclass(frozen=True)
class ConfigChange:
    key: str
    before: Any
    after: Any
    consequence: str


_CONFIG_CONSEQUENCES: tuple[tuple[str, str], ...] = (
    ("agent.approval", "审批策略变化，决定工具调用是否逐次询问"),
    ("agent.workspace_extra_dirs", "工作区之外可访问的目录变化"),
    ("tools.enabled", "启用的工具分组变化"),
    ("mcp.servers", "将按项目配置启动 MCP server 子进程或连接远端服务"),
    ("model.base_url", "模型请求发往的地址变化"),
    ("model.api_key_env", "读取模型 API Key 的环境变量变化"),
    ("model.profiles.*.base_url", "该 profile 的模型请求发往的地址变化"),
    ("model.profiles.*.api_key_env", "该 profile 读取模型 API Key 的环境变量变化"),
    ("model.profiles", "自定义模型 profile 变化，/model 切换到它时生效"),
    ("model.", "模型调用参数变化"),
    ("observability.provider", "trace 上报后端变化，可能发往外部服务"),
    ("observability.trace_dir", "trace 落盘目录变化"),
    ("observability.redact", "trace 脱敏开关变化"),
    ("observability.capture_tool_io", "trace 是否记录工具输入输出变化"),
    ("memory.base_url", "长期记忆服务地址变化"),
    ("memory.provider", "长期记忆后端变化"),
    ("memory.bank", "长期记忆 Bank 变化"),
    (
        "memory.project_identity",
        "Project Identity 变化会改变长期记忆 Bank 归属；项目配置未信任时不生效",
    ),
    ("memory.auto_recall", "是否自动检索长期记忆变化"),
    ("memory.auto_retain", "是否自动写入长期记忆变化"),
    ("web.", "网页搜索与抓取后端变化"),
)


def trust_store_path() -> Path:
    return Path.home() / TRUST_STORE_DIR / TRUST_STORE_FILE_NAME


def content_digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


class TrustStore:
    def __init__(self, path: Path | None = None) -> None:
        self._path = trust_store_path() if path is None else path

    @property
    def path(self) -> Path:
        return self._path

    def get(self, config_path: Path) -> TrustRecord | None:
        return self._load().get(_store_key(config_path))

    def entries(self) -> dict[str, TrustRecord]:
        return self._load()

    def set(
        self,
        config_path: Path,
        digest: str,
        *,
        trusted_at: str | None = None,
    ) -> TrustRecord:
        records = self._load()
        record = TrustRecord(sha256=digest, trusted_at=trusted_at or _utc_now())
        records[_store_key(config_path)] = record
        self._save(records)
        return record

    def remove(self, config_path: Path) -> bool:
        records = self._load()
        key = _store_key(config_path)
        if key not in records:
            return False
        del records[key]
        self._save(records)
        return True

    def _load(self) -> dict[str, TrustRecord]:
        try:
            text = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except (OSError, UnicodeDecodeError) as exc:
            raise TrustStoreError(f"无法读取信任记录 {self._path}：{exc}") from exc
        if not text.strip():
            return {}
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise TrustStoreError(
                f"信任记录 {self._path} 不是合法 JSON：{exc}；"
                "可删除该文件后重新执行 jackagent config trust"
            ) from exc
        return _parse_records(data, self._path)

    def _save(self, records: Mapping[str, TrustRecord]) -> None:
        payload = {
            "version": TRUST_STORE_VERSION,
            "projects": {
                key: {"sha256": record.sha256, "trusted_at": record.trusted_at}
                for key, record in sorted(records.items())
            },
        }
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w",
                encoding="utf-8",
                dir=self._path.parent,
                prefix=f".{TRUST_STORE_FILE_NAME}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                tmp_path = Path(handle.name)
                try:
                    json.dump(payload, handle, ensure_ascii=False, indent=2)
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                    os.replace(tmp_path, self._path)
                except BaseException:
                    tmp_path.unlink(missing_ok=True)
                    raise
        except OSError as exc:
            raise TrustStoreError(f"无法写入信任记录 {self._path}：{exc}") from exc


def project_trust(
    config_path: Path,
    raw: bytes,
    store: TrustStore,
    *,
    trust_this_run: bool = False,
) -> ProjectTrust:
    if trust_this_run:
        return ProjectTrust(config_path, TrustStatus.THIS_RUN, raw=raw)
    record = store.get(config_path)
    if record is None:
        return ProjectTrust(config_path, TrustStatus.UNTRUSTED, raw=raw)
    if record.sha256 != content_digest(raw):
        # Why: 显示「上次信任时间」要用它，内容变了只代表需要重新确认。
        return ProjectTrust(config_path, TrustStatus.CHANGED, record.trusted_at, raw=raw)
    return ProjectTrust(config_path, TrustStatus.TRUSTED, record.trusted_at, raw=raw)


def remember_project_trust(
    config_path: Path, store: TrustStore | None = None, *, raw: bytes | None = None
) -> ProjectTrust:
    # Why: 用户确认的是 raw 这一份内容，记住的哈希必须来自同一份字节，不能再读一次文件。
    if raw is None:
        try:
            raw = config_path.read_bytes()
        except OSError as exc:
            raise TrustStoreError(f"无法读取项目配置 {config_path}：{exc}") from exc
    target = TrustStore() if store is None else store
    record = target.set(config_path, content_digest(raw))
    return ProjectTrust(config_path, TrustStatus.TRUSTED, record.trusted_at, raw=raw)


def flatten_config(
    mapping: Mapping[str, Any], prefix: str = "", *, secret: bool = False
) -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for key, value in mapping.items():
        path = f"{prefix}.{key}" if prefix else str(key)
        hidden = secret or is_secret_key(str(key))
        if isinstance(value, Mapping):
            flat.update(flatten_config(value, path, secret=hidden))
        elif hidden:
            flat[path] = REDACTED
        else:
            flat[path] = redact_value(value)
    return flat


def config_changes(base: Mapping[str, Any], target: Mapping[str, Any]) -> list[ConfigChange]:
    base_flat = flatten_config(base)
    target_flat = flatten_config(target)
    changes = [
        ConfigChange(
            key=key,
            before=base_flat.get(key),
            after=target_flat.get(key),
            consequence=_consequence(key),
        )
        for key in base_flat.keys() | target_flat.keys()
        if base_flat.get(key) != target_flat.get(key)
    ]
    changes.sort(key=lambda change: (_priority(change.key), change.key))
    return changes


def _consequence(key: str) -> str:
    for prefix, text in _CONFIG_CONSEQUENCES:
        if _matches_prefix(key, prefix):
            return text
    return ""


def _priority(key: str) -> int:
    for index, priority in enumerate(PRIORITY_CONFIG_KEYS):
        if _matches_prefix(key, priority):
            return index
    return len(PRIORITY_CONFIG_KEYS)


def _matches_prefix(key: str, prefix: str) -> bool:
    # Why: * 匹配任意一段（model.profiles.*.base_url），profile 的地址与 Key 来源要单独说明。
    expected = prefix.removesuffix(".").split(".")
    if prefix.endswith("."):
        expected.append("*")
    segments = key.split(".")
    head = segments[: len(expected)]
    return len(segments) >= len(expected) and all(
        want == "*" or want == have for want, have in zip(expected, head, strict=True)
    )


def _store_key(config_path: Path) -> str:
    return str(Path(config_path).expanduser().resolve())


def _parse_records(data: Any, path: Path) -> dict[str, TrustRecord]:
    if not isinstance(data, dict) or data.get("version") != TRUST_STORE_VERSION:
        raise TrustStoreError(
            f"信任记录 {path} 格式或版本无效（期望 version = {TRUST_STORE_VERSION}）"
        )
    projects = data.get("projects")
    if not isinstance(projects, dict):
        raise TrustStoreError(f"信任记录 {path} 缺少 projects 字段")
    records: dict[str, TrustRecord] = {}
    for key, value in projects.items():
        if (
            not isinstance(key, str)
            or not isinstance(value, dict)
            or not isinstance(value.get("sha256"), str)
            or not isinstance(value.get("trusted_at"), str)
        ):
            raise TrustStoreError(f"信任记录 {path} 中项目 {key!r} 的记录无效")
        records[key] = TrustRecord(sha256=value["sha256"], trusted_at=value["trusted_at"])
    return records


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
