# ADR-0001 — Independent application

**Accepted**

## Context

Manual and delayed observations must remain usable across HA outages.

## Decision

Run the API and processing in their own container. HA provides interaction and visualization.

## Consequences

The application owns validation and must recover pending deliveries.
