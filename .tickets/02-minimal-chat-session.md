# 02: 最小对话闭环与 Session 持久化

**What to build:** 端到端的最小对话：用户通过一次性命令或 REPL 输入任务，Agent 以默认 DeepSeek OpenAI 兼容模型流式回答，并可调用只读文件工具（ls / read_file / glob / grep）与 ask_user；每轮以统一 Event 驱动界面渲染与 `--output-format json`（stdout 仅 JSONL 事件，人类提示走 stderr）；Session 以 JSONL 持久化并绑定 Workspace，支持 `--resume <id>`、`--continue`、`--model` 临时覆盖；`doctor` 检查模型连通性与工具调用能力；模型错误（鉴权、限流、上下文超限、网络）有明确映射与退避重试。

**Blocked by:** 01 项目骨架与配置系统

**Status:** ready-for-agent

- [ ] `jackagent "读一下 README 并总结"` 能流式回答并调用只读文件工具
- [ ] REPL 支持 `/help`、`/model`、`/sessions`、`/exit`，流式渲染 Markdown 与工具调用卡片
- [ ] `--output-format json` 输出每行一个带 `type` / `seq` / `ts` / `session_id` 的 Event，stdout 与 stderr 分离
- [ ] Session JSONL 记录 user_message / tool_call / tool_result / assistant_message；`--resume` 追加写同一文件；`--continue` 只匹配当前 Workspace
- [ ] 模型鉴权失败、限流、网络错误有明确提示，限流按指数退避重试 3 次
