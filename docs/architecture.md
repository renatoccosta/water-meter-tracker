# Architecture

Stage 3 adds independent MQTT and WebSocket workers to the SQLite core. Stage 4 adds the [manual REST API](manual-entry.md). Stage 5 adds [offline import](history.md). Consumption exports remain separate from physical readings. Stage 6 adds the optional [Hidroluz adapter](hidroluz.md). Physical device adapters remain planned.

```mermaid
flowchart LR
    Manual[HA helpers via REST] --> Service
    History --> Service
    Providers --> Service
    Devices --> Service
    Service[Reading service] --> SQLite
    SQLite --> Reconciliation
    Reconciliation --> MQTT --> Sensors[HA sensors]
    Reconciliation --> Sync[External statistics sync] --> Recorder --> Energy
```

Adapters translate inputs into a shared reading contract. Services coordinate validation, transactions and recalculation. Domain rules receive typed values without framework objects. SQLAlchemy manages transactions and Alembic versions the schema. Keep Hidroluz portal details inside its adapter.

Commit original observations before publishing derived data. Retry each output independently and track incomplete work durably. Rebuild any affected cumulative series from SQLite, including later totals when required. HA state history and Recorder are never inputs to reconciliation.

MQTT Discovery exposes physical value, measurement time and origin with availability. Omit consumption-producing state classes. The validated LTS path uses an authenticated WebSocket connection. See [ADR 0003](decisions/0003-statistics.md). Never write Recorder tables directly.
