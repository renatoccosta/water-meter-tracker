# ADR-0010 — Manual entry over authenticated REST

**Accepted for Stage 4**

## Context

Home Assistant must submit retroactive observations without database access or a second source of truth. A stale dashboard edit must not silently overwrite a later revision.

## Decision

Use an opt-in bearer credential dedicated to the application. Keep the liveness endpoint public. Accept exact decimal strings and aware timestamps. Assign MANUAL on the server. Address edits by installation and immutable revision ID. Reject changes to other sources. Keep the Home Assistant package and dashboard as optional examples.

## Consequences

The credential grants instance-wide management access. Protect it in transit and at rest. The client must track returned revision IDs and handle conflicts. A successful write does not imply delivery to MQTT or Recorder. Role-based access, automatic dashboard history selection and bulk import are outside this stage.
