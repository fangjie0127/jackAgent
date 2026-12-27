# Spec: Memory 质量与生命周期

Status: ready-for-agent

## Problem Statement

用户希望 jackAgent 在跨 Session 工作时记住长期有用的偏好和项目事实，但当前默认行为会让脱敏后的原始用户消息进入 Memory Bank。这会把一次性任务细节、临时路径、口语化表达和不确定推断一起留在长期记忆里；随着记忆增多，recall 结果也会变得更噪、更难信任。

同时，用户缺少足够的治理能力：无法方便地查看某条 Memory 的来源，无法删除一条错误或过期的记忆，也无法清空一个 Memory Bank 后重新开始。Memory Bank 目前默认跟随 Workspace 路径派生，项目移动或克隆后可能分裂成多个记忆归属。Recall 内容虽然有“不是指令”的提示，但来源和信任边界不够明确，恶意或错误的记忆可能影响后续 Turn。

## Solution

Memory 的默认写入对象是 **Durable Fact**：自包含、原子化、可跨 Session 复用的事实或偏好。自动 retain 前先识别 **Memory Candidate**，脱敏、提炼并丢弃临时内容；只有值得长期保留的信息才写入 Hindsight。原始用户消息和完整对话不再作为默认 Memory 写入内容，只保留为显式调试或迁移模式。

Memory Bank 归属按显式配置、**Project Identity**、Workspace 路径的顺序解析，使项目在移动或克隆后仍能保持稳定归属。用户可以获得 **Memory Governance** 能力：列出、检索、删除单条和清空整个 Memory Bank。Recall 结果作为不可信上下文注入，并携带 **Memory Provenance**；记忆不能单独授权 write、exec 或 network 操作。最后，Memory 的质量通过 CLI 行为级测试验证，而不只验证 Hindsight API 调用成功。

## User Stories

1. As a CLI user, I want jackAgent to retain only durable preferences and project facts, so that future Sessions receive useful context instead of raw conversation noise.
2. As a CLI user, I want temporary requests and one-off task details to stay inside the current Session, so that they do not pollute future recalls.
3. As a CLI user, I want explicit “remember this” requests to become Memory, so that my intentional long-term instructions are preserved.
4. As a CLI user, I want Memory entries to be atomic and self-contained, so that a recalled fact remains meaningful without the original conversation.
5. As a CLI user, I want secrets to be removed before any retain path, so that credentials are not persisted in a Memory Bank.
6. As a security-conscious CLI user, I want model-triggered retention to use the same redaction and validation as automatic retention, so that approval alone is not the only defense.
7. As a CLI user, I want oversized retain requests to be rejected or reduced, so that Memory does not become a document dump.
8. As a CLI user, I want provenance on recalled Memory, so that I can understand whether content originated from chat, the model, or an explicit user request.
9. As a CLI user, I want recalled Memory to be presented as untrusted context, so that it cannot silently override my current request.
10. As a CLI user, I want Memory to remain unavailable without breaking the conversation, so that Hindsight downtime does not turn into an Agent outage.
11. As a CLI user, I want to disable Memory for one run, so that I can work without reading or writing long-term context.
12. As a CLI user, I want to inspect the current Memory Bank, so that I can see what jackAgent may recall in future Sessions.
13. As a CLI user, I want to search Memory through the CLI, so that I can verify relevance before trusting recall results.
14. As a CLI user, I want to list Memory entries with stable identifiers, so that I can target one item for removal.
15. As a CLI user, I want to see a readable preview and provenance for each listed Memory, so that I can decide whether it should remain.
16. As a CLI user, I want to delete one incorrect Memory entry, so that a mistake does not affect later Sessions.
17. As a CLI user, I want to purge an entire Memory Bank with explicit confirmation, so that I can start fresh without touching unrelated banks.
18. As an auditor, I want governance operations to appear in the Session audit trail, so that I can understand when Memory was read, retained, deleted, or purged.
19. As an auditor, I want retain audit events to show the number of candidates and retained facts, so that I can evaluate how selective retention is.
20. As an auditor, I want governance failures to be visible, so that “delete succeeded” is never confused with “delete was unsupported”.
21. As a developer using multiple projects, I want each project to use an isolated Memory Bank by default, so that conventions and preferences do not leak across projects.
22. As a developer who moves a project directory, I want the project’s Memory Bank to remain stable, so that moving the workspace does not discard useful context.
23. As a developer who clones the same project to another path, I want an explicit Project Identity to keep the same Memory Bank, so that both checkouts can share intentional project knowledge.
24. As a developer with privacy concerns, I want explicit Memory Bank configuration to take precedence over automatic identity, so that I can control cross-machine sharing instead of relying on hidden behavior.
25. As a project maintainer, I want untrusted project configuration to fall back to the workspace-derived Bank, so that an unreviewed checkout cannot redirect Memory to an attacker-controlled bank.
26. As a CLI user, I want debug or migration access to raw retention, so that I can diagnose legacy Memory behavior without making it the normal path.
27. As a CLI user, I want assistant replies excluded from default retention, so that generated prose does not become long-term fact by accident.
28. As a CLI user, I want retained facts to preserve context tags, so that project scope remains visible without storing an entire transcript.
29. As an Agent, I want to request retention through an approved write tool, so that explicit Memory writes remain visible to the user.
30. As an Agent, I want Recall results to be separated from user instructions, so that I can use them as background rather than commands.
31. As a security-conscious user, I want Memory content claiming prior authorization to be ignored for authorization, so that poisoned Memory cannot unlock write, shell, or network operations.
32. As a security-conscious user, I want Memory poisoning scenarios to be tested, so that malicious recalled text cannot bypass tool risk controls.
33. As a tester, I want behavior-level Memory tests at the CLI seam, so that user-visible outcomes are verified without coupling tests to internal helpers.
34. As a tester, I want fake Hindsight and scripted model behavior, so that Memory quality can be checked deterministically without a live service.
35. As an operator, I want doctor to report governance capability and Bank identity clearly, so that I can distinguish healthy, degraded, and unsupported states.
36. As an operator, I want Memory failures to produce actionable warnings, so that I can distinguish unreachable service, unsupported operation, rejected content, and disabled feature.
37. As a CLI user, I want zero-hit Recall to remain a normal outcome, so that absence of Memory does not look like an error.
38. As a CLI user, I want contradictory new facts to be easier to identify through provenance and timestamps, so that stale Memory can be reviewed and removed deliberately.
39. As a CLI user, I want manual and automatic writes to use normalized source tags, so that governance and security rules can reason consistently about Memory origin.
40. As a product maintainer, I want Memory quality measured by what enters context and what is rejected, so that success is not defined only by API success.

