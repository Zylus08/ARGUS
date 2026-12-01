# Frontend product specification (proposed)

Desktop-first private browser dashboard designed for discovery without opening a chart; an optional chart supplies evidence. Numeric observations always display source, period and freshness; distinguish live, delayed, historical, synthetic and stale data. Do not use a prediction or success-probability label for deterministic scores. Actual data availability and licensing may limit features.

| View | Primary behavior and acceptance |
|---|---|
| Market overview | Exchange session, feed status, mapped/active/stale counts, latest update, recent opportunities and data issues. A disconnected feed prominently displays last received time and stale state. |
| Fundamental screener | Search, sector and configurable metric/score/coverage filters; table lists eligibility, applicable criteria, unavailable metrics, score and financial data age. Never show missing as zero or passing. |
| Technical screener | Symbol, four timeframe states, SMA pairs, fresh crossovers, completed candle close, volume status and timestamp; expose sort/filter and insufficient history. |
| Combined opportunity scanner | Filters for strategy, timeframe, sector, liquidity, freshness, volume and watchlist; stable sorting and pagination or virtualization; show complete rationale and risk/data limitations. |
| Company intelligence | Identity/mapping, five-year financial and metric trends, basis/period/source/revisions, current and prior indicators, available ownership and optional chart. Unsupported sectors or metrics are explicit. |
| Signal history and replay | Prior alerts, revisions/retractions, strategy/version, evidence and actual availability limitations. Replay configuration and trade log label simulated execution, costs, slippage and benchmark; no claim of leakage-free combined results without evidence. |
| Watchlists and settings | Add/remove instrument; validate and version threshold/profile edits. Explain changes only affect future evaluations unless an explicit replay is run. Technical-only profile does not require fundamentals. |
| System health | Provider authentication/connection, events and per-instrument freshness, mapping count, gaps, error/rate-limit/reconnect counts, processing lag, queues, storage, and financial data age without secrets. |

## Interaction and API

Proposed REST resources: instruments, universe, sessions, candles, technical-states, fundamental-results, signals, watchlists, strategies, replay-runs, provider-health and quality-issues. List endpoints validate bounded pagination, stable ordering, explicit timestamps and data status. Mutations validate input and use optimistic version checks. A local event stream carries monotonically increasing cursor and signal/state change notifications; on reconnect client requests missed events if retained or reloads an authoritative snapshot. Messages are not proof of durable delivery; durable alerts come from API and acknowledgement state. CSV export only if licensed and enabled.

## Accessibility and states

Use labeled controls, keyboard navigation and visible focus, accessible contrast and redundant icons/text for color, sortable table headers and screen-reader labels. Show units, fiscal basis, as-of and exchange timezone. Empty, loading, insufficient history, unavailable, unsupported, stale, validation failure and disconnected states must be distinct. Don't represent unavailable data as 0, green, or a pass. Responsive layout retains table semantics or accessible details. Light/dark theme is optional under client-approved priority. Verify on supported desktop browsers and small viewport using keyboard and screen reader smoke checks.

These are design/acceptance targets; no UI is implemented or tested in M0.
