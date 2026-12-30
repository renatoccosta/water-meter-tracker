# ADR 0013 — Separate integration status from liveness

Accepted for development.

An HTTP response does not prove that a provider, broker or statistics service
is reachable. Keep health independent of external failures. Store one completed
result per stream and integration in SQLite, not an unbounded event history.
A checkpoint failure must not turn a successful import into a duplicate attempt.
Use a single asynchronous provider worker for scheduled and authenticated manual
requests. A process-local signal is sufficient under the single-writer deployment
model. Do not add a scheduler daemon. Use local calendar slots instead of
sleeping a day from startup. Expose observations via REST and MQTT Discovery;
Home Assistant owns notifications. See [behavior and limits](../diagnostics.md).
