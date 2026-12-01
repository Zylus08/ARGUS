# System architecture (proposed)

Status: design recommendation, not an implemented or production-certified system. Provider capabilities and legal access remain open; see 05–07. Scope and sign-off are in 03 and 20.

```mermaid
flowchart LR
  P[Licensed market and fundamental providers] --> A[Provider adapters]
  A --> N[Normalize and validate]
  N --> R[(Canonical store and provenance)]
  N --> C[Session-aware candles]
  C --> T[Incremental SMA and volume]
  R --> F[Point-in-time fundamental metrics]
  T --> S[Versioned strategy fusion]
  F --> S
  S --> E[Explanations and alerts]
  E --> R
  R --> API[Local REST and event stream]
  API --> UI[Desktop-first browser UI]
  R --> B[Deterministic replay]
  B --> R
```

## Boundaries and ownership

1. Registry ingests official constituent snapshots, maps provider keys with effective dates and retains ambiguity for review. Calendar exposes exchange sessions and exceptions, separately sourced and versioned.
2. Authentication owns credentials and token lifecycle. Historical, live and fundamental adapters return provider-tagged payloads or typed errors; they do not compute strategy decisions. Normalization maps identity, timestamps, units and quality. Raw evidence is retained only when licensed and useful.
3. Candle aggregation consumes ordered events with explicit field semantics and session definitions; indicators consume finalized candles. A provisional channel is separate and cannot create confirmed alerts. Provider bars and reconstructed bars must be reconciled, not assumed identical. No inferred trades from quote-only events.
4. Fundamental computations consume period- and availability-dated versioned observations; screening and strategy policy are pure functions of input snapshots and versioned configuration. They emit evidence, criterion states and deterministic IDs. An alert service owns delivery and acknowledgement, not the meaning of a signal.
5. Persistence commits normalized inputs, states and events; REST serves query projections; an event stream announces updates with cursor and resync support. UI renders freshness and explanations. Historical replay uses the same domain functions, a simulated clock and a separate namespace; it never calls an order API.
6. Observability records provider health, mapping counts, queue depth, drops, lag and data quality independently of UI. All elapsed latency metrics are separated from provider and network delays.

## Deployment and sizing

Proposed single Windows 11 host: local Python backend process, local SQLite database in WAL mode, browser UI and optional local static server. Bind to loopback by default. No GPU, distributed broker, container or cloud dependency is required. SQLite is a starting hypothesis subject to burst, retention and crash tests; migrate only when measured contention or durability needs justify it. Background ingestion, persistence and HTTP responsibilities may run as bounded asynchronous tasks in one process; CPU-heavy replay should be isolated in a worker process and rate-limited so live processing remains responsive.

Engineering targets are specified in [18](18_PERFORMANCE_BASELINE.md); they are proposals, not measurements or guarantees. The synthetic 500-instrument benchmark is a workload size rather than a hard universe cap: the actual index can have more constituents. Define event rate, hardware, data size and timings in each benchmark. Provider delay, network and source timestamps are separately reported and cannot be inferred from these targets. Confirm budgets after benchmark and realistic provider testing.

## Decisions and alternatives

| ID | Proposed decision | Rationale and unresolved issue |
|---|---|---|
| ADR-01 | Modular monolith, clean adapter/domain boundary | Fewer moving parts for budget and hardware; independently testable modules. |
| ADR-02 | UTC instants internally, Asia/Kolkata display, explicit session IDs | Avoid local-time ambiguity. Calendar corrections and special sessions require versioning. |
| ADR-03 | Prefer provider authoritative finalized bars for historical warmup; derive higher bars only with verified alignment | One-minute canonical input is a candidate, not a proven equivalent; retention, coverage and licenses may prevent it. Record feed, bar construction and reconciliation results. |
| ADR-04 | SQLite WAL with idempotent keys and append/version records | Local, recoverable starting point; validate writer throughput and backup strategy. |
| ADR-05 | Finalized bars by default and immutable versioned decisions | Prevents provisional repainting. Corrections produce revisions/retractions, not silent mutation. |
| ADR-06 | Bounded queues and explicit gap/stale state | Avoid unbounded memory or silently claiming continuity. Backfill only if provider entitlement and history permit. |
| ADR-07 | Adapters are replaceable, but capabilities are negotiated | A common interface cannot create unavailable data or identical semantics. |

## Error and update semantics

Use typed AUTH, RATE_LIMIT, TRANSIENT, PERMANENT, UNSUPPORTED, INVALID_DATA and GAP errors with sanitized details, provider, occurrence time and retry metadata. Respect provider Retry-After; bounded exponential backoff with jitter, budget and circuit breaker. On disconnect mark feed and affected instruments stale, reconnect, restore subscriptions, request eligible overlapping history, deduplicate, reconcile finalized bars, then clear stale only after continuity validation. If history is unavailable, retain a visible gap. Persist event plus processing checkpoint atomically where possible. On correction invalidate affected derived states and replay forward; issue linked revision or retraction, preserving prior signal audit history. Shutdown stops intake, drains to a deadline, persists checkpoints, closes streams and leaves explicit recovery state.

See 11 for canonical contracts, 12 for provider interfaces, 13 for persistence, 15 for security and 16 for acceptance tests.
