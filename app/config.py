"""Environment parsing and validation. All variables are optional."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def _load_dotenv(path: Path) -> None:
    """Minimal KEY=VALUE parser. Real environment variables win over the file."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        if key and val != "":
            os.environ.setdefault(key, val)


@dataclass(frozen=True)
class Config:
    host: str
    port: int
    data_dir: Path
    db_path: Path
    web_dir: Path
    refresh_minutes: int
    backfill_hours: int
    z_threshold: float
    cluster_threshold: float
    min_baseline_hours: int
    min_articles: int
    min_domains: int
    anthropic_api_key: str | None
    anthropic_model: str
    fred_api_key: str | None
    acled_email: str | None
    acled_token: str | None
    reliefweb_appname: str | None
    disable_scheduler: bool
    allow_non_loopback: bool
    problems: tuple[str, ...] = ()


def _num(env: dict, name: str, default, cast, problems: list[str]):
    raw = env.get(name)
    if raw in (None, ""):
        return default
    try:
        return cast(raw)
    except ValueError:
        problems.append(f"{name}={raw!r} is not a valid {cast.__name__}")
        return default


def _flag(env: dict, name: str) -> bool:
    return str(env.get(name, "")).strip().lower() in {"1", "true", "yes", "on"}


def load(env: dict | None = None, read_dotenv: bool = True) -> Config:
    """Build a Config from the environment (and `.env` when `env` is not given)."""
    if env is None:
        if read_dotenv:
            _load_dotenv(ROOT / ".env")
        env = dict(os.environ)
    problems: list[str] = []
    port = _num(env, "GI_PORT", 8104, int, problems)
    refresh = _num(env, "REFRESH_MINUTES", 15, int, problems)
    backfill = _num(env, "BACKFILL_HOURS", 48, int, problems)
    z = _num(env, "Z_THRESHOLD", 3.5, float, problems)
    ct = _num(env, "CLUSTER_THRESHOLD", 0.30, float, problems)
    mbh = _num(env, "MIN_BASELINE_HOURS", 24, int, problems)
    mev = _num(env, "MIN_ARTICLES", 5, int, problems)
    mdom = _num(env, "MIN_DOMAINS", 3, int, problems)
    host = env.get("GI_HOST") or "127.0.0.1"
    allow = _flag(env, "GI_ALLOW_NON_LOOPBACK")

    if not (1 <= port <= 65535):
        problems.append(f"GI_PORT={port} is out of range 1-65535")
    if not (5 <= refresh <= 240):
        problems.append(f"REFRESH_MINUTES={refresh} must be between 5 and 240")
    if not (24 <= backfill <= 168):
        problems.append(f"BACKFILL_HOURS={backfill} must be between 24 and 168")
    if not (2 <= z <= 10):
        problems.append(f"Z_THRESHOLD={z} must be between 2 and 10")
    if not (0.1 <= ct <= 0.9):
        problems.append(f"CLUSTER_THRESHOLD={ct} must be between 0.1 and 0.9")
    if mbh < 3:
        problems.append(f"MIN_BASELINE_HOURS={mbh} must be at least 3")
    if mev < 1:
        problems.append(f"MIN_ARTICLES={mev} must be at least 1")
    if mdom < 1:
        problems.append(f"MIN_DOMAINS={mdom} must be at least 1")
    if host not in LOOPBACK and not allow:
        problems.append(
            f"GI_HOST={host} is not a loopback address; the app has no authentication. "
            "Set GI_ALLOW_NON_LOOPBACK=1 only behind your own access control."
        )

    data_dir = Path(env.get("GI_DATA_DIR") or ROOT / "data")
    return Config(
        host=host,
        port=port,
        data_dir=data_dir,
        db_path=data_dir / "gi.sqlite",
        web_dir=ROOT / "web",
        refresh_minutes=refresh,
        backfill_hours=backfill,
        z_threshold=z,
        cluster_threshold=ct,
        min_baseline_hours=mbh,
        min_articles=mev,
        min_domains=mdom,
        anthropic_api_key=env.get("ANTHROPIC_API_KEY") or None,
        anthropic_model=env.get("ANTHROPIC_MODEL") or "claude-sonnet-5-5",
        fred_api_key=env.get("FRED_API_KEY") or None,
        acled_email=env.get("ACLED_EMAIL") or None,
        acled_token=env.get("ACLED_TOKEN") or None,
        reliefweb_appname=env.get("RELIEFWEB_APPNAME") or None,
        disable_scheduler=_flag(env, "GI_DISABLE_SCHEDULER"),
        allow_non_loopback=allow,
        problems=tuple(problems),
    )


_cfg: Config | None = None


def get() -> Config:
    global _cfg
    if _cfg is None:
        _cfg = load()
    return _cfg


def set_config(cfg: Config | None) -> None:
    """Override the cached config (tests, CLI --port)."""
    global _cfg
    _cfg = cfg
