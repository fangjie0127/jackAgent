---
phase: "2"
slug: "stable-memory-identity"
status: verified
threats_open: 0
asvs_level: 1
created: "2026-12-27"
---

# Phase 2 — Security

> Per-phase security contract: threat register, accepted risks, and audit trail.

---

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| project file → config | `.jackagent/config.toml` is untrusted until exact-bytes, path-scoped trust is confirmed. | Memory Bank ID and Project Identity |
| accepted config → Memory routing | Validated memory configuration selects the Hindsight Bank used by runtime, CLI, and MCP. | Bank identity metadata |
| memory Bank → MCP URL | `{bank_id}` substitution selects the backend boundary. | Bank identifier, not authorization |

---

## Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation | Status |
|-----------|----------|-----------|----------|-------------|------------|--------|
| T-02-01 | Tampering | Untrusted or changed project config | high | mitigate | Existing `ProjectTrust` exact-bytes gate prevents untrusted Bank or identity values from entering effective config; CLI trust tests assert attacker values remain absent. | closed |
| T-02-02 | Spoofing | Trust reuse across project paths | high | mitigate | Existing current-project/path matching remains in place; moved and cloned checkouts require reconfirmation before identity routing becomes effective. | closed |
| T-02-03 | Information Disclosure | Global or CLI Project Identity | high | mitigate | `memory.project_identity` is accepted only from the trusted project layer, preventing one host-wide setting from collapsing workspace isolation. | closed |
| T-02-04 | Tampering | Malformed accepted identity | medium | mitigate | Strict Pydantic validation rejects malformed identities with typed `ConfigError` rather than silently falling back. | closed |
| T-02-05 | Tampering / Information Disclosure | Resolver divergence | medium | mitigate | Runtime, CLI status, and MCP URL substitution use the same `resolve_bank_with_source` result, covered by deterministic parity tests. | closed |
| T-02-SC | Tampering | Package installs | high | mitigate | No package installation or dependency change is part of this phase. | closed |

*Status: open · closed · open — below high threshold (non-blocking)*
*Severity: critical > high > medium > low — only open threats at or above `workflow.security_block_on` count toward `threats_open`*
*Disposition: mitigate (implementation required) · accept (documented risk) · transfer (third-party)*

---

## Accepted Risks Log

No accepted risks.

---

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-12-27 | 6 | 6 | 0 | GSD secure-phase |

---

## Sign-Off

- [x] All threats have a disposition (mitigate / accept / transfer)
- [x] Accepted risks documented in Accepted Risks Log
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set in frontmatter

**Approval:** verified 2026-12-27
