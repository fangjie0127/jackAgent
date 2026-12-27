# 项目级配置需要信任，并按最小范围记住审批

项目级 `.jackagent/config.toml` 跟随代码仓库分发，能改模型地址、注册会启动子进程或连接远端的 MCP server、扩大 Workspace 之外的目录，等同于让仓库作者在用户机器上做配置决定；而 `ask` 策略的「允许并记住」原先按工具名整类放行，记住一次 `write_file` 就等于放行本会话内所有文件的写入。因此把项目级配置改为默认不生效、确认信任后才加载，并让记住的审批按最小范围（文件、域名、工具、命令）生效。信任逻辑放在独立的 `security/trust.py`，`config.py` 只依赖它，反向不依赖。

## Considered Options

- **维持现状（项目配置直接生效）**：零交互，但克隆一个仓库就在用户机器上生效任意配置，风险最高。
- **按目录白名单，不校验内容**：交互最少，但项目配置被改动（例如仓库更新）后不再经过确认。
- **按配置内容摘要记录信任**：配置任何改动都会让信任失效，需要重新确认；记录文件只有一个（`~/.jackagent/trusted_projects.json`），实现与审计都简单。采用。
- **记住审批按工具名（现状）**：实现最简单，但范围过宽。
- **记住审批一律不可用**：最安全，但 `ask` 策略下高频操作会被反复打断。
- **记住审批按最小范围**：路径经 `WorkspaceBoundary` 归一化后作为范围，域名按 `web_fetch` 的 host（URL 带端口时连带端口；主机名只含 ASCII 字母、数字、`.`、`-`、`_`、`:` 时才算，带空白、控制字符、`%` 或非 ASCII 字符的主机各客户端解析出的主机可能不同，例如 `http://example。com/` 实际连的是 `example.com`），无法解析范围的调用直接不可记住。采用。

## Consequences

- 信任记录按解析后的配置路径 + 文件内容 SHA-256 存储，状态有「未信任 / 已信任 / 已变化 / 仅本次」四种；默认未信任，`load_config` 跳过项目层并在 stderr 提示。
- 确认发生在 CLI 层（`cli.py`），位于 `load_config` 之后、`SessionRuntime` 构造之前，因此早于任何模型调用与 MCP 子进程启动；`config.load_config` 只接收已经决定好的 `ProjectTrust`，自身永不交互、永不写信任记录。
- 信任只对「确认时读到的那一份内容」有效：`ProjectTrust` 带着算过哈希的原始字节，`load_config` 与「信任并记住」写入的哈希都从这同一份字节来，不再第二次读文件，确认与加载之间文件被替换也不会加载或记住没确认过的内容。`ProjectTrust.path` 与当前目录对应的项目配置对不上时（换目录后传入了别的项目的信任）按未信任处理：不加载，并在 stderr 告警。
- 非交互模式（stdin 不是终端或 `--output-format json`）不弹出确认，直接忽略项目配置；`--trust-project-config` 仅本次信任，不写记录。
- 项目级配置只能收紧 `agent.approval`（`readonly` > `ask` > `auto`），放宽时报 `ConfigError` 并提示删掉这一行；命令行显式指定 `--approval` 时跳过这项检查、以命令行为准（命令行参数优先级最高，仍可放宽）。命令行给了 `--approval` 等值时，信任确认与 `config trust` 的变化表把这些值也算进基线，标题写「全局配置 + 默认值 + 命令行参数」；`config trust` 带 `--approval` 时的提示说明本次以命令行为准，不再写「项目配置不能放宽审批策略」。
- 审批提示多一行「记住：仅此文件 / 仅此域名 / …」，键格式为 `风险:工具:范围`；`RememberedApprovals` 需要 `WorkspaceBoundary` 才能解析路径范围。没有目标路径的 WRITE 工具（如 `hindsight_retain`）不可记住：按工具名记住等于放行之后所有内容。只有 NETWORK 风险且没有目标路径的工具（`web_search`）仍按工具名记住。
- 依赖项目配置的现有测试需要显式信任（写入信任记录或使用 `project_trust` 参数），`find_project_config` 不再把全局配置路径当作项目配置返回。
- 信任库读写没有加锁：每次写入都是「读整个文件 → 改一条 → 原子替换」，只保证单个进程写出的文件是完整的。两个 `jackagent config trust` 并发时，后写的进程看不到先写的进程新加的条目，会把它覆盖掉；丢了的条目重新执行一次 `config trust` 即可恢复。这次不加锁。

