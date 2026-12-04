# Targeted Security Review

## Verified controls (offline & local HTTP)

- **Loopback & same-origin enforcement**: `create_app` binds locally via `uvicorn --host 127.0.0.1` and enforces `local_origin_guard` HTTP middleware. Automated tests over `TestClient` verify rejection (`403`) of non-loopback `Host` headers, userinfo in `Host`, and cross-origin or non-HTTP `Origin` headers (including on state-changing requests), while allowing valid `localhost`, `127.0.0.1`, and `[::1]` requests.
- **Fail-closed authorization gates**: `UpstoxProvider.authorize_market_feed`, `UpstoxV3Stream.connect`, `UpstoxV3Stream.reconnect`, `LiveRecoveryCoordinator.recover`/`recover_all`, `recover_gap`, `LiveMarketService.start`, and `argus.tools.provider_preflight.run` all fail closed without explicit boolean authorization (`operator_authorized=True` / `authorized=True` / `--authorized`) and perform zero transport/network calls when unauthorized.
- **Secret redaction & safe error boundaries**: `AuthorizedFeedEndpoint.__repr__` returns `<AuthorizedFeedEndpoint REDACTED>` and `consume()` is single-use. `UpstoxProvider` strips upstream HTTP 401/403/429/500 bodies, bearer tokens, URLs, and transport exceptions before raising `ProviderError`. `LiveRecoveryCoordinator.recover`, `provider_preflight.run`, and FastAPI HTTP error responses (`403`/`404`/`409`/`422`) do not expose tokens, stack traces, or filesystem paths. `_url_transport` disables HTTP redirects (`NoRedirect`) so bearer tokens are never forwarded across redirects.
- **Source & asset hygiene**: Automated scanning across `src/argus/` and `frontend/` (including `frontend/dist/`) found zero hardcoded tokens, passwords, OTPs, or private keys. Built wheels (`argus_local-0.1.0-py3-none-any.whl`) exclude `.sqlite`/`.db`, `.desc`, `.env`, and key files.
- **No brokerage order execution**: Inspection of `app.openapi()['paths']` and `UpstoxProvider` confirms zero order placement, modification, cancellation, or account-trading endpoints or methods.
- **SQLite injection resistance**: Parameterized SQLite queries across instrument, technical, fundamental, opportunity, and alert endpoints were tested with SQL injection payloads (`'; DROP TABLE instruments; --`, `' OR 1=1 --`, `"; DELETE FROM records; --`) and did not execute injected SQL or corrupt stored tables.
- **Dependency audit (`pip_audit`)**: Running `pip_audit` in the verification environment (`verify_venv`) found 0 known vulnerabilities across all ARGUS runtime, dev, and optional-live dependencies (`fastapi==0.165.0`, `pydantic==2.14.4`, `starlette==1.10.0`, `uvicorn==0.55.0`, `protobuf==6.33.6`, `websockets==15.0.1`, `httpx==0.29.0`, `pytest==9.2.0`, `ruff==0.17.6`, `mypy==1.20.2`), and 12 known advisories on the environment's `pip==24.3.1` installer tool itself. Running `pip_audit -r requirements-lock-win-py312.txt` reported `No known vulnerabilities found`.

## Final candidate financial validation

On source `5e276c22a129f6e75dd66bc973b8c7c09486a3ff`, twelve installed-wheel ASGI validation checks verified sentinel redaction in numeric metric filters and malformed timestamps, explicit timezones, invalid coverage and beta bounds, invalid market-cap and screening policies, invalid strategy timeframes, malformed imports, future fiscal periods, repair authorization, and cross-origin import rejection. Rejected requests left persisted settings unchanged. The separate installed-wheel loopback and actual Chromium runs exercised networked application workflows and the Chromium settings validation path. [Financial validation cases](financial_api_validation.json) · [Browser acceptance](browser_acceptance_5e276c2.json) · [Regression and packaging](TEST_ACCOUNTING.json)

## Residual risks & unverified areas

- Loopback `Host`/`Origin` checks are CSRF/local-rebinding mitigations, not multi-user authentication; do not expose the local service to untrusted local users or external networks.
- `requirements-lock-win-py312.txt` pins versions without cryptographic package hashes (`--hash`).
- Authentic Upstox OAuth token lifecycle, live TLS/WebSocket connectivity, and live provider payload handling have not been tested against real provider endpoints.
- This targeted review and automated test suite (`tests/test_security_controls.py`) do not constitute a formal penetration test or security certification.
