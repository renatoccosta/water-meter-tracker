# ADR 0015 — REST as the interface contract

Status: Accepted

## Context

Home Assistant is the first client. Its forms and cards must not determine
which billing operations a future client can perform.

## Decision

Expose user-facing reads and commands through the authenticated, versioned
WMT REST API. Keep business rules in application services shared by REST,
background jobs and MQTT publishers. Internal callers need not use HTTP.
SQLite remains authoritative. Neither HA state nor MQTT is a prerequisite
for querying the dashboard data or recording a charge.

Return stable identifiers, explicit units, exact amounts, source, completeness
and machine-readable reasons for missing or conflicting data. Keep localization
and form state in the client. Publish MQTT snapshots for convenience, not as
the only way to retrieve a result. HA may deliver notifications, but the
underlying financial conditions must be available from WMT.

## Consequences

For stage 9.6, demonstrate with authenticated HTTP tests and isolated SQLite
that a client can inspect cycles and history, compare sources, preview a
provider amount, explicitly submit or correct an invoice, and list and add
versioned tariffs without HA, a broker or a live provider. Preview must not
write an invoice. Two editable tiers are an HA form limit only; never silently
truncate a larger plan. Preserve the source priority in [ADR 0014](0014-billing.md).

A standalone frontend is deferred. Review browser authentication and deployment
when choosing a client; never embed a service token in public frontend assets.
