# ADR-0009 — Independent delivery and obsolete hours

**Accepted for Stage 3**

## Context

A correction can move the last observation out of an hour. An import can reach HA even if its acknowledgement is lost. Deleting a whole remote series would introduce failure and data-loss risks.

## Decision

Bind each configured WebSocket URL and statistic ID to one unit/channel in SQLite. Reserve every attempted hour before sending it. Rebuild the projection from current readings and retry discrepancies, including after restart. For an obsolete reserved hour publish the previous physical state and unchanged sum, or zeros before any remaining observation. These placeholders have zero consumption and exist only in the derived output. Never interpolate or delete Recorder rows. MQTT independently republishes the current physical reading.

## Consequences

The remote series can contain neutral placeholders after edits. The SQLite ledger tracks attempted hours, not successful delivery. Restore it with the readings. Unknown remote hours are left alone. A reused destination can have unrelated rows, and coincident hours can be overwritten. Use an exclusive new ID and review changes of URL, prefix or database before connecting. Full comparisons favor correctness over throughput. Validate large histories before migration. A future explicit cleanup operation would need separate review.
