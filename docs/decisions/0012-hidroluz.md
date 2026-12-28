# ADR-0012 — Hidroluz portal details

**Accepted. Live authentication and parsing verified.**

## Evidence

The [public portal](https://www.hidroluzportal.com.br/) uses an email or username and password form. No documented public reading API was identified. An owner-provided network capture showed that the login response already included the physical register, serial, period, consumption and continuous-flow indicator. The chart JSON contained usage and charges without the current register. Some detail rows were repeated.

## Decision

Use HTTPX and the standard HTML parser inside an isolated adapter. Avoid guessing API endpoints, deriving register values from chart data or requiring browser automation. Match an exact serial and verify the register difference. Revisit the entire visible window on every poll so delayed observations can enter reconciliation. Treat date-only timestamps as estimates. Keep synthetic fixtures in the test suite.

## Consequences

The form and table layout can change without notice. Reject inconsistent payloads, protect the archive boundary and leave conflicts for review. A documented API would merit reevaluation. The observed HTML was checked offline without submitting the owner's credentials.

## Initial association

Reserve `serial-pending` for explicit provisional registrations. Only a single distinct portal serial may resolve the configured active installation. Bind in a write transaction and check for overlapping serial assignments. Never change a confirmed serial automatically. The account and selected unit must correspond because a unique serial alone cannot verify ownership.
