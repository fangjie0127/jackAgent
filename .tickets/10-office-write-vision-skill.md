# 10: Office 写入、视觉自查与 Office Skill

**What to build:** 提供 office 分组写入能力：office_create 与单一写入口 office_edit（仅白名单子命令 add / set / remove / batch / merge / raw-set），write 风险按 Approval Policy 审批；supports_vision 为 true 时注册 view_image；支持「生成 → 渲染 PNG → 看图 → 修正」闭环，无视觉模型或无 headless 浏览器时降级为 HTML 路径与 office_validate + view issues/stats 结构检查；内置 office Skill 提示词包；`doctor` 检查 headless 浏览器；完成「CSV 生成 3 页 PPT 并检查版式」与「Word 合同提取条款生成 Excel」两个端到端场景。

**Blocked by:** 09 Office 只读能力与 PDF、05 Workspace 边界与完整文件系统工具

**Status:** ready-for-agent

- [ ] CSV → 3 页 PPT，officecli validate 通过；有视觉模型与浏览器时渲染 PNG 自查并修正，否则走结构检查
- [ ] Word 合同 → 提取关键条款生成 xlsx，officecli validate 通过
- [ ] 白名单外 office_edit 子命令被拒绝
- [ ] office 写入在 ask 下触发审批
- [ ] supports_vision = false 时不注册 view_image；无浏览器时 office_render 降级为 HTML
- [ ] office Skill 在 office Mode 下注入，`doctor` 检查 headless 浏览器
