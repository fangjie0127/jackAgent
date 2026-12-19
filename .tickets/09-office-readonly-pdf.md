# 09: Office 只读能力与 PDF

**What to build:** 将 OfficeCLI 封装为 office 分组只读 Tool（office_view / office_query / office_validate / office_render / office_help），统一 `--json` 调用并解析，非零退出码转为含 stderr 摘要与修复建议的结构化错误返回模型；支持 PDF 读取；渲染产物输出到会话临时目录不污染 Workspace；`officecli` 缺失时 office 分组不注册且 `doctor` 告警，其余能力不受影响；`doctor` 检查 officecli 是否在 PATH 及版本是否满足最低要求。

**Blocked by:** 05 Workspace 边界与完整文件系统工具

**Status:** ready-for-agent

- [ ] 可读取 docx / xlsx / pptx 并做精确查询、校验与 HTML 渲染
- [ ] 可读取 PDF 内容
- [ ] 工具失败时模型收到结构化错误并能据此重试
- [ ] officecli 缺失时 office Tool 不注册、`doctor` 告警、其余功能正常
- [ ] 渲染产物写入会话临时目录，不污染 Workspace
