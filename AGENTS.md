## Agent skills

### Issue tracker

Issues live as local markdown files under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default triage labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

### /to-tickets

使用 `/to-tickets` 时，生成的 ticket 文件保存到当前项目根目录的 `.tickets/` 目录（每张 ticket 一个文件），而不是 `.scratch/`。

## 编码规范

- 架构与控制流：遵循高内聚、低耦合原则；优先采用线性控制流，避免深层嵌套。
- 接口与参数：显式暴露内部状态与参数，仅在面向用户的外部接口设置默认值。
- 代码与静态约束：保持代码自解释，不编写文档与解释性注释，仅保留少量阐明设计动因（Why）的注释；以静态检查（Lint）替代人为约定。
