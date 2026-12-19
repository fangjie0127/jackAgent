# jackAgent

通用型 CLI Agent，同一套核心同时处理 coding 与日常办公任务。

## 环境要求

- Python >= 3.11（推荐 3.12）
- [uv](https://docs.astral.sh/uv/)

## 安装

```bash
uv sync
uv tool install -e .
```

## 快速开始

```bash
jackagent config init
export DEEPSEEK_API_KEY=...
jackagent
```

常用命令：

```bash
jackagent --help
jackagent --version
jackagent config path
jackagent config show
jackagent doctor
```

配置优先级为命令行参数 > 项目级 `.jackagent/config.toml` > 全局 `~/.jackagent/config.toml` > 内置默认值；列表字段由高优先级整体覆盖。模型 API Key 只从环境变量读取，不在配置文件中保存明文。
