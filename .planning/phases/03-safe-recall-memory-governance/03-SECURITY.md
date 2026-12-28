---
phase: "3"
slug: "safe-recall-memory-governance"
status: verified
threats_open: 0
asvs_level: 1
created: "2026-12-28"
---

# Phase 3 — Security

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| Hindsight → Runtime / Model | Retrieved text and metadata are untrusted. | Memory entries, provenance, timestamps |
| Recalled context → Authorization | Model-visible claims must not affect authorization. | Alleged permissions or user intent |
| Provider / runtime → Event stream | Transport failures must remain typed and observable. | Failure states and warnings |
| CLI user → destructive mutation | Confirmation intent gates backend deletion. | Confirmation, Bank identity |
| Governance result → Session JSONL | Mutation outcomes enter durable audit. | Delete / purge result states |

## Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation | Status |
|-----------|----------|-----------|----------|-------------|------------|--------|
| T-03-01 | Tampering | Recall formatting | critical | mitigate | Entry text/metadata are sanitized, control characters collapsed, exact boundaries neutralized, and the live request remains last. | closed |
| T-03-02 | Elevation of Privilege | ApprovalPolicyEngine / ToolRegistry | critical | mitigate | Memory content is not an authorization input; poisoned-recall tests assert unchanged risk and policy decisions. | closed |
| T-03-03 | Spoofing | Provenance rendering | high | mitigate | Source derives only from canonical tags, is sanitized, and unknown values are explicit. | closed |
| T-03-04 | Denial of Service | Runtime memory paths | high | mitigate | Recall / retain failures yield `memory_warning`; reflect unavailable payloads are failed tool results while the Turn completes. | closed |
| T-03-06 | Tampering | One-memory deletion | high | mitigate | Physical one-document deletion is unsupported; logical deletion uses exact-target `update_memory` invalidation and never invokes destructive document deletion. | closed |
| T-03-07 | Elevation of Privilege | Bank clear | high | mitigate | Interactive confirmation or explicit `--yes` is required; declined/noninteractive cases make no backend call. | closed |
| T-03-08 | Repudiation | Governance audit | high | mitigate | Distinct `memory_delete` / `memory_purge` records persist actual outcomes and reload cleanly. | closed |
| T-03-09 | Information Disclosure | List / search output | high | mitigate | Governance previews are redacted and bounded; full legacy text and secret-shaped values are not dumped. | closed |
| T-03-10 | Tampering | IDs and pagination | medium | mitigate | Memory and document IDs are distinct nonempty strings; invalid targets and bounds fail before backend calls. | closed |
| T-03-11 | Spoofing | Provider capabilities | high | mitigate | Missing adapter methods and not-implemented routes map to explicit unsupported states; only backend success maps to success. | closed |
| T-03-12 | Repudiation | Logical-delete audit | high | mitigate | Distinct audit records use logical outcomes only, require zero deleted units, and reject physical-deletion claims. | closed |
| T-03-13 | Spoofing | Invalidation response | high | mitigate | Provider success is accepted only when memory ID and state match the invalidated target; malformed responses fail closed. | closed |
| T-03-14 | Information Disclosure | Logical-delete output | medium | mitigate | CLI states that the provider retains an audit copy while all rendered fields remain sanitized, bounded, and redacted. | closed |
| T-03-15 | Tampering | Destructive deletion seam | high | mitigate | Single-memory deletion invokes update only; tests require no destructive document or Bank call. | closed |
| T-03-SC | Tampering | Dependency installation | high | mitigate | No package installation or dependency change was introduced. | closed |

## Accepted Risks Log

No accepted risks.

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-12-28 | 15 | 15 | 0 | GSD secure-phase |

## Sign-Off

- [x] All threats have a disposition
- [x] Accepted risks documented
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set

**Approval:** verified 2026-12-28
