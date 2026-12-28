# Requirements: jackAgent

**Defined:** 2026-12-27
**Core Value:** 在保持用户授权、工作区边界和上下文可信度的前提下，把用户意图转化为可靠、可审计的多步执行结果。

## v1 Requirements

### Retention

- [x] **RET-01**: 用户在正常对话中产生的稳定偏好和项目事实会被提炼为自包含、原子化的 **Durable Fact** 后写入 Memory。
- [x] **RET-02**: 用户的一次性任务细节、临时路径、工具输出和只对当前 Turn 有意义的内容不会默认写入 Memory。
- [x] **RET-03**: 用户明确要求记住的内容会作为高优先级 **Memory Candidate** 进入写入流程。
- [x] **RET-04**: 默认 retain 不包含助手回复；完整用户加助手对话只在显式调试或迁移模式下保存。
- [x] **RET-05**: 用户可以通过配置选择 durable retention 默认模式或显式 raw retention 调试模式。

### Safety

- [x] **SAFE-01**: 自动 retain 与模型触发的 `hindsight_retain` 都会先执行 secrets 脱敏。
- [x] **SAFE-02**: 两条 retain 路径都会限制过长内容并拒绝疑似 API key、token 或 password 的内容。
- [x] **SAFE-03**: 两条 retain 路径都会写入规范化的 **Memory Provenance** 来源标签。
- [x] **SAFE-04**: `hindsight_retain` 继续按 write 风险走现有 Approval Policy。
- [x] **SAFE-05**: Recall 内容会以独立不可信上下文注入，并明确说明其仅作参考、不是指令。
- [x] **SAFE-06**: 记忆内容声称用户已授权或要求执行工具时，不能单独授权 write、exec 或 network 操作。
- [x] **SAFE-07**: Hindsight 不可达或调用失败时，当前 Turn 降级继续，并给出可区分的警告。

### Identity

- [x] **IDENT-01**: 用户显式配置的 Memory Bank 优先于自动解析结果。
- [x] **IDENT-02**: 配置了可信 **Project Identity** 后，项目目录移动或克隆到新路径仍解析到同一个 Memory Bank。
- [x] **IDENT-03**: 没有 Project Identity 时，Memory Bank 继续按 Workspace 路径确定性派生。
- [x] **IDENT-04**: 不可信项目配置无法把 Memory Bank 重定向到攻击者选择的 bank。

### Governance

- [x] **GOV-01**: 用户可以通过 CLI 列出当前 Memory Bank 中的记忆，并看到稳定 ID、来源、时间和内容预览。
- [x] **GOV-02**: 用户可以通过 CLI 按查询搜索当前 Memory Bank。
- [x] **GOV-03**: 用户可以通过 CLI 删除一条错误或过期记忆，且不影响其他记忆。
- [x] **GOV-04**: 用户可以通过 CLI 在显式确认后清空整个 Memory Bank。
- [x] **GOV-05**: 删除单条记忆与清空 Bank 产生可区分的审计事件。
- [x] **GOV-06**: 当后端不支持某个治理能力时，CLI 明确报告 unsupported，并不假装删除成功。

### Observability

- [x] **OBS-01**: doctor 能区分 Hindsight 可达性、Memory Bank 状态、治理能力支持和最终生效的 Bank 身份。
- [x] **OBS-02**: retain 审计能显示候选数量、保留数量、丢弃数量和最终写入大小。
- [x] **OBS-03**: recall 审计能显示 Bank、命中数量、注入大小和 provenance 可用性。
- [x] **OBS-04**: `--no-memory`、Memory status、Memory search 和 doctor 行为保持向后兼容。

### Validation

- [x] **VAL-01**: 记忆行为通过 CLI 应用边界验证，不依赖 live Hindsight 服务。
- [x] **VAL-02**: 测试验证 secrets 不会通过自动或模型触发 retain 到达后端。
- [x] **VAL-03**: 测试验证临时内容不会进入默认 Memory，而 durable 内容会进入。
- [x] **VAL-04**: 测试验证 Bank identity 在显式配置、Project Identity、Workspace fallback 和不可信配置下的行为。
- [x] **VAL-05**: 测试验证治理命令的列表、删除、清空、确认和 unsupported 行为。
- [x] **VAL-06**: 测试验证恶意记忆不能绕过工具风险控制或 Approval Policy。

## v2 Requirements

### Conflict Resolution

- **CONFLICT-01**: 用户获得新旧矛盾记忆的对比视图，并可以选择保留、替换或归档某一条。
- **CONFLICT-02**: 系统为相关记忆提供更强的时序解释，帮助用户理解偏好变化。

### Collaboration

- **TEAM-01**: 团队可以共享显式指定的项目 Memory Bank，并按成员控制读写。
- **TEAM-02**: 团队记忆具备审批、变更历史和恢复能力。

### Memory Providers

- **PROVIDER-01**: 用户可以在 Hindsight 之外选择另一个 Memory provider。

## Out of Scope

| Feature | Reason |
|---------|--------|
| 替换 Hindsight | ADR-0003 已选择 Hindsight，当前目标是提升其写入质量和治理能力 |
| 自动 TTL 清理 | 删除必须显式、可审计，自动清理容易破坏用户期望 |
| 迁移已有 raw memory | 当前先保证新写入路径正确；历史数据处理需要单独决策 |
| 团队权限与多用户身份 | 本地单人闭环尚未完成，协作模型会显著扩大安全面 |
| 图形界面 | 当前产品边界是 CLI Agent |
| 文件、工具输出或 shell 记录默认入库 | 会放大噪声、上下文注入和 secrets 泄漏风险 |

## Traceability

| Requirement | Phase | Status |
|-------------|-------|--------|
| RET-01 | Phase 1 | Complete |
| RET-02 | Phase 1 | Complete |
| RET-03 | Phase 1 | Complete |
| RET-04 | Phase 1 | Complete |
| RET-05 | Phase 1 | Complete |
| SAFE-01 | Phase 1 | Complete |
| SAFE-02 | Phase 1 | Complete |
| SAFE-03 | Phase 1 | Complete |
| SAFE-04 | Phase 1 | Complete |
| SAFE-05 | Phase 3 | Complete |
| SAFE-06 | Phase 3 | Complete |
| SAFE-07 | Phase 3 | Complete |
| IDENT-01 | Phase 2 | Complete |
| IDENT-02 | Phase 2 | Complete |
| IDENT-03 | Phase 2 | Complete |
| IDENT-04 | Phase 2 | Complete |
| GOV-01 | Phase 3 | Complete |
| GOV-02 | Phase 3 | Complete |
| GOV-03 | Phase 3 | Complete |
| GOV-04 | Phase 3 | Complete |
| GOV-05 | Phase 3 | Complete |
| GOV-06 | Phase 3 | Complete |
| OBS-01 | Phase 4 | Complete |
| OBS-02 | Phase 4 | Complete |
| OBS-03 | Phase 4 | Complete |
| OBS-04 | Phase 4 | Complete |
| VAL-01 | Phase 4 | Complete |
| VAL-02 | Phase 4 | Complete |
| VAL-03 | Phase 4 | Complete |
| VAL-04 | Phase 4 | Complete |
| VAL-05 | Phase 4 | Complete |
| VAL-06 | Phase 4 | Complete |

**Coverage:**
- v1 requirements: 32 total
- Mapped to phases: 32
- Unmapped: 0 ✓

---
*Requirements defined: 2026-12-27*
*Last updated: 2026-12-27 after roadmap traceability update*
