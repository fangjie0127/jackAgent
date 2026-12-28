# 记忆降级

Hindsight 不可达时，jackAgent 必须优雅降级：对话照常进行，记忆功能跳过并给出告警，不阻断主流程。这是 `[memory] enabled = true` 但服务缺失场景下用户可见的行为。

## Sub-features

- `mem-degrade` 记忆启用但 Hindsight 不可达：REPL/一次性对话照常完成，stderr 出现不可用告警。
- `mem-nomemory` `--no-memory` 跳过 recall/retain 且不注册 memory 工具：`/tools` 无 `hindsight_*`，对话无告警。
- `mem-tools-gone` 两种状态下 `hindsight_recall` / `hindsight_retain` / `hindsight_reflect` 都不出现在 `/tools`。

## How to get to it (user POV)

- 记忆配置启用但 Hindsight 服务没启动时正常使用 jackAgent。
- 任意运行加 `--no-memory`。

## Driving it with verify-jackagent

Preconditions:

- 沙箱与 mock 就绪；确认 8888 端口没有 Hindsight：`curl -sf http://127.0.0.1:8888/health || echo down`（期望 down；若在跑，换一个验证用端口并在配置里写 `[memory] base_url` 指向它）。

- **降级场景.** 把沙箱配置改为 `[memory] enabled = true`（保留默认 `base_url = "http://localhost:8888"`）。运行 `printf "你好\n/exit\n" | … "$REPO/.venv/bin/jackagent"`（形状见 features/repl-session.md，产物前缀 mem-degrade）。stdout 照常含回答；stderr 含记忆不可用告警（含"长期记忆"字样）；退出码 0。
- **--no-memory 场景.** 运行 `printf "/tools\n你好\n/exit\n" | … "$REPO/.venv/bin/jackagent" --no-memory`（产物前缀 mem-nomemory）。stdout 工具列表无任何 `hindsight_` 前缀；对话轮正常；stderr 无记忆告警。
- **工具二次确认.** `cat "$ARTIFACTS"/mem-*.stdout | grep -c hindsight` 两个场景合计为 0。
- **Proof.** 两个场景的 stdout/stderr/退出码三件套 + grep 结论。

## Gotchas

- 本机若恰好在跑 Hindsight，"不可达降级"场景会变成真实连接：先探测 8888，占用时把验证配置的 `base_url` 指向一个确定无服务的端口（如 `http://127.0.0.1:18999`）再测降级。
- 恢复验证配置时记得把 `[memory] enabled` 改回 `false`，避免后续 feature 意外连接共享 Hindsight。
- 告警走 stderr（`Renderer.human` 的人读通道），`--output-format json` 下同样如此；只查 stdout 会漏掉告警证据。
- 本 feature 只覆盖"服务不可达"与"--no-memory"；完整记忆写入/检索需要真实 Hindsight 服务与独立 bank，超出本地图当前范围，驱动前先在 features/README.md 登记。
