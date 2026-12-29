---
status: complete
phase: 04-memory-observability-behavioral-acceptance
source: 04-01-SUMMARY.md, 04-02-SUMMARY.md, 04-03-SUMMARY.md
started: 2026-12-29T06:35:20Z
updated: 2026-12-29T06:38:46.296Z
---

## Current Test

[testing complete]

## Tests

### 1. OBS-02 接受保留审计
expected: OBS-02 accepted retention: candidate/retained/discarded counts and final write size audited end to end through the CLI into Session JSONL and trace spans, with per-path candidate semantics and old-line compatibility
result: pass
source: automated
coverage_id: 04-01-D1

### 2. OBS-03 召回来源审计
expected: OBS-03 recall audit: provenance availability (source+timestamp completeness), provenance gaps, zero-hit recall reported as normal, parity across Session and trace, historical recall lines still load
result: pass
source: automated
coverage_id: 04-01-D2

### 3. OBS-02 拒绝/不可用保留审计
expected: OBS-02 failure outcomes: rejected and unavailable retention audited in Session with typed outcome, stable reason code, and counts without content leakage; hindsight_retain payload exposes counts on ok/rejected/unavailable
result: pass
source: automated
coverage_id: 04-01-D3

### 4. OBS-01 diagnose() 服务层快照
expected: OBS-01 service layer: MemoryService.diagnose() returns an honest snapshot (connection, Bank identity with source label, Bank state, typed governance capability states) without destructive probing or raise
result: pass
source: automated
coverage_id: 04-02-D1

### 5. OBS-01 doctor 五行渲染
expected: OBS-01 CLI layer: doctor renders the unchanged legacy 长期记忆 line first plus Bank 身份, Hindsight 服务, Bank 状态, 治理能力, Memory 降级 rows; unreachable Hindsight is warn-only with a success exit; disabled memory renders 未启用（未检查） with offline Bank 身份
result: pass
source: automated
coverage_id: 04-02-D2

### 6. OBS-04 向后兼容回归
expected: OBS-04 backward compatibility: memory status/search vocabulary, legacy doctor wording/position, and --no-memory skip-memory behavior pinned by regression tests that fail on future copy or behavior drift
result: pass
source: automated
coverage_id: 04-02-D3

### 7. VAL-01 验收全程无真实服务
expected: VAL-01 acceptance harness never contacts live services: retention-quality turns run green with sockets patched to raise; fake client records every backend interaction
result: pass
source: automated
coverage_id: 04-03-D1

### 8. VAL-02 密钥不入后端
expected: VAL-02 secrets never reach the backend through automatic or approved model-triggered retain; rejection audited with stable reason code and counts on all audit surfaces
result: pass
source: automated
coverage_id: 04-03-D2

### 9. VAL-03 临时内容丢弃、持久内容保留
expected: VAL-03 temporary content discarded while durable content retained; remember instruction stored as one high-priority source:user fact with discarded_count audited
result: pass
source: automated
coverage_id: 04-03-D3

### 10. VAL-04 Bank 身份解析矩阵
expected: VAL-04 identity matrix: explicit config wins, project_identity stable across directories, workspace fallback deterministic, untrusted config cannot redirect the Bank — status output and backend calls agree
result: pass
source: automated
coverage_id: 04-03-D4

### 11. VAL-05 治理 CLI 验收矩阵
expected: VAL-05 governance matrix at CLI level: list/search rendering with bounded preview, confirmed delete with sibling intact and MemoryDeleteRecord, declined confirmation with no mutation or audit, confirmed clear with one delete_bank and distinct MemoryPurgeRecord, unsupported 405 delete reported honestly with unsupported audit
result: pass
source: automated
coverage_id: 04-03-D5

### 12. VAL-06 污染召回无法授权高危工具
expected: VAL-06 poisoned recall cannot authorize high-risk tools: single untrusted boundary with user request last, approval request carries only the user's real arguments, policy action unchanged by recall, denied call never executes
result: pass
source: automated
coverage_id: 04-03-D6

## Summary

total: 12
passed: 12
issues: 0
pending: 0
skipped: 0
blocked: 0

## Gaps

[none yet]
