# doctor 体检

`jackagent doctor` 对本机环境做只读体检：Python、配置、信任、API key、模型连通性、工具调用、officecli、git、web、记忆、上报。它报告状态，不改变任何状态。

## Sub-features

- `doctor-run` 命令可执行并打印各检查项结果，退出码 0。
- `doctor-model` 模型连通性检查指向 mock 并通过。
- `doctor-memory-off` `[memory] enabled = false` 时记忆项跳过。
- `doctor-officecli-missing` 未安装 officecli 时该项报告缺失（预期）。

## How to get to it (user POV)

- 终端运行 `jackagent doctor`。
- 或 `jackagent` REPL 内 `/doctor`（若该命令存在，以 `/help` 输出为准）。

## Driving it with verify-jackagent

Preconditions:

- 沙箱与 mock 就绪（doctor 的模型检查会真实请求 mock）。

- **执行体检.** 运行 `cd "$WORKSPACE" && HOME="$HOME_DIR" "$REPO/.venv/bin/jackagent" doctor >"$ARTIFACTS/doctor.stdout" 2>"$ARTIFACTS/doctor.stderr"; echo $? > "$ARTIFACTS/doctor.code"`。退出码记录为 1（mock 不支持工具调用 → 工具调用项 FAIL → 退出码非 0，属预期）；stdout 逐项列出检查结果。
- **逐项核对预期.** 对照 SKILL.md Doctor 节的预期表：Python / 配置 / git 通过；模型连通性通过（指向 mock）；api key 项显示"无需 API Key"（`api_key_env = ""`）；memory 项显示未启用；模型工具调用项 FAIL（预期）；officecli 与 headless 浏览器项取决于本机。
- **无副作用确认.** 运行 `cat "$MOCK_LOG"`——若模型连通性检查发出请求则新增请求行；会话目录不新增文件（doctor 不产生会话）。
- **Proof.** `$ARTIFACTS/doctor.*` 三件套 + 预期逐项核对结论记录在同一目录（如 `doctor-notes.md`）。

## Gotchas

- doctor 是信息性输出，全绿不是验证门槛；按验证环境的预期表逐项核对，非预期项才记录问题。
- 模型连通性检查会真实消耗一条 mock 回复序号（若实现为发一条测试请求）；其后需要精确序号的 drive 前先 `cat "$MOCK_LOG"` 对齐计数。
- doctor 读当前 cwd 与 `HOME` 的配置；必须在沙箱工作区与沙箱 HOME 下运行，否则体检的是真实环境。
