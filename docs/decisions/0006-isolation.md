# ADR-0006 — Development isolation

**Accepted**

## Context

The development host also runs live automation.

## Decision

Separate Compose projects, volumes, ports and output identifiers. Disable external connections by default.

## Consequences

Use disposable targets for destructive experiments. Topic prefixes and statistic IDs provide no security boundary.
