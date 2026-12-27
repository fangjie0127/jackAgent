---
phase: "1"
slug: "durable-retention-write-safety"
status: verified
threats_open: 0
asvs_level: 1
created: "2026-12-27"
---

# Phase 1 — Security

## Trust Boundaries

| Boundary | Description | Data Crossing |
|----------|-------------|---------------|
| user/model content → retention | Conversation text and model-supplied retain arguments are untrusted before persistence. | User turns, explicit facts, tags |
| retention → Hindsight | Only bounded, redacted, provenance-tagged facts may cross into persistent memory. | Durable Fact content and metadata |

## Threat Register

| Threat ID | Category | Component | Severity | Disposition | Mitigation | Status |
|-----------|----------|-----------|----------|-------------|------------|--------|
| T-01-01 | Information Disclosure | Automatic and manual retention | high | mitigate | Shared redaction plus credential-label rejection runs before every backend retain call. | closed |
| T-01-02 | Tampering | Model-triggered retention | medium | mitigate | Oversized and credential-bearing content is rejected; user approval remains necessary but is not content validation. | closed |
| T-01-03 | Repudiation | Retention provenance | low | mitigate | Provenance is normalized to `chat`, `user`, `model`, or `raw_debug` before persistence. | closed |
| T-01-SC | Tampering | Dependency installation | high | mitigate | No package installation or dependency change was required. | closed |

## Accepted Risks Log

No accepted risks.

## Security Audit Trail

| Audit Date | Threats Total | Closed | Open | Run By |
|------------|---------------|--------|------|--------|
| 2026-12-27 | 4 | 4 | 0 | GSD reconciliation |

## Sign-Off

- [x] All threats have a disposition
- [x] Accepted risks documented
- [x] `threats_open: 0` confirmed
- [x] `status: verified` set

**Approval:** verified 2026-12-27
