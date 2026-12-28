# ADR-0011 — Separate consumption history from meter observations

**Accepted for Stage 5**

## Context

An hourly usage export contains deltas. It does not identify the initial register, physical replacements or measurement precision at each hour.

## Decision

Store every exported hour, including zeros, in an independent SQLite consumption ledger. Preserve original timestamps, timezone, units and decimal text. Normalize UTC and calculate in integer millilitres. Verify a full-series replay transactionally. Use the observation importer only for actual physical readings.

## Consequences

The archive supports independent monthly and annual validation. It cannot populate the current physical MQTT sensor or be published as register readings. The Energy handoff requires a verified boundary and a separately authorized switch. Keep private reports and exports out of Git and image builds.

## Confirmed handoff

Migration 0004_handoff links one archive to one stream and a protected physical revision. Use a confirmed historical observation for the final archived hour. Publish only sums for older points. Include the last archived delta exactly once and add subsequent physical differences to the archived cumulative total. See the [handoff procedure](../history.md).