## run_shell 加固（阶段二）

`run_shell` 与 MCP `stdio` server 原先继承完整环境变量，模型生成的命令或第三方 server 执行一条 `env` 就能读到 `DEEPSEEK_API_KEY` 之类的凭据；`auto` 策略下除了有限的硬拒绝规则，`rm -rf ../shared`、`mv ~/Documents /tmp`、`echo x > ~/.ssh/authorized_keys` 这类命令会直接执行；`run_shell` 的「允许并记住」按首 token 匹配，记住 `git status` 等于放行本会话内所有 `git` 命令。这三点都落在 `run_shell` 上，一并加固：解析与过滤逻辑放在新的 `security/shell.py` 与 `security/env.py`，`tools/shell.py`、`mcp/manager.py` 与 `security/policy.py` 只调用它们。

### 子进程环境变量

- **子进程不继承任何环境变量**：最严格，但 `PATH`、`HOME`、locale 全部丢失，绝大多数命令与 server 无法工作。
- **白名单（只传 `PATH` / `HOME` / `LANG` 等）**：最安全，但每引入一个工具（`uv`、`node`、nvm、代理设置）都要补白名单，容易悄悄坏掉。
- **黑名单（名称含 `KEY` / `SECRET` / `TOKEN` / `PASSWORD` 即不传）加全局放行名单**：零配置覆盖常见凭据命名，代价是误伤（`TOKENIZERS_PARALLELISM`）与漏网（名称不含这四个词的凭据）。采用，并在文档写明局限。

决定：过滤函数只有一份（`filter_subprocess_env`），jackAgent 自己拉起的子进程都经过它——`run_shell` 的 `Popen`、office 工具与 `detect_officecli` 调用的 `officecli`、MCP `_stdio_env`、系统提示词取分支与状态用的 `git`；MCP server 配置里显式写出的 `env` 永远传入（用户亲手配置，且常用于把 `${VAR}` 转交给可信 server）。

**放行名单作用于 `run_shell` 与 `officecli`，不拆成两份名单**：`[tools] shell_env_passthrough` 放行的是模型触发的子进程——模型生成的命令，以及模型发起的 office 工具调用——本来就应当是用户主动做出的决定，两者共用这一份名单。名单经 `OfficeSettings.env_passthrough` 由 `runner` 从全局配置显式传入各 office 工具，`jackagent doctor` 检测 officecli 时传的是同一份。MCP server 需要哪个变量，写在它自己的 `[mcp.servers.<name>.env]` 里就够了——显式、只对这一个 server 生效，出现在项目级配置里时会作为 `mcp.servers` 变化进入信任确认。让同一份名单再放行所有 stdio server，等于为 shell 的一项便利扩大凭据的可达范围，所以 MCP stdio 只按默认规则过滤。`git` 也只按默认规则过滤、不接入名单：这两条命令只读本地分支与状态，用不到凭据。这几条 `git` 命令固定带 `-c core.fsmonitor=false`：仓库本地配置的 `core.fsmonitor` 指向一个脚本，`git status` 会在任何审批之前、连 `readonly` 策略也拦不住地运行它。

放行名单只能来自全局配置：它决定哪些凭据会进入子进程，不应由仓库作者来定，因此项目层出现该键（空列表也一样）直接报错。这个错误单独成类（`GlobalOnlyConfigKeyError`），CLI 不用「配置错误」而用「项目配置包含不允许的键」开头，写明该项只能写在全局配置、原因（仓库作者不能替使用者决定哪些凭据进入子进程）与处理办法；加载、交互式信任确认和 `config trust` 三处都会遇到它，都是退出码 2、不加载项目配置、不写信任记录。`config init --project` 生成的项目级模板不含该键：模板里带着一个一信任就报错的键，等于生成的配置永远无法被信任。过滤只影响子进程，jackAgent 自身读取 `api_key_env` 的方式不变。

### `auto` 策略下工作区之外的删除 / 覆盖

