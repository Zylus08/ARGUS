# Database and storage design (proposed)

SQLite WAL on the local host is a provisional starting choice, not a verified throughput result. Use one serialized writer with short transactions and concurrent read connections; use foreign keys, busy timeout and bounded writer queue. Keep storage outside source control with restricted permissions. Migrations are ordered, transactional where supported, and versioned with reversible backup/restore procedures; test upgrades on a copy before changing live data.

## Core tables and indexes

| Table groups | Key and indexing strategy |
|---|---|
| instrument, instrument_mapping, universe_membership, market_session | Immutable instrument UUID; provider key + validity interval; universe/instrument/effective dates and exchange/session date indexes. Enforce temporal nonoverlap in transactional application checks. |
| market_event, candle_revision, corporate_action | Provider and documented event key for idempotency; candle identity = instrument/timeframe/session/start/source/revision. Unique current revision and indexes instrument/timeframe/start and session. Keep canonical state and relevant revisions. |
| financial_statement, financial_observation, shareholding_snapshot, metric | Stable source identity, basis, period end, publication/availability, revision; indexes on instrument/metric/basis/period and availability. Never overwrite restatements. |
| indicator_checkpoint, crossover, screening_result, signal, alert_outbox | Stable event IDs and strategy/algorithm versions, input references; unique signal/channel policy for delivery. Index signal time, instrument, strategy and status. |
| watchlist, strategy_config, replay_run, replay_result | Config versions immutable; replay manifest includes dataset snapshot, source revisions, code and assumptions. Separate simulated from live namespaces. |
| quality_issue, provider_health, ingestion_checkpoint | Index unresolved issues and latest health; transactionally advance checkpoint with associated durable writes. |

Store decimal financial inputs as canonical decimal strings or scaled integers with explicit scale and validated range; do not silently use floating point for money. UTC instants are ISO-8601 normalized or integer microseconds with precision explicitly declared; fiscal period and session dates stay separate. A non-value state and reason are required when value absent. Raw payloads are optional and only retained under the provider license. Financial and derived records include source and method versions and exact input references.

## Durability and operations

Use an append/revision model for source corrections and derived signal retractions. Prevent partial results with atomic transactions; use durable outbox records for alerts. On recovery restore checkpoints and verify continuity, rebuild incremental state from finalized bars where required; never treat checkpoint alone as proof of a complete data stream. WAL, synchronous policy, checkpoint behavior and disk-full outcomes must be benchmarked and tested for the actual filesystem; do not promise zero data loss.

Adopt configurable retention by data type and license, with bounded logs, health telemetry and raw events. Preserve required evidence and signal provenance for agreed retention. Provide license-aware deletion/export. Use a consistent online backup API or an orderly database backup procedure that includes WAL state; restore in an isolated directory and check integrity plus sample query/replay. Define retention and recovery objectives with client; backup encryption, off-device copies and access control depend on deployment. Never copy only a live database file and assume a valid backup.

## Query and scale

Indexes support paginated screener queries ordered by stable tie breaker, instrument/timeframe recent candles, per-period observations, current signals and audit trail. Maintain rebuildable projections for filtering; do not overwrite historical facts. Bound page sizes and replay horizon. Test 500 instrument synthetic bursts, concurrent UI queries, write stalls, restart, disk full, migration and restore before committing to a performance claim. Provider license and actual storage-volume measurements determine historical depth.
