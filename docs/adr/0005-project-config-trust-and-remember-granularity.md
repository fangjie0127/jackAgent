# 项目级配置需要信任，并按最小范围记住审批

项目级 `.jackagent/config.toml` 跟随代码仓库分发，能改模型地址、注册会启动子进程或连接远端的 MCP server、扩大 Workspace 之外的目录，等同于让仓库作者在用户机器上做配置决定；而 `ask` 策略的「允许并记住」原先按工具名整类放行，记住一次 `write_file` 就等于放行本会话内所有文件的写入。因此把项目级配置改为默认不生效、确认信任后才加载，并让记住的审批按最小范围（文件、域名、工具、命令）生效。信任逻辑放在独立的 `security/trust.py`，`config.py` 只依赖它，反向不依赖。

## Considered Options

- **维持现状（项目配置直接生效）**：零交互，但克隆一个仓库就在用户机器上生效任意配置，风险最高。
- **按目录白名单，不校验内容**：交互最少，但项目配置被改动（例如仓库更新）后不再经过确认。
- **按配置内容摘要记录信任**：配置任何改动都会让信任失效，需要重新确认；记录文件只有一个（`~/.jackagent/trusted_projects.json`），实现与审计都简单。采用。
- **记住审批按工具名（现状）**：实现最简单，但范围过宽。
- **记住审批一律不可用**：最安全，但 `ask` 策略下高频操作会被反复打断。
- **记住审批按最小范围**：路径经 `WorkspaceBoundary` 归一化后作为范围，域名按 `web_fetch` 的 host，无法解析范围的调用直接不可记住。采用。

## Consequences

- 信任记录按解析后的配置路径 + 文件内容 SHA-256 存储，状态有「未信任 / 已信任 / 已变化 / 仅本次」四种；默认未信任，`load_config` 跳过项目层并在 stderr 提示。
- 确认发生在 CLI 层（`cli.py`），位于 `load_config` 之后、`SessionRuntime` 构造之前，因此早于任何模型调用与 MCP 子进程启动；`config.load_config` 只接收已经决定好的 `ProjectTrust`，自身永不交互、永不写信任记录。
- 非交互模式（stdin 不是终端或 `--output-format json`）不弹出确认，直接忽略项目配置；`--trust-project-config` 仅本次信任，不写记录。
- 项目级配置只能收紧 `agent.approval`（`readonly` > `ask` > `auto`），放宽时报 `ConfigError`；命令行参数优先级最高，仍可放宽。
- 审批提示多一行「记住：仅此文件 / 仅此域名 / …」，键格式为 `风险:工具:范围`；`RememberedApprovals` 需要 `WorkspaceBoundary` 才能解析路径范围。
- 依赖项目配置的现有测试需要显式信任（写入信任记录或使用 `project_trust` 参数），`find_project_config` 不再把全局配置路径当作项目配置返回。

## run_shell 加固（阶段二）

本节在阶段二补充：子进程环境变量过滤、auto 策略下工作区外危险路径拦截、`run_shell` 按完整命令字符串记住。
