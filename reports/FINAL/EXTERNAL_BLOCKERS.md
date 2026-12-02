# Remaining blockers

- Engineering: complete and test the documented Upstox V3 WebSocket/protobuf transport, reconnect and schema handling; verify actual event aggregation, live lifecycle and recovery.
- Engineering: finish requested strategy/ranking, sector coverage, notification, full UI and settings behavior; run full-scale correction/retraction and adversarial end-to-end workloads.
- Client/operator: approve screening thresholds, expiry, sector applicability and scope. Without policies the system fails closed.
- Data owner/operator: obtain authorized access, instrument and historical/financial datasets, official constituent history and verify point-in-time availability, coverage, market calendar and corporate actions.
- Rights owner/client: obtain written permission for display, retention, derived signals and distribution; entitlement is not established.
- Operator: exercise legitimate authentication and bounded read-only provider checks in an authorized environment. No live connectivity has been verified.
