import uuid
from datetime import datetime, timezone

import db


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def log_usage(
    provider: str,
    kind: str,
    ok: bool,
    http_status: int | None = None,
    first_ms: float | None = None,
    total_ms: float | None = None,
    units: float = 1,
    unit_type: str = "requests",
    session_id: str | None = None,
) -> None:
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO usage_log(id, ts, provider, kind, ok, http_status, first_ms, "
            "total_ms, units, unit_type, session_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                utc_now(),
                provider,
                kind,
                int(ok),
                http_status,
                first_ms,
                total_ms,
                units,
                unit_type,
                session_id,
            ),
        )


def usage(days: int) -> list[dict]:
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT substr(ts, 1, 10) AS day, provider, unit_type, "
            "COUNT(*) AS requests, SUM(units) AS units, SUM(ok) AS successes "
            "FROM usage_log WHERE date(ts) >= date('now', ?) "
            "GROUP BY day, provider, unit_type ORDER BY day DESC, provider",
            (f"-{days} days",),
        ).fetchall()
    return [dict(row) for row in rows]


def latency() -> dict:
    with db.connection() as conn:
        averages = conn.execute(
            "SELECT provider, kind, ROUND(AVG(first_ms), 1) AS average_first_ms, "
            "ROUND(AVG(total_ms), 1) AS average_total_ms, COUNT(*) AS calls "
            "FROM usage_log GROUP BY provider, kind ORDER BY provider, kind"
        ).fetchall()
        recent = conn.execute(
            "SELECT ts, provider, kind, ok, http_status, first_ms, total_ms, units, unit_type "
            "FROM usage_log ORDER BY ts DESC LIMIT 20"
        ).fetchall()
    return {"averages": [dict(row) for row in averages], "recent": [dict(row) for row in recent]}