- **只靠已有的硬拒绝规则**：零误报，但规则是有限的模式表，表外的误删会直接执行。
- **`auto` 下所有 `run_shell` 都改为审批**：等于取消 `auto`。
- **静态解析 `rm` / `mv` / `rmdir` 操作数、`tee` 的文件参数与 `>` / `>>` 目标，落在可写目录之外才审批；目录或目标判断不了、但命令里有删除或写入时同样审批**：覆盖 `auto` 下最常见、最不可逆的误操作，其余命令保持免审。采用。

决定：判定放在 `ApprovalPolicyEngine`（`action_for` 返回 `ASK`），复用现有 HITL 链路——`auto` 策略只给 `run_shell` 注册 `interrupt_on`，由 `when` 谓词决定是否中断；`ask` 策略不变。解析沿命令跟踪字面量 `cd` / `pushd` 带来的目录变化（`( … )` 退出后恢复、`{ …; }` 不恢复），所以 `cd ~ && rm -rf .zshrc` 按切换后的目录判断；词首的 `#` 到行尾是注释，截掉之后再判断。`eval` 的参数文本与 `sh` / `bash` / `zsh` / `dash` / `ksh` 带 `-c` 的字面量代码串当作一段命令，用同一套解析从外层跟踪到的当前目录再判断一遍：这些文字就是 shell 接下来要执行的命令，与直接写在命令里没有区别，不判断等于留了一条最短的绕路。同样的道理，heredoc 正文按行数到结束符那一行为止，正文里的引号不影响后面的行，结束符之后的命令照常判断；`$(…)` 或反引号替换跨行还没闭合时，后面各行里的删除与写入按目录判断不了处理；`eval` / `source` 自己那一行上的重定向属于外层 shell，照常判断；代码串用 `$'…'` / `$"…"` 包住时按普通引号处理。判断不了的情况不再直接跳过，而是分两种处理（都不可记住）：目录判断不了（`cd` 的目标是变量或命令替换、`cd -`、不带参数的 `pushd`、`popd`、`env -C`、`eval` / `source` 之后、无法解析的行）时，命令里带 rm / mv / rmdir / tee / 写重定向才审批，没有这些操作照旧不判；目标本身判断不了（操作数、重定向目标或 `tee` 的文件参数含 `$` 或反引号，`$HOME` 除外）时审批。原先的「宁可漏判也不因解析失败拦下正常命令」因此改成「拿不准且有破坏性就问一句」，但没有删除或写入的命令仍然不会因解析失败被拦下。这一层是尽力而为的，下面这些都不在覆盖范围内，文档明示：`python -c` 这类语言解释器的代码、`source` / `.` 的参数本身、执行脚本的写法（`python x.py`、`sh x.sh`）；经标准输入交给 shell 的代码（`echo '…' | sh`、`sh <<EOF` 加正文）；经其它程序执行的命令与 shell（`find -delete` / `-exec`、`xargs rm`、`timeout`、`docker run`、`ssh`、`awk` 的 `system()`，以及经它们启动的 shell）；`cp`、`dd`、`truncate`、`sed -i`、`ln`、`tar`、`curl -o`、`git config --global`；经 `busybox` 调用的命令（`sudo` 会命中危险命令规则，在 `auto` 下直接拒绝）；shell 自身的机制（`rm` 被重定义成函数、`trap`、`CDPATH` 改变 `cd` 的落点、`script -c`、`watch`、`parallel`）。这些写法要执行的删除或写入，静态解析并没有看到，拦不住；真正的兜底是系统级沙箱，另行立项。命令名本身是变量或命令替换（`$RM -rf …`、`$(echo rm) -rf …`）时程序名判断不了，同样不判。反方向的情况是误报：引号里的操作符仍按真的重定向处理，`grep ">" /etc/hosts` 会要求审批，按「宁可多问」处理，以后再修。`auto` 的含义仍是「我信任这个仓库，不审批」，不是沙箱；这一层是纵深防御而不是边界，文档明示，系统级沙箱以后单独做，这次不假装做出了边界。交互式弹审批并标红列出路径，且不可记住；非交互沿用 fail-closed，但报错改为解释路径并建议改到交互模式或只操作工作区内的路径，不再建议改用 `auto`。内置子 Agent（`explore` / `office-worker`）不绑定 `run_shell`，并按 deepagents 的默认行为继承主 Agent 的 `interrupt_on`，这一层只作用于主 Agent，不为子 Agent 另加拒绝逻辑。

