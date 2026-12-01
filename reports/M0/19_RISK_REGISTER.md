# Risk register

| Priority | Risk and effect | Mitigation / owner / status |
|---|---|---|
| Critical | Commercial market-data rights and API business onboarding may exclude intended client use. | Client obtains written provider licensing determination before implementation/distribution; open. See 07. |
| Critical | Five/six-year, point-in-time statements and full-universe coverage unproven. | Obtain licensed trial, measure by field, basis and publication date; product owner accepts unsupported coverage; open. |
| Critical | ₹20,000 and 30 days conflict with breadth, integrations and assurance. | Agree priced scope and resources; avoid contractual promise; open. |
| High | Broker feed limits, entitlement, event semantics and historical recovery untested. | Authorized 500-instrument trial and outage drill; engineering/client; open. |
| High | Session, corporate-action adjustments and mismatched live/history bars produce incorrect signals. | Per-instrument session calendar, provider comparison, correction replay and provenance; engineering; open. |
| High | Historical index membership and publication timestamps absent cause leakage/survivorship. | Point-in-time licensed sources; label limitations and prohibit leakage-free claims; quant/client; open. |
| High | Financial sector metrics differ or unavailable. | Explicit unsupported/N/A, sector-specific review; quant; open. |
| Medium | Broker daily token expiry, connectivity and rate limits interrupt screening. | Backoff, gap recovery, stale indication, operator reauthentication; engineering; design only. |
| Medium | Scores imply false precision, or absent metrics inflate rankings. | Coverage separately displayed, conservative score policy and explicit exclusions; quant; design only. |
| Medium | Secrets or licensed data leak. | Local binding, credential isolation, redacted logs and license review; security; design only. |
