# Security and reliability review

Verified: documented launch binds to loopback; middleware checks Host and same-origin on state-changing API requests; local HTTP smoke exercised the Host guard; no order functionality is provided; secrets are not required for fixtures; a dependency audit found no known vulnerabilities in the tested pinned environment. Generated databases and environment files are ignored. Provider preflight requires explicit authorization flags for real probes and bounds requests.

Limitations: this is not a penetration test or formal security review. Loopback Host/Origin checks are not user authentication. Do not expose the service publicly. Token handling, live network behavior, provider rights, deployment hardening and incident recovery require authorized operator verification. The pinned dependency file lacks hashes. A text-pattern secret scan is not proof that secrets are absent.
