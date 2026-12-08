# PROJECT_STATUS

Updated 2026-12-08 07:30 UTC.

| Field | Value |
|---|---|
| Phase | Built, independently reviewed, review findings fixed and re-checked |
| Application status | Runs locally from a clean clone with one command and no keys (verified) |
| API integration status | 11 sources integrated with real ingests; 3 need credentials; 2 unavailable from this machine; 0 cross-validated |
| Testing status | 577 automated tests pass; browser-checked in Chromium at desktop and phone width; launcher also run without `uv` |
| Research status | Source research done and recorded; no accuracy evaluation of the detectors |
| Acceptance decision | Functional with documented limitations (independent review, 2026-12-08; scores 30 to 85, none at the 90 target). Its six minor findings were fixed afterwards and not re-scored |
| Deployment URL | None (local only; not pushed, not deployed) |
| Outstanding blockers | None for local use. For more: credentials for FRED, ACLED, ReliefWeb; a model key to try the optional summary; owner approval for GitHub and any deployment; authentication before any public hosting |
