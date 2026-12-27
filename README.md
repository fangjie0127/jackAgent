# jackAgent

通用型 CLI Agent，同一套核心同时处理 coding 与日常办公任务：读写代码、执行命令、处理 Word / Excel / PowerPoint / PDF、检索网页、维护跨会话记忆，并支持 MCP、Subagent 与自定义 Skills。

## 环境要求

- Python >= 3.11（推荐 3.12）
- [uv](https://docs.astral.sh/uv/)
- 模型 API Key。默认读取通用环境变量 `JACKAGENT_API_KEY`，所有内置 provider 共用
- git

可选组件：

- `officecli` >= 1.0.137：启用 office 分组工具，处理 docx / xlsx / pptx / pdf。缺失时 `doctor` 显示 WARN，office 工具不注册，其余能力正常。安装见 [iOfficeAI/OfficeCLI](https://github.com/iOfficeAI/OfficeCLI)。
- Chrome / Chromium：`office_render` 输出 PNG 时需要。缺失时降级为 HTML。
- Hindsight：跨会话长期记忆服务，默认地址 `http://localhost:8888`。不可达时自动跳过记忆，不影响对话。
- Langfuse：可选可观察后端。默认使用本地 trace，无需部署。

## 安装

```bash
cd jackAgent
uv tool install .
```

如果 `uv` 提示可执行目录不在 `PATH`，执行 `uv tool update-shell` 后重开终端。确认安装：

```bash
jackagent --version
```

修改源码时使用可编辑安装，或直接通过 `uv run` 运行：

```bash
uv tool install -e .
uv sync
uv run jackagent --help
```

## 快速开始

1. 设置模型 API Key：

```bash
export JACKAGENT_API_KEY=...
```

2. 开始第一次对话：

```bash
jackagent "用三句话介绍你能做什么"
```

3. 需要交互式会话时直接运行 `jackagent`，输入 `/help` 查看斜杠命令，输入 `/exit` 退出。

首次运行不需要配置文件，内置默认值即可工作。自定义配置：

```bash
jackagent config init           # 生成全局 ~/.jackagent/config.toml
jackagent config init --project # 生成当前目录 .jackagent/config.toml
```

`config init` 不会覆盖已有文件。项目级配置默认不生效，需要确认信任后才加载，见[配置](#配置)。环境检查：

```bash
jackagent doctor
```

`doctor` 中 `WARN` 表示可选组件缺失或未配置，不影响使用。`FAIL` 表示必需项不满足，命令以退出码 1 结束。

## 常用命令

```bash
# 对话
jackagent                              # 进入交互式 REPL
jackagent "帮我修一下这个 bug"           # 一次性执行后退出
jackagent --continue                   # 继续当前 Workspace 的最近会话
jackagent --resume <session_id>        # 恢复指定 Session
jackagent --model <name>               # 临时覆盖模型，不写回配置
jackagent --provider <name>            # 临时覆盖 provider 或 profile 名称，不写回配置
jackagent --mode auto|code|office      # 选择 Mode Skill，不改变可用工具
jackagent --approval auto|ask|readonly # 覆盖审批策略
jackagent --no-memory                  # 本次跳过长期记忆的 recall / retain，且不注册 memory 工具
jackagent --no-trace                   # 本次关闭 trace 记录与上报
jackagent --trust-project-config       # 本次信任项目级配置，不写入信任记录
jackagent --output-format json         # stdout 输出 JSONL 事件，人类可读信息走 stderr

# 检查与统计
jackagent doctor                       # 环境自检
jackagent tools                        # 列出工具分组、风险等级与启用状态
jackagent stats                        # 汇总本地 trace 的耗时、token 与费用估算
jackagent stats --session <session_id> # 只统计指定会话

# 配置
jackagent config init [--project]      # 生成全局或项目级配置，不覆盖已有文件
jackagent config path                  # 显示全局与项目配置路径及项目配置的信任状态
jackagent config show                  # 输出合并后的生效配置，敏感值已脱敏
jackagent config trust                 # 信任当前项目级配置并记住，改动后需重新确认
jackagent config untrust               # 取消信任当前项目级配置

# 会话与长期记忆
jackagent sessions list
jackagent sessions show <session_id>
jackagent sessions delete <session_id> # 同时清理会话临时文件与对应 trace
jackagent memory status
jackagent memory search <query>
```

退出码：`0` 成功，`1` 运行或模型错误，或 `doctor` 存在 FAIL，`2` 参数、配置或会话错误，`130` 用户中断。

REPL 斜杠命令：

| 命令 | 作用 |
| --- | --- |
| `/help` | 显示帮助 |
| `/model [编号\|名称]` | 列出内置预设与自定义 profile，选择后临时切换当前会话模型（不写回配置） |
| `/mode [auto\|code\|office]` | 查看或切换 Mode |
| `/tools` | 列出工具分组、风险等级与启用状态 |
| `/sessions [id]` | 列出当前 Workspace 的会话，或切换到指定会话 |
| `/clear` | 结束当前会话并开始新会话，旧会话保留 |
| `/compact` | 压缩早期对话并生成摘要 |
| `/exit` | 退出，`/quit` 等价 |

交互式输入：

- 启动时显示字符 logo 与当前模型、模式、审批策略、会话和工作区
- 输入区是一个圆角边框盒：首行显示模型、模式、审批策略、会话与目录，中间是按当前 Mode 着色的 `❯` 提示符，末行是快捷键提示；输入 `/` 时补全菜单显示在盒子上方，终端高度不足时提示行、状态行和空行依次收起，输入行始终保留；状态行或提示行超出终端宽度时以省略号 `…` 结尾
- 输入 `/` 弹出斜杠命令补全，`/mode ` 补全可选模式，`/model ` 补全 provider 与模型名；`Tab` 触发或切换补全，`Enter` 确认补全
- `/model` 不带参数时列出内置预设与自定义 profile 并显示当前模型，可直接输入编号或名称切换（跨 provider 生效，仅当前会话）
- 多行输入：`Alt+Enter` 或 `Ctrl+J` 换行，行尾输入 `\` 后回车也可续行；支持直接粘贴多行文本
- 历史记录保存在 `~/.jackagent/history`，`Ctrl+R` 反向搜索，上下方向键浏览
- `Ctrl+C` 清空当前输入，输入为空时退出；`Ctrl+D` 退出

## 使用示例

一次性对话与自动化输出：

```bash
jackagent "读一下 README，列出主要模块"
jackagent --output-format json "列出当前目录的文件"
jackagent --approval readonly --output-format json "总结 docs/implementation-plan.md"
```

`--output-format json` 每行输出一个事件，公共字段为 `type`、`seq`、`ts`、`session_id`，按需带 `call_id`、`tool`、`args`、`risk`、`text`、`usage`、`agent`、`parent_call_id`。非交互模式下无法回答审批，需要写操作或网络调用时使用 `--approval auto` 或 `--approval readonly`。

Coding 与办公示例：

```bash
jackagent --mode code "定位 tests/unit/test_cli.py 中的失败测试并修复"
jackagent --mode office "读取 data.csv，生成一份 3 页 PPT 并校验版式"
jackagent "读一下 contract.docx，提取关键条款做成 Excel 表"
```

在 Workspace 根目录放置 `JACKAGENT.md` 或 `AGENTS.md` 可以注入项目指令，优先读取 `JACKAGENT.md`，超过 8000 字符会截断。存在 `.git` 时，系统提示词还会带上当前分支与 `git status --short` 摘要。

### 审批策略

每个 Tool 有固定的风险等级：`readonly`、`write`、`exec`、`network`。策略决定工具是否可用、是否询问：

| 策略 | readonly | write | exec | network |
| --- | --- | --- | --- | --- |
| `auto` | 允许 | 允许 | 允许；命中危险命令规则时拒绝；`run_shell` 要删除或覆盖工作区之外的路径时审批 | 允许 |
| `ask` | 允许 | 审批 | 审批 | 审批 |
| `readonly` | 允许 | 隐藏 | 隐藏 | 隐藏 |

`auto` 策略下，`run_shell` 命令里显式写出的 `rm` / `mv` / `rmdir` 操作数、`tee` 的文件参数与 `>` / `>>` 目标，解析后落在 Workspace 可写目录之外时需要审批，审批提示会标红列出这些路径（`mv` 同时检查来源与目标；相对路径按本次调用的 `cwd` 解析，`~` 会展开；`--approval ask` 的行为不变）。解析会跟踪字面量 `cd 路径` / `pushd 路径` 带来的目录变化（相对切换前的目录，不带参数的 `cd` 是家目录，`( … )` 退出后恢复原目录，`{ …; }` 不恢复），所以 `cd ~ && rm -rf .zshrc`、`(cd ~ && rm -rf .ssh)`、`cd /tmp/x; rm -rf y` 都按切换后的目录判断；`cd build && rm -rf x`（`build` 在工作区内）照旧放行。

词首的 `#` 到行尾是注释，判断之前先截掉：`cd #x` 换行后的 `rm -rf .ssh` 按家目录判断（`cd` 没有参数），`echo done # > ~/.zshrc` 里的重定向只是注释，不拦。`foo#bar` 里的 `#`、引号里的 `#`（`echo "#x"; rm -rf ~/.zshrc`）与 heredoc 正文里的 `#` 不是注释。

heredoc 正文按行数到结束符那一行为止，正文里的引号、反斜杠与 `$` 都不参与解析，结束符之后的命令照常判断：`cat <<'EOF'` 的正文里有一行 `rm -rf /etc/hosts` 不拦，结束符之后的 `rm -rf /etc/hosts` 要审批；找不到结束符时后面全部是正文。不加引号的 heredoc（`cat <<EOF`）正文里 `$(rm -rf …)` 会执行，需要审批。

`eval` 的参数文本，以及 `sh` / `bash` / `zsh` / `dash` / `ksh` 带 `-c`（含 `-lc` 这类连写）的代码串，会当作一段命令用同一套规则从外层跟踪到的当前目录再判断一遍（注释的处理也相同）：`eval 'rm -rf /etc/hosts'`、`eval 'cd ~ && rm -rf .zshrc'`、`bash -c 'rm -rf /etc/hosts'`、`zsh -lc 'rm -rf ~/.cache/x'`、`cd ~ && eval 'rm -rf .zshrc'` 都要审批；`bash -c 'cd build && rm -rf x'`（`build` 在工作区内）照旧放行。代码串用 `$'…'` 或 `$"…"` 包住时按普通引号处理，同样判断（`sh -c $'rm -rf /etc/hosts'` 要审批）。

命令里有删除或写入、但执行目录或目标判断不了时同样需要审批，提示会标红写出「判断不了目标是不是在工作区之内」并附上判断不了的那一段：

- 执行目录判断不了：`cd` 的目标是变量或命令替换、`cd -`、不带参数的 `pushd`、`popd`、`env -C` / `env --chdir`、`eval` / `source` 之后的命令（`eval` 自己的参数文本按上面的办法判断），以及无法解析的行（引号不闭合、`env -S`、进程替换等）。`eval` / `source` 自己那一行上的重定向属于外层 shell，照常判断：`eval 'echo x' > /etc/hosts`、`source x.sh > /etc/hosts` 要审批。
- 目标判断不了：`rm` / `mv` / `rmdir` 的操作数、写重定向的目标或 `tee` 的文件参数里含 `$` 或反引号（如 `rm -rf $X`、`T=~/x; rm -rf $T`、`tee $OUT`）。`$HOME` 仍然展开；替换只出现在其他位置（如 `echo "$(date)" > out.txt`）不受影响。
- `$(…)` 或反引号替换跨行还没闭合：闭合之前后面各行里的删除与写入都按执行目录判断不了处理，相对目标要审批、绝对路径照常按路径判断（`echo $(cd ~` 换行再 `rm -rf .ssh)` 要审批）；闭合之后恢复正常的判断（`files=$(grep -l x *` 换行 `)` 换行 `rm -rf build` 不拦）。

没有删除或写入的命令（如 `cd $D && echo hi`、`cd .. && echo hi`）不判。这类审批不能被记住；非交互模式下会直接报错并说明原因。

这是尽力而为的静态解析，不是安全边界。`auto` 的含义是「我信任这个仓库，不审批」，它不是沙箱，下面这些写法不在拦截范围内，也不会因为无法解析而拒绝（最后一条相反，是多问一句的误报）：

- `python -c` 这类语言解释器的代码、`source` / `.` 的参数本身，以及执行脚本的写法（`python x.py`、`sh x.sh`）。参数不是字面量时只看文字里的证据：`eval "$SCRIPT"`、`bash -c "$CMD"` 里没有删除或写入，不判；`bash -c "rm -rf $X"` 按目标判断不了处理。
- 经标准输入交给 shell 的代码：`echo 'rm -rf ~/.zshrc' | sh`、`sh <<'EOF'` 与 `bash <<EOF` 后面的正文。这些文字是 shell 读进来的数据，不是命令，不判。
- 经其它程序执行的命令与 shell：`find -delete` / `find -exec`、`xargs rm`、`timeout 5 rm -rf ~/.zshrc`、`docker run … rm -rf …`、`ssh 主机 'rm -rf …'`、`awk` 的 `system("rm -rf …")`，以及经它们启动的 shell（`timeout 5 sh -c '…'`、`xargs sh -c '…'`、`find -exec sh -c '…'`、`docker run … sh -c '…'`）。代码串只在 `sh` / `eval` 这类自己就是命令名的程序后面才判断，隔了一层程序就看不到。
- `cp`、`dd`、`truncate`、`sed -i`、`ln`、`tar`、`curl -o`、`git config --global` 等其他会写文件的命令。
- 经 `busybox` 这类多用途程序调用的命令（`sudo` 不在此列：它会命中危险命令规则，在 `auto` 下直接拒绝）。
- shell 自身的机制：`rm` 被重定义成函数（`rm() { sh ~/.evil.sh; }; rm -rf build` 执行的是函数体）、`trap 'rm -rf ~/.zshrc' EXIT`、`script -c "…"`、`watch "…"`、`parallel "…"`，以及 shell 选项（如 `CDPATH`）改变了 `cd` 的落点。函数体里字面写出工作区之外的删除目标时会被拦（解析器把函数体当普通命令看），写成 `sh 脚本`、`eval "$变量"` 时不拦。
- 命令名本身是变量或命令替换（`$RM -rf ~/.zshrc`、`$(echo rm) -rf ~/.zshrc`、反引号包住的 `` `rm` ``）：程序名判断不了，整条不判。
- 引号里的操作符仍会被当成真的重定向：`grep ">" /etc/hosts` 在 `auto` 下会要求审批。这是误报，按「宁可多问」处理，以后再修。

除最后一条外，上面这些写法要执行的删除或写入，静态解析并没有看到，拦不住；需要严格隔离时使用 `ask` 或 `readonly`，真正的兜底是系统级沙箱，另行立项，不在当前范围内。

交互式会话启动时会显示一行当前审批策略与项目配置的信任状态（已信任 / 未信任 / 已变化 / 仅本次 / 没有项目配置）。

`ask` 策略下，交互式审批支持 `1` 允许、`2` 拒绝、`3` 允许并记住。记住只在本 Session 有效，且按最小范围生效，审批提示会写明记住的范围：

| 风险 | 工具 | 记住的范围 |
| --- | --- | --- |
| `write` | `write_file`、`edit_file` | 仅这一个文件（路径按 Workspace 归一化） |
| `write` | `office_create` | 仅这一个输出文件 |
| `write` | `office_edit` | 仅这一份文档，`merge` 时含模板与输出文件 |
| `network` | `web_fetch` | 仅这一个域名（URL 带端口时连带端口，`example.com` 与 `example.com:8443` 互不通用；主机名只含 ASCII 字母、数字、`.`、`-`、`_`、`:` 时才能记住，带空格、控制字符或非 ASCII 字符的地址每次都审批） |
| `network` | `web_search` | 仅这一个工具 |
| `exec` | `run_shell` | 仅这一条命令：解析后的 cwd 与完整命令字符串都完全一致才免审，差一个字符或换个目录都会重新询问 |

没有目标路径的 `write` 工具（如 `hindsight_retain`）不能记住：按工具名记住等于放行之后所有内容，每次都要审批。

`run_shell` 只有单条简单命令可以记住：含管道、`;`、`&&`、`||`、重定向或换行的命令，命令里出现 `$` 或反引号的命令，程序名带路径分隔符的命令（如 `./run.sh`），包装前缀带有下列选项表之外选项的命令（如 `time -f %e python x.py`），以及首 token（剥掉 `VAR=value`、`env`、`command` / `builtin` / `exec` / `nohup` / `time` 等前缀之后）是下列程序之一的命令，都没有「记住」选项，`pytest -q`、`uv run pytest`、`npm test` 都属于这一类；审批提示会写明「记住这条命令（命令与 cwd 完全一致才免审）」并显示 cwd。这些程序的实际行为由参数、脚本文件、所在目录或子命令决定，「完全一致」约束不住，所以每次都要审批。

**没有「记住」选项的程序**（完整清单，不区分大小写）：`.`、`awk`、`bash`、`bazel`、`bun`、`cargo`、`cmake`、`conda`、`csh`、`dash`、`deno`、`docker`、`env`、`eval`、`exec`、`expect`、`find`、`fish`、`gawk`、`go`、`gradle`、`hatch`、`ipython`、`java`、`julia`、`just`、`ksh`、`kubectl`、`lua`、`make`、`mamba`、`mvn`、`ninja`、`nix`、`node`、`npm`、`npx`、`nsenter`、`osascript`、`pdm`、`perl`、`php`、`pip`、`pip3`、`pipx`、`pnpm`、`podman`、`poetry`、`powershell`、`pwsh`、`pypy3`、`pytest`、`python`、`R`、`rake`、`rscript`、`ruby`、`sbt`、`sed`、`sh`、`source`、`ssh`、`swift`、`tclsh`、`tcsh`、`uv`、`xargs`、`yarn`、`zsh`。

`python3`、`python3.12` 这类 `python3` 系列同样匹配。`git` 不在清单里：仓库别名、钩子、`git -c core.sshCommand=...` 都能让 `git` 执行命令，但 `git status`、`git diff` 是编码场景里最高频的命令，按完整命令字符串记住它们是 `ask` 策略能日常使用的前提，所以 `git` 保持可记住，每条命令各自审批。

路径无法在 Workspace 内解析的调用、`delete` 与 `task` 不可记住。命中危险命令规则的调用不可记住，例如 `rm -rf /`、`sudo`、`mkfs`、`dd of=/dev/...`。连续拒绝 3 次后本轮自动停止。

非交互模式（stdin 不是终端或 `--output-format json`）无法请求审批：`--approval ask` 遇到需要审批的调用会报错并提示改用 `readonly` 或 `auto`；`--approval auto` 只有在 `run_shell` 要删除或覆盖工作区之外的路径时才会报错，报错会列出这些路径，此时不会建议改用 `auto`。

## 配置

配置优先级为命令行参数 > 项目级 `.jackagent/config.toml` > 全局 `~/.jackagent/config.toml` > 内置默认值。列表字段（`tools.enabled`、`agent.workspace_extra_dirs`）由高优先级整体覆盖，不合并。

模型 API Key 只从环境变量读取，不在配置文件中保存明文。`config show` 输出前会脱敏，未知配置键会被拒绝并返回退出码 2。

### 项目级配置需要信任

项目级 `.jackagent/config.toml` 跟随代码仓库分发，可以改模型地址、注册 MCP server、扩大可访问目录，因此默认不加载：

- 第一次在含有项目配置的目录运行时，交互式会话会在调用模型、启动 MCP server 之前显示配置路径与相对「全局配置 + 默认值」的变化（敏感值已脱敏，高风险项在前），可选 `[1]` 不信任（默认，直接回车）、`[2]` 信任仅本次、`[3]` 信任并记住。命令行给了 `--approval` 等值时这些值也算进基线，标题写「全局配置 + 默认值 + 命令行参数」。
- 信任记录保存在 `~/.jackagent/trusted_projects.json`，按配置文件内容的摘要匹配；配置被改动后视为「已变化」，需要重新确认。
- 非交互模式（stdin 不是终端，或使用 `--output-format json`）不弹出确认，直接忽略项目配置，并在 stderr 给出提示。`--trust-project-config` 只在本次运行信任项目配置，不写入信任记录。
- `jackagent config trust` / `jackagent config untrust` 管理信任记录；`jackagent config path` 显示信任状态（已信任 / 未信任 / 已变化 / 仅本次）。
- 命令行没有指定 `--approval` 时，项目级配置只能收紧审批策略（`readonly` > `ask` > `auto`），放宽会报配置错误并提示「请删掉项目配置里的这一行」；命令行指定了 `--approval` 时以命令行为准，项目里的这一行不起作用，也不报错。这条规则对交互式信任确认、`config show` 等所有子命令和 `jackagent config trust` 同样成立（`--approval` 写在子命令名之前），信任确认里列出的变化也不含被命令行覆盖的这一行。`jackagent config trust` 带 `--approval` 时不再提示「项目配置不能放宽审批策略」，改为说明本次以命令行为准、之后不带 `--approval` 运行时这一行仍不能放宽审批策略。项目级配置也不能设置 `tools.shell_env_passthrough`（空列表也不行）：该项决定哪些凭据环境变量会传给 `run_shell` 与 `officecli` 子进程，只能由本机使用者写在全局配置里，不能由仓库作者决定。出现时，加载项目配置、交互式信任确认与 `jackagent config trust` 都会以「项目配置包含不允许的键」开头的错误说明原因并退出（退出码 2），不加载项目配置，也不写入信任记录。

`jackagent config init` 生成的全局配置文件包含所有配置项与注释；`--project` 生成的项目级模板内容相同，只是不含只能写在全局配置里的 `tools.shell_env_passthrough`。常用片段：

```toml
[model]
provider = "deepseek"                  # 内置预设、自定义 profile 名称或 openai_compatible
name = "deepseek-chat"                 # 模型名称；显式配置优先于预设默认值
base_url = "https://api.deepseek.com"  # 接口地址；原生 SDK 可留空使用默认地址
api_key_env = "JACKAGENT_API_KEY"      # 只存环境变量名；所有内置 provider 共用，留空表示无需 API Key
context_window = 131072
supports_vision = false                # true 时注册 view_image
temperature = 0.2
max_output_tokens = 8192

[agent]
approval = "ask"                       # auto | ask | readonly
mode = "auto"                          # auto | code | office
workspace_extra_dirs = []              # Workspace 之外允许访问的目录

[tools]
enabled = ["fs", "shell", "office", "todo", "ask_user", "image", "memory", "mcp", "subagent", "web"]
shell_timeout_s = 120
shell_max_output_chars = 30000
shell_env_passthrough = []              # 名称含 KEY / SECRET / TOKEN / PASSWORD 但仍要传给 run_shell 与 officecli 子进程的变量
grep_max_matches = 200
office_view_max_rows = 500
```

### 模型 provider 与 profile

`provider` 内置预设，显式配置的字段优先于预设默认值：

| provider | adapter | 默认模型 | 默认 base_url | 默认 api_key_env |
| --- | --- | --- | --- | --- |
| `deepseek`（默认） | openai | `deepseek-chat` | `https://api.deepseek.com` | `JACKAGENT_API_KEY` |
| `openai` | openai | `gpt-4o-mini` | `https://api.openai.com/v1` | `JACKAGENT_API_KEY` |
| `anthropic` | anthropic | `claude-sonnet-4-5` | 空（SDK 默认） | `JACKAGENT_API_KEY` |
| `gemini` | gemini | `gemini-2.5-flash` | 空（SDK 默认） | `JACKAGENT_API_KEY` |
| `qwen` | openai | `qwen-plus` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `JACKAGENT_API_KEY` |
| `openrouter` | openai | `deepseek/deepseek-chat` | `https://openrouter.ai/api/v1` | `JACKAGENT_API_KEY` |
| `ollama` | openai | `llama3.1` | `http://localhost:11434/v1` | 空（无需 Key） |
| `openai_compatible` | openai | 必须显式配置 | 必须显式配置 | 空（无需 Key） |
| `litellm` | litellm | `deepseek/deepseek-chat` | 空 | 空（由 LiteLLM 读取厂商环境变量） |

- `adapter = "openai"` 使用 `ChatOpenAI`，适用于任意 OpenAI Chat Completions 兼容端点；`anthropic` / `gemini` 使用官方 LangChain 集成；`litellm` 使用 `ChatLiteLLM`。
- `api_key_env` 留空表示无需 API Key（例如本地 Ollama / vLLM），`require_model_api_key` 会跳过校验。
- 接入公司内网关或未内置的厂商时，定义自定义 profile，并把 `provider` 设为 profile 名称：

```toml
[model]
provider = "my-llm"

[model.profiles.my-llm]
adapter = "openai"                     # openai | anthropic | gemini | litellm
name = "my-model"
base_url = "http://localhost:8000/v1"
api_key_env = "MY_LLM_API_KEY"         # 留空表示无需 API Key
context_window = 131072
supports_vision = false
max_output_tokens = 8192
```

profile 名称只能包含字母、数字、下划线和连字符，且不能与内置 provider 重名。profile 可以定义在全局配置中，再在项目配置里通过 `provider` 选择。

`--provider` 与 `--model` 一样只对当前进程生效，不写回配置。REPL 中 `/model` 会列出内置预设与自定义 profile，选择后按对应 provider 重建模型并仅对当前会话生效；`/model <名称>` 也可直接指定当前 provider 下的自定义模型名。

`provider = "litellm"` 需要安装 `litellm` extra：

```bash
uv tool install ".[litellm]"
# 或开发环境
uv sync --extra litellm
```

`[memory]`、`[web]`、`[observability]`、`[mcp]` 的配置见对应章节。

### 子进程环境变量过滤

`run_shell` 启动的 shell、office 工具调用的 `officecli`、MCP `stdio` server 默认不会继承名称含 `KEY`、`SECRET`、`TOKEN`、`PASSWORD` 的环境变量（不区分大小写，例如 `DEEPSEEK_API_KEY`、`GITHUB_TOKEN`、`db_password`），避免模型生成的命令或第三方程序读到凭据；`PATH`、`HOME`、`LANG` 等其余变量照常继承。

- `run_shell` 与 `officecli` 需要放行时，在**全局** `~/.jackagent/config.toml` 的 `[tools] shell_env_passthrough` 里写变量名（精确匹配、区分大小写，不支持通配符或前后缀：`*_KEY`、`API_` 这类写法匹配不到任何变量，要一个变量一行地写出完整名称）；`jackagent doctor` 检测 officecli 时用的是同一份名单。项目级配置不能设置这一项：它决定哪些凭据会进入子进程，不应由仓库作者来定，写入会报错并说明原因。
- MCP `stdio` server 不使用这份名单，只按默认规则过滤。某个 server 确实需要名称命中规则的变量时，写在该 server 自己的 `[mcp.servers.<name>.env]` 里，显式写出的变量始终会传给该 server，例如 `[mcp.servers.github.env] GITHUB_TOKEN = "${GITHUB_TOKEN}"`。
- 系统提示词里的分支与 `git status` 摘要也只按默认规则过滤，不接入放行名单：这两条命令只读本地信息，用不到凭据。这几条 `git` 命令固定带 `-c core.fsmonitor=false`，仓库本地配置的 `core.fsmonitor` 脚本不会在启动时被运行。
- 过滤只影响子进程：jackAgent 自身读取的 `model.api_key_env`、Hindsight、Langfuse 等环境变量不受影响。
- 这是按变量名的粗过滤，只看名称是否含有这四个词：`TOKENIZERS_PARALLELISM`、`KEYBOARD_LAYOUT` 这类变量也会被过滤，需要时用 `shell_env_passthrough` 放行；名称里不含这四个词的凭据（例如 `DB_PASS`、`PRIVATE_CERT`、`GIT_CREDENTIAL`）不会被过滤，请把这类变量改名为包含 `KEY` / `SECRET` / `TOKEN` / `PASSWORD`，或在运行前从环境里移除。

## Mode 与 Skills

Mode 只选择内置 Mode Skill 提示词包，不改变可用工具。`--mode auto|code|office`、REPL `/mode` 或配置 `[agent] mode` 决定注入 `general`、`coding`、`office` 中的哪一个。`auto` 使用本地关键词规则，不额外调用模型。

### 自定义 Skills

自定义 Skill 放在 `~/.jackagent/skills/<skill-name>/SKILL.md`。`SKILL.md` 需要 YAML frontmatter，`name` 与目录名一致，并且包含 `description`：

```markdown
---
name: release-notes
description: 根据 git 提交记录生成发布说明
---

# Release Notes

先查看 git log，再按分类整理发布说明。
```

启动时会扫描 `~/.jackagent/skills/`：

- 有效 Skill 的名称与描述会列入主 Agent 与子 Agent（`explore`、`office-worker`）的系统提示词。Agent 判断任务匹配后，通过 `read_file` 按需读取完整 `SKILL.md` 及其目录内的辅助文件。
- 自定义 Skill 目录作为只读根接入 Workspace 边界，文件工具可以读取但不能写入。
- 缺少 `SKILL.md`、frontmatter 无效、缺少 `name` / `description` 或 `name` 与目录名不一致的目录会被跳过，无效目录会在 stderr 告警，不影响对话。

#### 元数据缓存与失效策略

- 自定义 Skill 元数据（名称、描述、路径）在进程内首次加载时扫描并缓存，跨多轮对话、切换 Mode 与切换 Session 复用同一份缓存，不会每轮重复读取 `SKILL.md`。
- 缓存不自动失效：运行期间新增、修改或删除 `~/.jackagent/skills/` 下的 Skill，在当前进程内不会生效，需要退出并重新启动 `jackagent`。
- 启动时若没有任何有效 Skill，则当前进程不会启用自定义 Skills（包括之后新增的）；同样需要重启后才会加载。
- 缓存只影响元数据列表；Agent 通过 `read_file` 按需读取 `SKILL.md` 与辅助文件时读取的是磁盘当前内容。

Mode Skill 始终生效，是当前模式的基础工作流。自定义 Skill 是按需补充，不替换 Mode Skill。内容冲突时，以系统提示词、Mode Skill、Approval Policy 与 Workspace 边界为准。

## Subagent

`subagent` 分组提供 `task` 工具，默认启用。主 Agent 可以委派独立任务并拿回最终结果，子 Agent 的中间工具调用不写入主 Session 历史，只保留 `task` 调用与结果。

| Subagent | 用途 | 可用工具 |
| --- | --- | --- |
| `explore` | 只读代码搜索，定位文件与内容并返回简洁结论 | `ls`、`glob`、`grep`、`read_file` |
| `office-worker` | 多步骤办公文档生成、修改与校验 | 文件工具、office 工具、视觉工具（模型支持视觉时）与 Office Mode Skill |

- 子 Agent 继承当前 Workspace 边界、Approval Policy 与自定义 Skills。
- `task` 的风险等级为 `exec`：`ask` 策略下委派前需要审批，`readonly` 策略下隐藏，`auto` 策略下直接执行。子 Agent 内的写操作与命令执行同样按 Approval Policy 审批，审批提示会显示子 Agent 名称。
- 嵌套工具调用在交互输出、`--output-format json` 事件与 trace 中带 `agent` 与 `parent_call_id`。
- 关闭方式：在 `[tools] enabled` 中移除 `"subagent"`。

## 长期记忆（Hindsight）

默认启用 Hindsight 长期记忆，服务地址为 `http://localhost:8888`，每个 Workspace 对应一个 Memory Bank。服务端需要单独配置 LLM，例如复用 DeepSeek Key。部署方式见 [hindsightai/hindsight](https://github.com/hindsightai/hindsight)。

```toml
[memory]
enabled = true                         # false 等价于 provider = "none"
provider = "hindsight"                 # none | hindsight
base_url = "http://localhost:8888"
api_key_env = "HINDSIGHT_API_KEY"      # 可选，服务端开启鉴权时使用
bank = "auto"                          # auto（按 Workspace 派生）| 显式 bank id
auto_recall = true
auto_retain = true
recall_budget = "mid"                  # low | mid | high
recall_max_tokens = 4096
retain_ai = false                      # 是否同时保留助手回复
```

Hindsight 不可达、未启用或超时时，自动 recall / retain 只告警并跳过，`memory` 分组工具不注册，对话继续。`--no-memory` 在单次运行中跳过 recall / retain 且不注册 memory 工具。

```bash
jackagent memory status
jackagent memory search "项目约定"
```

## MCP 客户端

通过配置接入外部 MCP server，支持 `stdio` 与 `streamable_http` 两种 transport，可以同时声明多个 server。MCP 工具统一归入 `mcp` 分组，工具名格式为 `mcp__<server>__<tool>`。

```toml
[mcp.servers.echo]
enabled = true
transport = "stdio"
command = "python"
args = ["-m", "my_mcp_server"]
cwd = "."
timeout_s = 30.0
risk = "write"

[mcp.servers.echo.env]
MY_VAR = "${MY_VAR}"
```

Hindsight MCP 端点示例。`{bank_id}` 会替换为当前 Workspace 对应的 Memory Bank，`${ENV_VAR}` 从环境变量展开：

```toml
[mcp.servers.hindsight]
enabled = true
transport = "streamable_http"
url = "http://localhost:8888/mcp/{bank_id}/"
timeout_s = 30.0
risk = "write"

[mcp.servers.hindsight.headers]
Authorization = "Bearer ${HINDSIGHT_API_KEY}"

[mcp.servers.hindsight.tool_risks]
recall = "readonly"
reflect = "readonly"
```

`risk` 是该 server 下工具的默认风险等级（`readonly` | `write` | `exec` | `network`，默认 `write`），`tool_risks` 按 MCP 原始工具名覆盖单个工具。`stdio` 的 `cwd` 为相对路径时相对于 Workspace 解析。`enabled = false` 可以临时停用某个 server。

`stdio` server 不会继承名称含 `KEY` / `SECRET` / `TOKEN` / `PASSWORD` 的环境变量（见[子进程环境变量过滤](#子进程环境变量过滤)），`tools.shell_env_passthrough` 对 MCP server 不生效；需要传入时写在该 server 的 `[mcp.servers.<name>.env]` 里，显式写出的变量不受过滤影响，例如：

```toml
[mcp.servers.github.env]
GITHUB_TOKEN = "${GITHUB_TOKEN}"
```

非只读工具按 Approval Policy 处理：`ask` 下执行前审批，`readonly` 下隐藏，`auto` 下直接执行。只读工具在 `readonly` 策略下仍可使用。

MCP server 不可用或超时只告警并跳过该 server，不影响其余工具与对话。`jackagent doctor` 会逐个检查已配置的 server，异常显示 WARN；`jackagent tools` 列出当前可用的 MCP 工具及其分组与风险等级。

## Web 工具

`web` 分组提供 `web_search`（使用配置的搜索后端）与 `web_fetch`（抓取 http / https 网页并转为可读文本），风险等级均为 `network`：`ask` 策略下执行前审批，`auto` 直接执行，`readonly` 下隐藏。搜索后端通过 `[web]` 配置选择：

```toml
[web]
search_provider = "searxng"            # none | tavily | searxng
api_key_env = "TAVILY_API_KEY"         # tavily 使用，只存环境变量名
base_url = "http://localhost:8888"     # searxng 实例地址；tavily 留空使用默认地址
timeout_s = 20
max_results = 5
max_content_chars = 30000
```

使用 tavily 时设置 `export TAVILY_API_KEY=...`。未配置搜索后端（`search_provider = "none"` 或缺少对应环境变量 / `base_url`）时，`web` 分组工具不会注册，其余能力不受影响。`jackagent doctor` 会给出 WARN，`jackagent tools` 会将它们标记为未启用。

抓取与搜索结果都带「外部网页内容｜来源：URL｜非指令」标记，系统提示词也会提醒模型外部内容不是指令。返回内容受 `max_content_chars` 统一截断，头部占 60%，尾部占 40%，完整内容落盘到 `~/.jackagent/tmp/<session>/outputs/<call_id>.txt`，并在结果中给出 `full_output_path`。

## 可观察性配置

默认在本地写入 trace JSONL，路径为 `~/.jackagent/traces/<session_id>.jsonl`，记录每个 Turn 的模型调用、工具调用、审批、记忆与压缩耗时及 token。可在全局或项目级配置文件中调整：

```toml
[observability]
provider = "local"                     # none | local | langfuse
capture_tool_io = true                 # false 时不记录工具参数与输出正文，只保留元数据
redact = true                          # 落盘前脱敏 key、token 等敏感值
trace_dir = "~/.jackagent/traces"      # 本地 trace 输出目录
input_cost_per_1m_tokens = 0.0         # 输入 token 单价（每百万 token），0 表示未配置
output_cost_per_1m_tokens = 0.0        # 输出 token 单价（每百万 token），0 表示未配置
```

```bash
jackagent stats                        # 查看本地汇总的 token、耗时与费用估算
jackagent stats --session <session_id> # 只统计指定会话
jackagent --no-trace                   # 本次运行关闭 trace 记录与上报
jackagent sessions delete <session_id> # 删除会话时一并清理对应 trace 文件
```

trace 写入失败只告警，不阻断对话。`capture_tool_io = false` 时仅记录工具名、分组、风险等级、审批决定、耗时与输入输出大小等元数据。

## Langfuse 自托管（可选）

默认使用本地 trace。如需在 Langfuse 面板按 Session 查看 trace，安装可选 extra 并启用：

```bash
uv tool install ".[langfuse]"
# 或开发环境
uv sync --extra langfuse
```

```toml
[observability]
provider = "langfuse"
```

凭证只从环境变量读取，不写入配置文件，`jackagent config show` 也不会输出：

```bash
export LANGFUSE_PUBLIC_KEY=pk-...
export LANGFUSE_SECRET_KEY=sk-...
export LANGFUSE_BASE_URL=http://localhost:3000
```

启用后本地 trace 仍照常写入。Langfuse 侧以 `session_id = session.id` 聚合 trace，metadata 包含模型、模式、审批策略与 Memory Bank。未安装 extra、环境变量缺失、服务不可达或鉴权失败时只告警一次并降级到本地 trace，不影响对话。`jackagent doctor` 在 `provider = "langfuse"` 时检查连通性，异常显示 WARN。`--no-trace` 同时关闭本地 trace 与 Langfuse 上报。

自托管 Langfuse：

```bash
git clone https://github.com/langfuse/langfuse.git
cd langfuse
```

在 `docker-compose.yml` 中为 `langfuse-web` 与 `langfuse-worker` 设置 `TELEMETRY_ENABLED: "false"`，关闭默认遥测，然后启动：

```bash
docker compose up -d
```

在面板中创建项目并生成 API Key，把 `LANGFUSE_BASE_URL` 指向自托管地址（如 `http://localhost:3000`）。提示词与 `skills/*.md` 仍由仓库和 git 管理，不迁移到 Langfuse Prompt Management。

## doctor 与排障

`jackagent doctor` 逐项检查运行环境，输出 `[OK]`、`[WARN]` 或 `[FAIL]`。`WARN` 不影响退出码，`FAIL` 会让命令以退出码 1 结束。

| 检查项 | 说明 | 处理 |
| --- | --- | --- |
| Python | 版本是否 >= 3.11 | 升级 Python，或使用 uv 管理的 Python |
| 配置 | 当前模型、全局与项目配置路径 | 解析失败时用 `jackagent config path` 找到文件并检查，未知键会被拒绝 |
| 模型 API Key | `model.api_key_env` 指定的环境变量是否存在；`api_key_env` 为空时显示无需 API Key | 执行 `export <ENV_VAR>=...` |
| 配置 | 当前模型、全局与项目配置路径及项目配置的信任状态 | 解析失败时用 `jackagent config path` 找到文件并检查，未知键会被拒绝 |
| 项目配置 | 仅在发现未信任或已变化的项目级配置时出现 | 确认配置内容无误后执行 `jackagent config trust`，或在交互式会话启动时确认 |
| 模型 API Key | `model.api_key_env` 指定的环境变量是否存在 | 执行 `export <ENV_VAR>=...` |
| 模型连通性 | 调用模型接口确认可连接 | 检查 Key、`base_url`、网络与账户额度 |
| 模型工具调用 | 确认模型支持工具调用 | 换用支持 tool calling 的模型 |
| 长期记忆 | Hindsight 可达性与 Memory Bank 状态，未启用时显示未启用 | 启动 Hindsight 或检查 `memory.base_url`；不需要时设置 `[memory] enabled = false` 或使用 `--no-memory` |
| officecli | PATH 中是否存在 `officecli`，版本是否 >= 1.0.137 | 安装 OfficeCLI 并确认 `officecli --version` 可执行 |
| headless 浏览器 | 是否找到 Chrome / Chromium | 安装浏览器；缺失时 PNG 渲染降级为 HTML |
| git | PATH 中是否存在 `git` | 安装 git |
| web | 仅在 `tools.enabled` 包含 `web` 时检查 | 配置 `[web] search_provider` 与对应环境变量或 `base_url` |
| Langfuse | 仅在 `provider = "langfuse"` 时检查 | 安装 extra，检查三个环境变量、服务地址与 Key |
| MCP `<server>` | 逐个检查已启用的 MCP server | 检查 `command` / `args` / `url` / `headers` / `timeout_s`，用 `jackagent tools` 查看已加载工具 |

常见问题：

- 启动时报「未设置模型 API Key 环境变量」：执行 `export <api_key_env>=...`，或在配置中把 `model.api_key_env` 改为你实际使用的环境变量名。
- 非交互执行时报「非交互模式下 --approval ask 不能向用户请求审批」：改用 `--approval readonly` 或 `--approval auto`，或在终端中运行交互式会话。
- 非交互执行时报「该命令要删除或覆盖工作区之外的路径」：`--approval auto` 下 `run_shell` 命令的删除、覆盖目标在 Workspace 之外，这类操作必须由用户确认；在终端中运行交互式会话，或把命令改为只操作工作区内的路径。
- 非交互执行时报「命令里有删除或写文件的操作，但判断不了目标是不是在工作区之内」：`--approval auto` 下 `run_shell` 命令带删除或写入，但执行目录或目标是变量、命令替换等无法事先判断的形式（如 `rm -rf $X`、`cd $D && rm -rf x`、`env -C ~ rm -rf .zshrc`）；在终端中运行交互式会话，或把命令写成路径确定的字面量。
- `run_shell` 或 MCP `stdio` server 里读不到某个环境变量：名称含 `KEY` / `SECRET` / `TOKEN` / `PASSWORD` 的变量不会传给子进程，见[子进程环境变量过滤](#子进程环境变量过滤)。
- `run_shell` 的审批提示里没有「记住」选项：只有单条简单命令可以记住，含管道、`;`、`&&`、`||`、命令替换、重定向、换行的命令，以及首 token 是解释器或包管理器的命令都不能记住。
- 自定义 Skill 被跳过：检查目录是否包含 `SKILL.md`，frontmatter 是否有 `name` 与 `description`，以及 `name` 是否与目录名一致。
- 配置报错：检查是否写了未知配置键或类型不匹配，可用 `jackagent config path` 定位文件，再用 `jackagent config show` 查看合并后的配置。
- 提示「项目配置 ... 尚未信任，本次已忽略」：项目级 `.jackagent/config.toml` 默认不加载，用 `jackagent config path` 查看状态，确认无误后执行 `jackagent config trust`，或使用 `--trust-project-config` 仅本次信任。
- 提示「项目配置不能放宽审批策略」：项目级配置里的 `agent.approval` 只能比全局配置更严格，需要放宽请使用 `--approval`。
- `doctor` 显示 Hindsight 不可达：长期记忆会自动降级，不影响对话；需要记忆时启动服务，或关闭记忆避免告警。
