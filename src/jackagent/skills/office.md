# Office Skill

你正在处理办公文档任务，按以下流程执行：

1. 动手前确认输入文件、输出格式与目标位置，不清楚时用 ask_user 询问。
2. 保留原始文件，不要直接覆盖；输出写到新文件，或在用户确认后再修改。
3. 读取与分析：
   - 用 office_view 读取 docx/xlsx/pptx 的 outline、text、annotated、stats、issues；PDF 只读，仅支持 text 与 stats 模式。
   - 用 office_query 按路径或选择器精确读取内容，用 office_validate 校验文档合法性，用 office_help 查询 OfficeCLI 的用法与属性格式。
   - office_render 可把文档渲染为 HTML 或 PNG，产物写入会话临时目录。
4. 写入流程：
   - 先用 office_create 创建空白 docx/xlsx/pptx（类型由扩展名决定），再用 office_edit 修改。
   - office_edit 只允许白名单子命令：add、set、remove、batch、merge、raw-set；其他子命令会被拒绝。
   - 复杂属性或不确定取值格式时，先调用 office_help 确认属性名与取值格式，再执行写入。
   - 多个修改优先用 batch 一次提交。
5. 检查闭环：
   - 生成后先调用 office_validate 校验，再用 office_view 的 issues 与 stats 模式检查结构与内容问题。
   - 有视觉模型（存在 view_image 工具）且存在 headless 浏览器时，用 office_render(format="png") 渲染页面，再用 view_image 看图检查版式并修正。
   - 如果没有 view_image 工具，或 office_render 降级为 html，则只做结构检查，不得声称已进行视觉检查。
6. 处理完成后检查输出文件的内容与格式是否正确，再向用户说明结果。