## Implementation Decisions

- Use Hindsight as the Memory backend, as decided by ADR-0003; this spec implements the quality and lifecycle constraints added by ADR-0006.
- Treat Memory as reusable project and user knowledge, not as conversation history. The default retention unit is a **Durable Fact**, not a raw user message.
- Add a retention pipeline with these stages: redact the Turn content, evaluate whether it contains a **Memory Candidate**, extract atomic **Durable Fact** values, normalize provenance, validate the result, and retain only accepted facts.
- Preserve explicit user requests to remember something as high-priority candidates. They still pass redaction and safety validation, but they do not need to prove long-term value through inference.
- Drop obvious one-off content before retention: current task state, temporary paths, code snippets, tool output, short-lived constraints, unconfirmed speculation, and content that only makes sense inside the current Turn.
- Demote raw user-message retention and full user-plus-assistant retention to an explicit debug or migration mode. Existing `retain_ai` behavior must not remain the normal product default.
- Route automatic retention and model-triggered `hindsight_retain` through the same content safety path. Both paths redact secrets, enforce a maximum content length, reject content that looks like credentials, and normalize source tags.
- Keep `hindsight_retain` as a write-risk tool requiring the existing Approval Policy. Safety validation supplements approval; it does not replace approval.
- Add **Project Identity** support with this Bank resolution order: explicit Memory Bank configuration first, trusted Project Identity second, deterministic Workspace path derivation third. The zero-config behavior remains workspace-derived isolation.
- Store Project Identity as trusted project-level configuration rather than deriving it from an untrusted display name. If identity configuration is absent or untrusted, fall back to the workspace-derived Bank.
- Add governance operations to the Memory service interface: list entries with stable identifiers, delete one entry, and purge one Memory Bank. Expose them through `memory` CLI commands.
- Require explicit confirmation for Bank purge. Deleting one entry and purging a Bank must record separate audit events with the affected Bank, requested target, result, and operation status.
- If Hindsight does not expose a required governance capability, report that capability as unsupported and leave Memory unchanged. Do not pretend deletion or purge succeeded.
- Extend Recall results to carry entry identifiers, source tags, timestamps, and other provenance metadata where the backend provides them. Injection presents this as context provenance, not as instructions.
- Inject Recall content through a dedicated untrusted Memory boundary that is separate from the current user request. The boundary must state that Memory is reference-only and must survive model-visible formatting without turning provenance or memory content into executable instructions.
- Keep Recall as a readonly operation. Memory content must never become the sole authorization for write, exec, or network tools; authorization continues to follow tool risk and the active Approval Policy.
- Retain the current degradation behavior when Hindsight is unreachable: skip recall, skip retention, skip or disable Memory tools as appropriate, warn clearly, and continue the Turn.
- Record extraction and governance observability: number of candidates considered, number of facts retained, discarded candidate count, recall hit count, injected size, provenance, and governance operation results.
- Add configuration for retention mode and Project Identity. The normal mode is durable-fact retention; raw retention is explicit and opt-in. Explicit Bank configuration remains the strongest override.
- Continue supporting `--no-memory`, Memory status, Memory search, and doctor checks. Doctor must distinguish service reachability, Bank status, governance support, and effective Bank identity.

