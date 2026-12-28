# ADR-0002 — SQLite as primary storage

**Accepted**

## Context

Retroactive corrections require durable observation history.

## Decision

Keep originals and reconciliation inputs in SQLite on a dedicated persistent volume.

## Consequences

Version migrations, protect backups and rebuild derived series without consulting HA.
