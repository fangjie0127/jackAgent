# 用 OfficeCLI 作为 Office 文档引擎

选择外部二进制 OfficeCLI（Apache-2.0，单文件自包含 .NET 运行时，无需安装 Office）承担 docx/xlsx/pptx 的读取、DOM 编辑与 HTML/PNG 渲染，因为其命令面向 agent 设计、全部支持 `--json`、错误码与修复建议结构化，且能实现「生成 → 渲染 → 修正」闭环。MVP 不实现 python-docx/openpyxl/python-pptx 回退，只保留封装接口。

## Considered Options

- **python-docx / openpyxl / python-pptx**：纯 Python、无外部二进制，但三种格式能力参差、缺少统一路径寻址与渲染能力，每个工具都要自建抽象。
- **依赖 Microsoft Office / LibreOffice**：需要安装重型软件，无头环境与跨平台不可控。

## Consequences

- `officecli` 缺失时 `doctor` 警告、office 工具不注册，其余能力不受影响。
- PNG 截图依赖本机 headless 浏览器；无浏览器时 `office_render` 降级为输出 HTML 路径。
- 将来若需替换引擎，只需改 `tools/office.py` 封装层。