### `run_shell` 按完整命令字符串记住

- **维持首 token**：可用性最好，但 `git`、`docker`、`npm` 这类多用途程序记住一次等于整类放行。
- **`run_shell` 一律不可记住**：最安全，但 `ask` 策略下反复执行同一条命令会被持续打断。
- **按完整命令字符串记住（完全一致才免审）**：与用户在审批提示里看到的内容一一对应，记住了什么就免审什么；代价是参数略有不同就要重新审批。采用。

决定：只有单条简单命令可记住。含管道、`;`、`&&`、`||`、重定向或换行的命令，命令里出现 `$` 或反引号的命令（变量与命令替换展开后是什么，静态看不出来），以及首 token（剥掉 `VAR=value`、`env`、`command` / `builtin` / `exec` / `nohup` / `time` 等前缀之后）是解释器或包管理器（`sh`、`python` / `python3`、`node`、`uv`、`npx`、`make` 等）、程序名带路径分隔符（`./run.sh`，实际执行哪个文件取决于目录）的命令没有「记住」选项——它们的实际行为由参数、脚本文件或子命令决定，「完全一致」约束不住。包装前缀只按一张有限的选项表剥离（`env` 的 `-u` / `-C` / `-S` / `-P` / `--unset` / `--chdir` / `--split-string`，`time` 的 `-f` / `-o` 等），出现表外的选项说明前缀剥不干净、看不出真正执行的程序，同样不可记住。记住键 `风险:工具:范围` 的范围是「经 `WorkspaceBoundary` 解析后的 cwd + 换行 + 完整命令字符串」：同一条命令换个目录执行，删掉的可能是另一个文件；cwd 越界解析不了时不可记住。审批提示写明「记住这条命令（命令与 cwd 完全一致才免审）」并同时显示 cwd；工作区之外删除 / 覆盖、以及目标判断不了的调用不可记住。

不可记住的程序清单（`security/shell.py` 的 `INTERPRETER_PROGRAMS`，完整列表以 README 为准，测试校验两者一致）按「能否借参数、脚本文件或子命令执行任意代码」划定，除 shell 与语言解释器外还包括：`awk` / `sed` / `find`（`system()`、`e` / `w`、`-exec` / `-delete`）、`ssh`（远端执行）、`docker` / `podman` / `kubectl` / `nsenter`（进入容器或宿主执行）、`poetry` / `pdm` / `hatch` / `pipx` / `conda` / `mamba` / `nix` / `just` / `bazel` / `gradle` / `mvn` / `sbt` / `rake`（`run` / `exec` 子命令，或运行仓库里的构建脚本）。程序名按小写后的 basename 匹配，`R`、`/usr/local/bin/docker` 同样命中。

**`git` 不进清单**：仓库别名（`!cmd`）、钩子、`git -c core.sshCommand=...` 同样能让 `git` 执行命令，按上面的标准它本该在清单里；但 `git status` / `git diff` / `git log` 是编码场景里最高频的 `run_shell` 命令，把 `git` 划为不可记住意味着 `ask` 策略下每次 `git status` 都要审批，用户会被迫关掉审批。取舍是让 `git` 保持可记住，约束由「完整命令字符串」承担：记住 `git status` 只免审这一条，`git -c core.sshCommand=... push`、`git config alias.x '!cmd'` 这类写法各自单独审批，不会因为记住过 `git status` 而免审。

### 后果

- 新增配置键 `[tools] shell_env_passthrough`（默认空）；被误伤的变量需要显式放行，名称不含四个关键词的凭据不会被过滤。
- `pytest -q`、`uv run pytest`、`npm test`、`docker run ...` 这类命令没有「记住」选项，每次都要审批；`git` 保持可记住，按完整命令字符串免审。
- 非交互加 `auto` 不再是「永不失败」：工作区之外的删除 / 覆盖、以及目标判断不了且带删除或写入的命令会报错退出（退出码 1），报错里写明原因，目标文件保持原样。
- REPL 启动时在欢迎语下方多一行「审批策略：… ｜ 项目配置：…」，提示词不变。
