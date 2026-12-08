# DEPLOYMENT

**Status: local only. Nothing is deployed and nothing was pushed.** Deployment URL: none.

## Local
```bash
./run.sh
```
Creates `.venv`, installs pinned dependencies, initialises the SQLite database in `data/`, checks config and serves http://127.0.0.1:8104. `./run.sh --check` validates and exits. `./run.sh --port 8110` uses another port. Stop with Ctrl-C.

Measured on 2026-12-08: first ingest plus a 48-hour backfill took about 20 s; `.venv` 19 MB, database 18 MB.

## Docker
A `Dockerfile` exists but was **never built or run** (Docker is not installed on the development machine). Treat it as untested.

## Why it is not deployed
- The app has no authentication, so it must not be public as is.
- A host needs a persistent disk for SQLite and a long-running process for the scheduler; static hosts and serverless functions do not fit.
- Pushing to GitHub and deploying need the owner's approval. Neither was requested.

## Backup and recovery
All state is `data/gi.sqlite`. Back up by copying it while the app is stopped, or with `sqlite3 data/gi.sqlite ".backup backup.sqlite"` while running. Deleting `data/` loses nothing permanent: the next start refetches 48 hours of history and recomputes events. Settings are the only user state and reset to defaults.

## Versioning
Version 0.1.0. Schema migrations are numbered in `app/db.py` (currently version 2) and run on start.
