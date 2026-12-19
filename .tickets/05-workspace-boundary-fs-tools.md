# 05: Workspace 边界与完整文件系统工具

**What to build:** 让文件系统工具覆盖完整读写能力（ls / read_file / write_file / edit_file / delete / glob / grep），并通过 Workspace 路径边界限制访问：默认只能访问会话启动的 cwd 与 workspace_extra_dirs，路径经规范化后校验（防符号链接逃逸），越界直接拒绝并说明原因；工具可用性由分组开关控制，未启用分组不注册；write 类操作按 Approval Policy 走审批；与 `jackagent tools` 展示保持一致。

**Blocked by:** 04 Approval Policy 与 HITL 审批闭环

**Status:** ready-for-agent

- [ ] Workspace 内可创建、修改、删除文件，写操作在 ask 下触发审批
- [ ] 越界路径与符号链接逃逸被拒绝并返回原因
- [ ] 关闭 fs 分组后文件工具不出现在模型可见 Tool 列表
- [ ] 边界校验、符号链接、分组开关有单元测试覆盖
