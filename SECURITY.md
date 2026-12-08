# SECURITY

## Threat model
A single-user tool on the user's own machine that downloads untrusted text from the internet and shows it in a browser. The main risks are hostile feed content, the server being reachable by others, and leaked keys.

## Controls in place
| Risk | Control | Checked how |
|---|---|---|
| Others reaching the server | Binds to 127.0.0.1; a non-loopback host is refused unless `GI_ALLOW_NON_LOOPBACK=1` | Config check run; see `TEST_REPORT.md` for what tests cover |
| Hostile HTML or script in feed text | The UI inserts all API text with `textContent`; no `innerHTML` anywhere in `web/js` | Checked by grep; a `<b>` title rendered as literal text in the browser |
| Hostile links | Links render only for `http://` or `https://`, with `rel="noopener noreferrer"` | A `javascript:` URL rendered as plain text in the browser |
| XML attacks in feeds | Feeds parsed with `defusedxml` | By code reading |
| SQL injection | All SQL parameterised | By code reading; API test with SQL-like search strings (see `TEST_REPORT.md`) |
| Server-side request forgery | Outbound requests only to an allow-list of source hosts, https only | Mock-transport check run; covered by tests where listed |
| Abuse of refresh | `POST /api/ingest` limited to one per 60 s | Observed 202 then 429 |
| DNS rebinding / forged Host | Host-header check returns 400 for unknown hosts | Observed with curl; covered by tests |
| Oversized downloads | 20 MB response cap, 50 MB zip-member cap | Response cap tested with a lowered limit; zip cap not exercised |
| Bad input | Pydantic validation; out-of-range settings return 422 | Observed |
| Secrets | Keys only in `.env`, which is git-ignored; `.env.example` holds no values; none are needed to run | `git status` before commit |

## Not in place
- **No authentication or authorization.** Do not expose the port to a network. A public deployment needs a login layer first.
- No TLS (loopback only).
- No dependency vulnerability scan was run. Dependencies are pinned in `requirements.lock` (23 packages).
- Every response carries `Content-Security-Policy: default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; style-src 'self'; style-src-attr 'unsafe-inline'`, plus `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY` and `Referrer-Policy: no-referrer`. Inline style attributes are allowed because the front end sets them; inline scripts and `<style>` elements are not. Checked in Chromium on 2026-12-08: no policy violations across the list, detail, map, sources and documents views.
- State-changing requests (POST, PUT, PATCH, DELETE) with an `Origin` header that differs from the Host header are refused with 403. Requests without an Origin header (curl) are accepted. Covered by tests and observed with curl.
- No dependency vulnerability scan and no deep security audit have been run.
- The optional model summary would send stored source titles and URLs to the model provider. It is off without a key and has never been run.
