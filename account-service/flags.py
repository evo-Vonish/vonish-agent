"""Admin-controlled service flags — the whole-service on/off switches.

A ServiceFlag row overrides a code default (DEFAULT_FLAGS); a missing row falls
back to the default so the service is always in a known state even on a fresh DB.
Values are stored as the strings "true"/"false" and parsed leniently
(case-insensitive, trimmed). Unknown DB keys are ignored so a stale row can never
introduce a flag the code doesn't understand. Callers own the commit — every
write here only flushes.
"""

from __future__ import annotations

from sqlalchemy import select

from models import ServiceFlag

# Canonical set of flags + their secure defaults. The DB may override any of
# these, but only these keys are ever recognised.
DEFAULT_FLAGS: dict[str, bool] = {
    "registration_enabled": True,   # gates the INVITE channel (POST /web/register path c)
    "pending_intake_enabled": True,  # gates the APPLICATION channel (POST /web/apply)
    "login_enabled": True,
    "api_service_enabled": True,
    "maintenance_mode": False,
}


def _parse(value: str) -> bool:
    return value.strip().lower() == "true"


async def get_flags(db) -> dict[str, bool]:
    """Return the full flag set: DEFAULT_FLAGS overlaid with any DB overrides."""
    flags = dict(DEFAULT_FLAGS)
    rows = (await db.execute(select(ServiceFlag))).scalars().all()
    for row in rows:
        if row.key in flags:  # ignore keys the code no longer knows about
            flags[row.key] = _parse(row.value)
    return flags


async def get_flag(db, key: str) -> bool:
    """Return one flag by key. Unknown keys raise KeyError."""
    if key not in DEFAULT_FLAGS:
        raise KeyError(key)
    row = await db.get(ServiceFlag, key)
    if row is None:
        return DEFAULT_FLAGS[key]
    return _parse(row.value)


async def set_flag(db, key: str, value: bool) -> dict[str, bool]:
    """Upsert one flag (stored "true"/"false"). Returns the full flag set.

    Commit is the caller's responsibility; this only flushes.
    """
    if key not in DEFAULT_FLAGS:
        raise ValueError(f"unknown flag: {key}")
    row = await db.get(ServiceFlag, key)
    if row is None:
        row = ServiceFlag(key=key, value="true" if value else "false")
        db.add(row)
    else:
        row.value = "true" if value else "false"
    await db.flush()
    return await get_flags(db)


async def seed_defaults(db) -> None:
    """Insert a row for every default key that is missing. Idempotent.

    Commit is the caller's responsibility; this only flushes.
    """
    rows = (await db.execute(select(ServiceFlag.key))).scalars().all()
    existing = set(rows)
    for key, value in DEFAULT_FLAGS.items():
        if key not in existing:
            db.add(ServiceFlag(key=key, value="true" if value else "false"))
    await db.flush()
