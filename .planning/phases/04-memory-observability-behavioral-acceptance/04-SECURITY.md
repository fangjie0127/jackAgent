---
phase: "04"
slug: "memory-observability-behavioral-acceptance"
status: verified
# threats_open = count of OPEN threats at or above workflow.security_block_on severity (the blocking gate)
threats_open: 0
asvs_level: 1
created: "2026-12-29"
---

# Phase 04 — Security

> Per-phase security contract: threat register, accepted risks, and audit trail.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| Retention input -> audit fields | User/model text is filtered into counts and reason codes; the audit must never carry the content. | 用户/模型原始文本（含潜在密钥） |
| Provider recall response -> provenance metrics | Malformed or missing provider metadata crosses into provenance availability reporting. | Provider 元数据（source/timestamp） |
| New Session JSONL fields -> historical parser | Old records cross into the strict hand-written parser on every session resume. | 历史 JSONL 记录 |
| Trace/Session emission -> downstream consumers | Extra rejected/unavailable records cross into anything reading Session JSONL. | 审计记录流 |
| Doctor diagnostics -> user output | Provider-derived details and capability claims cross into user-facing text. | Provider 错误文本/能力声明 |
| Safe list probe -> capability report | A single provider call crosses into a support claim shown to the user. | 列表探测结果 |
| Acceptance harness -> user environment | A test invoking the real CLI could escape into live services, network, or the real HOME. | 进程环境/网络套接字 |
| Poisoned recall text -> authorization seam | Malicious memory content crosses toward tool risk and approval decisions. | 不可信记忆内容 |
| Untrusted project config -> Bank resolution | An attacker-controlled config file crosses into Bank identity selection. | 项目 config.toml |
| Synthetic secret fixtures -> repo and logs | Fake credential strings cross into persisted Session/trace assertions. | 合成密钥字符串 |

---

## Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation | Status |
|-----------|----------|-----------|----------|-------------|------------|--------|
| T-04-01 | Information Disclosure | memory_retain/memory_recall Session records, trace spans, hindsight_retain payload | high | mitigate | Audit 仅含计数、稳定 `REASON_*` 码（`memory_retention.py:14-16`）、bank 与 operation ID；测试断言原始密钥与被拒文本在 Session/trace/payload 中缺席（`test_memory_observability.py:96-110,608`、`test_memory_behavior_acceptance.py:194-238`） | closed |
| T-04-02 | Tampering | Session parser compatibility | high | mitigate | 新字段解析带默认值；历史行 fixture（无 `candidate_count`/`outcome`/`provenance_*`）解析为默认且追加后 round-trip 通过（`test_memory_observability.py:224-231,370-395`） | closed |
| T-04-03 | Repudiation | rejected/unavailable retention audit | medium | mitigate | 两种结果均追加带类型化 outcome 的 Session 记录（`memory.py:728,754`、`runner.py:845-853`）；trace/Session parity 测试（`test_memory_observability.py:490-543`） | closed |
| T-04-04 | Tampering | provenance availability metric | medium | mitigate | 条目级 source-and-timestamp 计数替代空泛 all() 布尔（`memory.py:301-312`）；零命中与部分 provenance 测试钉死语义（`test_memory_observability.py:277-362`） | closed |
| T-04-05 | Tampering | doctor 治理能力 row | high | mitigate | 类型化能力状态，运行时证明仅来自安全 limit-1 列表探测（`memory.py:427-465` `list_memories(search_query="", limit=1)`）；破坏性操作渲染为 adapter-supported/not-proven（`cli.py` `_governance_capability_check`） | closed |
| T-04-06 | Tampering | user Memory Bank data | high | mitigate | doctor/diagnose 路径从不调用 update_memory/delete_memory/purge_bank/delete_bank；测试断言破坏性 fake 调用列表为空（`test_memory_observability.py:636-637,662-663,679-680,726-727`） | closed |
| T-04-07 | Tampering | legacy doctor/status/search vocabulary | medium | mitigate | legacy 长期记忆检查保留首位；逐字回归测试钉死 `--no-memory`、status、search、doctor 输出（`test_memory_observability.py:717-847`） | closed |
| T-04-08 | Information Disclosure | doctor detail strings | medium | mitigate | 复用 `_format_governance_value` = `redact_string(sanitize_memory_value(value))`（`cli.py:645-646`）与 `_error_text` 脱敏约定；诊断仅携带版本、标签、计数、脱敏错误文本 | closed |
| T-04-09 | Elevation of Privilege | acceptance harness isolation | high | mitigate | Patch `cli_module.MemoryService` 与 `build_chat_model`（`test_memory_behavior_acceptance.py:66-84`），隔离 HOME/workdir fixture，socket-guard 测试证明无真实服务接触（`:135-140`） | closed |
| T-04-10 | Tampering | authorization seam | high | mitigate | 投毒 recall 下仍对 run_shell 真实参数请求审批、`RiskLevel.EXEC` 不变、`ApprovalPolicyEngine.action_for` 不变、DENY 阻止执行（marker.txt 不存在，`test_memory_behavior_acceptance.py:555-600`） | closed |
| T-04-11 | Information Disclosure | secret fixtures in audits | medium | mitigate | 仅使用显式合成假密钥 `sk-acceptance-000000000000000000`；断言其缺席于每个持久化表面（backend 调用/Session/trace/文件，`test_memory_behavior_acceptance.py:194-238`） | closed |
| T-04-12 | Spoofing | untrusted project config identity redirect | high | mitigate | 不可信配置断言攻击者 bank 不出现在 status 输出或 backend 调用中，Workspace fallback 生效（`test_memory_behavior_acceptance.py:364-375`） | closed |
| T-04-SC | Tampering | npm/pip/cargo installs | high | mitigate | 阶段内无包安装；复用锁定环境（uv.lock 未因本阶段变更）；假设未改变，无需人工审查升级 | closed |

*Status: open · closed · open — below high threshold (non-blocking)*
*Severity: critical > high > medium > low — only open threats at or above workflow.security_block_on count toward threats_open*
*Disposition: mitigate (implementation required) · accept (documented risk) · transfer (third-party)*

---

## Accepted Risks Log

| Risk ID | Threat Ref | Rationale | Accepted By | Date |
|---------|------------|-----------|-------------|------|

No accepted risks.

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-12-29 | 13 | 13 | 0 | Claude (gsd-secure-phase orchestrator) |

---

## Sign-Off

- [x] All threats have a disposition (mitigate / accept / transfer)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-12-29
