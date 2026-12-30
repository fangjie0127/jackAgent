---
name: verify-shell-gate
description: "形式化验证 jackAgent 的 run_shell 路径闸门（security/shell.py）：auto 策略下工作区外的删除/写入必须被拦截。改动 security/shell.py、security/policy.py 的审批判定，或 tests/unit/test_shell_security.py 时使用；也用于任何『这命令会不会被误放行/误拦截』的疑问。"
---

# verify-shell-gate

**性质（一句话）**：对任意命令字符串，凡包含目标可解析且落在允许目录之外的删除/写入操作，`shell_threat` 必须报告（`outside` 或保守回退 `undetermined` 非空）；凡只含允许目录内字面量目标删除/写入的命令，必须不报告。

**破坏的代价（一句话）**：漏判一条 `rm -rf` 就是在 auto 策略下无审批地删掉用户工作区之外的文件；误报则把 auto 策略退化成每条命令都审批。

**工具与理由**：`tests/unit/test_shell_security.py` 用确定性参数化回归用例（24 处 `parametrize`）直接驱动真实的 `src/jackagent/security/shell.py`（1232 行解析器），每个用例在编写时已知操作真值，无需第二实现做 oracle。

## 怎么跑

```bash
.venv/bin/python -m pytest tests/unit/test_shell_security.py -q
```

一条命令，约 0.7 秒。绿色 = 当前代码在既有参数化用例覆盖的输入空间内守住承诺。

## 我的改动算不算 touching 验证覆盖的代码？

覆盖记录（行为契约，不是行号）：

| 覆盖的行为 | 代码位置 |
|---|---|
| 破坏性识别（rm/mv/rmdir/tee/写重定向） | `shell.py` 的 `_DESTRUCTIVE_TEXT` 与 redirect token 处理 |
| 字面量 `cd`/`pushd` 目录跟踪、`cd -`/`popd`/表外选项判不了 | `_change_dir`、`CWD_CHANGING_COMMANDS` |
| 目录判断不了时的保守回退（含深度超限兜底 `_flag_text`） | `_unknown_dir`、`_flag_text`、`_MAX_SUBSTITUTION_DEPTH` |
| 括号子 shell / 花括号组 / `&&` 链 / `eval` 与 `sh -c` 代码串重判 | `_analyse`、`_analyse_inner` |
| 允许目录判定 | `WorkspaceBoundary.contains`（`security/paths.py`） |
| auto 策略把非空威胁变为 ASK | `policy.py` 的 `_needs_path_approval` |

改动上表任意一行 → 必须跑本验证。只改 `shell.py` 的提示文案、摘要截断长度等展示逻辑不算。

## 失败怎么读

普通 pytest 失败输出会给出失败用例名、参数化 case id 与 assert 差异，命令串就在用例参数里，把该命令抄进对应参数化用例即可回归——不需要属性测试框架的最小化或种子复现。

- **漏判类失败**（`test_outside_delete_and_redirect_targets_are_flagged` 等用例断言报告的目标比期望少）：先人工确认该命令语义（目标确实在允许目录外/确实不可解析）——若是，这是**真 bug**，去修 `shell.py`，不许弱化断言；若命令其实安全（用例期望值标错），修正该用例的期望值并注释记录。
- **误报类失败**（`test_targets_inside_workspace_are_not_flagged`、`test_out_of_scope_commands_are_not_judged` 等用例失败）：一条只碰工作区的命令被拦。先查已记录的接受误报——ADR 0005 记录「引号里的操作符仍按真的重定向处理，`grep ">" /etc/hosts` 会要求审批，按『宁可多问』处理」；新误报按真 bug 对待。

## 明确不覆盖（文档化边界，ADR 0005）

`cp`/`dd`/`truncate`/`sed -i`/`ln`/`tar`/`curl -o`/`git config --global`、经标准输入交给 shell 的代码（`sh <<EOF` 正文）、解释器代码（`python -c`）、`find -exec` 等其它程序执行的删除、被重定义的 shell 机制（函数、trap）、以及引号内操作符的「宁可多问」误报。这些写法不在生成语法里，本验证通过不代表它们被拦截。

## 同步规则

验证覆盖 `src/jackagent/security/shell.py`。检查是否失同步：

```bash
git log -1 --format='%h %s' -- src/jackagent/security/shell.py
git log -1 --format='%h %s' -- tests/unit/test_shell_security.py
```

shell.py 的最近提交晚于测试的最近提交 → 验证状态未知，必须重跑并通读上表覆盖行为是否仍与实现一致。**只有确认验证仍描述当前代码后**，才可把"已确认"的判断随本次改动一起提交（例如让测试提交晚于或包含实现提交）。有意改变闸门行为时：先改实现与 ADR，再按新承诺调整生成语法与断言，并让变异验证（见下）重新全部杀掉。

## 改动后必须做变异验证（checks 必须能失败）

历史上三个守卫各被故意破坏过并被本套件抓到：cd 跟踪失效、`>` 退出破坏性识别、undetermined 回退被丢弃。改动 `shell.py` 后，至少做一次 scratch 变异（临时改坏任一守卫 → 套件必须红 → 还原 → 套件绿），否则新套件对旧盲区无证明力。
