# ADR-0007 — Multiarch Docker distribution

**Accepted**

## Context

Residential installations include both ARM64 and AMD64.

## Decision

Build versioned linux/arm64 and linux/amd64 images for GHCR under the repository owner.

## Consequences

Validate both platforms before release. Publishing a SemVer tag requires authorization and never deploys to the home server.