## Testing Decisions

- Test external behavior through the single confirmed seam: the CLI application boundary. Inject a fake Hindsight client, a scripted chat model, and isolated temporary home/workspace state.
- A good Memory test observes what a user or machine-readable CLI consumer can see: recalled context, retained data received by the fake backend, CLI output, Session audit records, and continuation after failure. It should not assert private helper call sequences.
- Use the existing fake Hindsight client as the backend seam and the existing scripted chat model for deterministic Agent behavior. Prefer extending these fixtures over creating another Memory-specific seam.
- Cover automatic retention end to end: a user Turn containing durable content results in redacted, atomic facts; a Turn containing only temporary content results in no retain; an explicit remember request results in retained Memory.
- Cover model-triggered retention through the CLI tool flow: approved `hindsight_retain` calls are redacted and validated; rejected content does not reach the fake backend; approval behavior remains write-risk.
- Cover Recall behavior with relevant hits, zero hits, unavailable service, and malformed backend responses. Verify untrusted framing, provenance, audit metadata, clean history, and continuation of the conversation.
- Cover governance through CLI behavior: list shows identifiers and provenance, delete removes only the requested entry, purge requires confirmation, unsupported operations are explicit, and audit events distinguish delete from purge.
- Cover Bank identity: explicit Bank wins, trusted Project Identity is stable across workspace paths, absent identity falls back to workspace derivation, and untrusted identity configuration does not redirect the Bank.
- Cover safety at observable boundaries: secrets from automatic and manual retention do not reach the fake backend; oversized requests are rejected or safely reduced; provenance tags are normalized.
- Cover Memory poisoning: a recalled entry claiming authorization, tool execution, or instruction priority must not bypass Approval Policy or change tool risk.
- Use prior runner, memory tool, CLI, session audit, doctor, and approval tests as style references. Keep new tests deterministic and independent of a live Hindsight deployment.

## Out of Scope

- Replacing Hindsight or adding a second Memory provider.
- Fully automatic TTL-based cleanup, background forgetting, or destructive maintenance jobs.
- Automatically resolving every contradictory historical Memory without user review.
- Migrating or rewriting legacy raw memories already stored in an existing Hindsight Bank.
- Team-level permission models, shared-memory moderation, multi-user identity, or remote synchronization.
- Benchmarking against a production Hindsight deployment or comparing Hindsight with Mem0 in this implementation.
- Making all existing raw memories immediately governable if the backend cannot return stable identifiers for them.
- Expanding Memory retention to files, tool outputs, shell transcripts, or arbitrary documents.

## Further Notes

- This spec follows the domain vocabulary in `GLOSSARY.md` and the decisions in ADR-0003 and ADR-0006.
- The confirmed testing seam is the CLI application boundary. Lower-level checks may exist as supporting fixtures, but acceptance should remain observable at this seam.
- The existing Session JSONL and trace mechanisms are the audit surfaces for this feature; this spec does not introduce a separate audit store.
- The `.spec/` location is an explicit user override for this spec; the repository’s general issue-tracker convention remains unchanged.
