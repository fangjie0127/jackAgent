# 01: 项目骨架与配置系统

**What to build:** 建立可安装的 `jackagent` CLI 项目骨架与配置系统：`uv tool install -e .` 后可用 `jackagent --help` / `--version`，支持 `config init [--project]`、`config path`、`config show`；配置按命令行 > 项目级 > 全局 > 默认值合并，列表字段整体覆盖；配置校验失败给出明确错误；`config show` 对密钥类值脱敏；所选模型 provider 的 API Key 环境变量未设置时启动即报错并提示 `export`；`doctor` 骨架输出基础环境检查；建立 ruff / mypy / pytest 与 CI 基线；定义统一退出码 0 / 1 / 2 / 130。

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] `uv tool install -e .` 后 `jackagent --help`、`jackagent --version`、`jackagent config path`、`jackagent config init [--project]` 正常
- [ ] `jackagent config show` 体现项目级覆盖全局、列表字段整体覆盖、密钥类值脱敏
- [ ] 非法配置（未知键、类型错误）返回退出码 2 且错误信息可定位
- [ ] 缺失模型 API Key 环境变量时启动报错并提示 `export`，不进入 REPL
- [ ] ruff、mypy、pytest 与 CI 工作流基线通过
