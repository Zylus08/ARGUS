# Provider adapter contracts (proposed)

The interface is conceptual pseudocode, not evidence of implementation or of provider support. Each provider publishes an independently verified capability manifest: entitlement, markets, history duration and granularity, event fields and semantics, limits, authentication, latency class, correction and retention rights. Unsupported calls return UNSUPPORTED, never invented values. Do not equate provider identifiers, volume fields or timestamps without a documented mapping.

```text
Capabilities describe(account_context) -> CapabilityManifest
Auth authenticate(secret_ref) -> Session(expiry, scopes)  # secret never returned to API/UI
Instruments snapshot(as_of?) -> Page[SourceInstrument, cursor]
Calendar sessions(exchange, start, end) -> Page[SourceSession, cursor]
History candles(instruments, timeframe, start, end, cursor?) -> Page[SourceCandle]
Live connect(session) -> Connection
Live subscribe(connection, provider_instrument_keys, fields) -> SubscriptionResult
Live events(connection) -> AsyncIterator[SourceEvent | ControlEvent]
Live unsubscribe(connection, keys) -> Result
Fundamentals statements(instrument, period, basis, as_of?, cursor?) -> Page[SourceStatement]
Fundamentals ownership(instrument, as_of?, cursor?) -> Page[SourceOwnership]
CorporateActions list(instrument, start, end, cursor?) -> Page[SourceAction]
close() -> Result
```

All inputs specify UTC or exchange calendar dates explicitly, intervals are [start,end) unless provider translation says otherwise, pagination cursors are opaque, and as_of cannot be advertised as point-in-time unless demonstrably supported. Each normalized response includes source, entitlement, original identifiers, retrieved-at, event/availability times if known, unit, basis, status, adapter/schema version and source revision. Historical raw payload retention and exports depend on license. Canonical models and data quality rules are in 11.

## Connection lifecycle

Connect with authorized session; negotiate mode, subscription limits and batches; verify individual subscription acknowledgements if supported. Record intent and acknowledged state separately. Consume heartbeat/control and event payloads, instrument-level freshness and receive time; timestamps, sequence and dedupe keys are provider-specific. On disconnect mark stale and gap start; retry with capped exponential backoff plus jitter honoring rate limits; restore and verify desired subscriptions. Reconcile overlapping historical data with licensed authoritative bars and only clear a gap after continuity validation. Handle ambiguous event ordering and cumulative-volume session resets explicitly; reset volume only after validated session transition or documented provider reset, not on an arbitrary decrease. No full-tick completeness claim from quote sampling.

## Results, consistency and errors

Operations return Result<T, ProviderError> with category AUTH, RATE_LIMIT, TRANSIENT, PERMANENT, UNSUPPORTED, INVALID_DATA, GAP; sanitized message, retryable flag, retry-after if present, provider and correlation ID. A timeout is not evidence that a mutation succeeded; adapter calls are read-only except session/subscription state. Bound retries, concurrency, page size, queue capacity and request budgets. At-least-once delivery requires idempotent persistence; if a source lacks unique sequence IDs the deduplication heuristic and potential collisions are recorded. Don't dedupe merely equal prices. The adapter provides no transaction/order endpoint.

## Contract tests

Run fixture and replay tests per provider: auth failure and expiry, rate limiting and Retry-After, pagination termination, timezone/unit normalization, missing fields, out-of-order/duplicate updates, session volume resets, disconnect/restore and gap recovery, correction/revision and unsupported capability. Keep sanitized source examples plus expected normalized records, versioned by API schema. Authorized account tests separately establish actual entitlement, subscription capacity, data scope and licensing; fixtures cannot prove any of them.
