import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).parent / "serverops.db"


def get_connection():
    db_path = os.environ.get("SERVEROPS_DB", str(DEFAULT_DB_PATH))
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with closing(get_connection()) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                server_name TEXT NOT NULL,
                received_at TEXT NOT NULL,
                cpu_percent REAL NOT NULL,
                memory_percent REAL NOT NULL,
                disk_percent REAL NOT NULL,
                uptime_seconds INTEGER NOT NULL,
                cpu_count INTEGER NOT NULL
            )
            """
        )
        columns = [row["name"] for row in conn.execute("PRAGMA table_info(readings)")]
        if "services" not in columns:
            conn.execute("ALTER TABLE readings ADD COLUMN services TEXT")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_readings_server "
            "ON readings (server_name, id)"
        )
        conn.commit()

def save_reading(reading: dict, received_at: str) -> int:
    services = reading.get("services")
    with closing(get_connection()) as conn:
        cursor = conn.execute(
            """
            INSERT INTO readings (server_name, received_at, cpu_percent,
                memory_percent, disk_percent, uptime_seconds, cpu_count, services)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                reading["server_name"],
                received_at,
                reading["cpu_percent"],
                reading["memory_percent"],
                reading["disk_percent"],
                reading["uptime_seconds"],
                reading["cpu_count"],
                json.dumps(services) if services else None,
            ),
        )
        conn.commit()
        return cursor.lastrowid


def get_latest_reading(server_name: str):
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT * FROM readings WHERE server_name = ? "
            "ORDER BY id DESC LIMIT 1",
            (server_name,),
        ).fetchone()
        return dict(row) if row else None




def get_latest_per_server():
    with closing(get_connection()) as conn:
        rows = conn.execute(
            """
            SELECT r.* FROM readings r
            JOIN (
                SELECT server_name, MAX(id) AS max_id
                FROM readings GROUP BY server_name
            ) latest ON r.id = latest.max_id
            ORDER BY r.server_name
            """
        ).fetchall()
        return [dict(row) for row in rows]



def get_history(server_name: str, since: str):
    with closing(get_connection()) as conn:
        rows = conn.execute(
            """
            SELECT received_at, cpu_percent, memory_percent, disk_percent
            FROM readings
            WHERE server_name = ? AND received_at >= ?
            ORDER BY id ASC
            """,
            (server_name, since),
        ).fetchall()
        return [dict(row) for row in rows]




METRICS = ("cpu_percent", "memory_percent", "disk_percent")
DEFAULT_THRESHOLD = 90.0
DEFAULT_CONSECUTIVE = 3


def init_alerts_db():
    with closing(get_connection()) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alert_rules (
                metric TEXT PRIMARY KEY,
                threshold REAL NOT NULL,
                consecutive INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                server_name TEXT NOT NULL,
                metric TEXT NOT NULL,
                status TEXT NOT NULL,
                threshold REAL NOT NULL,
                peak_value REAL NOT NULL,
                opened_at TEXT NOT NULL,
                resolved_at TEXT
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_alerts_lookup "
            "ON alerts (status, server_name, metric)"
        )
        for metric in METRICS:
            conn.execute(
                "INSERT OR IGNORE INTO alert_rules (metric, threshold, consecutive) "
                "VALUES (?, ?, ?)",
                (metric, DEFAULT_THRESHOLD, DEFAULT_CONSECUTIVE),
            )
        conn.commit()


def get_rules():
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT metric, threshold, consecutive FROM alert_rules ORDER BY metric"
        ).fetchall()
        return [dict(row) for row in rows]


def update_rule(metric: str, threshold: float, consecutive: int) -> bool:
    with closing(get_connection()) as conn:
        cursor = conn.execute(
            "UPDATE alert_rules SET threshold = ?, consecutive = ? WHERE metric = ?",
            (threshold, consecutive, metric),
        )
        conn.commit()
        return cursor.rowcount == 1


def evaluate_alerts(server_name: str, now: str):
    rules = get_rules()
    if not rules:
        return
    limit = max(rule["consecutive"] for rule in rules)
    with closing(get_connection()) as conn:
        recent = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM readings WHERE server_name = ? "
                "ORDER BY id DESC LIMIT ?",
                (server_name, limit),
            )
        ]
        for rule in rules:
            window = recent[: rule["consecutive"]]
            if len(window) < rule["consecutive"]:
                continue
            values = [row[rule["metric"]] for row in window]
            active = conn.execute(
                "SELECT id, peak_value FROM alerts "
                "WHERE server_name = ? AND metric = ? AND status = 'active'",
                (server_name, rule["metric"]),
            ).fetchone()
            if all(v > rule["threshold"] for v in values):
                if active is None:
                    conn.execute(
                        "INSERT INTO alerts (server_name, metric, status, "
                        "threshold, peak_value, opened_at) "
                        "VALUES (?, ?, 'active', ?, ?, ?)",
                        (server_name, rule["metric"], rule["threshold"],
                         max(values), now),
                    )
                elif max(values) > active["peak_value"]:
                    conn.execute(
                        "UPDATE alerts SET peak_value = ? WHERE id = ?",
                        (max(values), active["id"]),
                    )
            elif active is not None and all(v <= rule["threshold"] for v in values):
                conn.execute(
                    "UPDATE alerts SET status = 'resolved', resolved_at = ? "
                    "WHERE id = ?",
                    (now, active["id"]),
                )
        conn.commit()


def list_alerts(status: str | None = None, limit: int = 100):
    with closing(get_connection()) as conn:
        if status:
            rows = conn.execute(
                "SELECT * FROM alerts WHERE status = ? ORDER BY id DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]

    

SERVICE_CONSECUTIVE = 2


def evaluate_service_alerts(server_name: str, now: str):
    with closing(get_connection()) as conn:
        recent = conn.execute(
            "SELECT services FROM readings WHERE server_name = ? "
            "ORDER BY id DESC LIMIT ?",
            (server_name, SERVICE_CONSECUTIVE),
        ).fetchall()
        if len(recent) < SERVICE_CONSECUTIVE:
            return
        states = [json.loads(r["services"]) if r["services"] else {} for r in recent]
        for name in states[0]:
            values = [s.get(name) for s in states]
            if any(v is None for v in values):
                continue
            metric = "service:" + name
            active = conn.execute(
                "SELECT id FROM alerts "
                "WHERE server_name = ? AND metric = ? AND status = 'active'",
                (server_name, metric),
            ).fetchone()
            if all(v != "active" for v in values):
                if active is None:
                    conn.execute(
                        "INSERT INTO alerts (server_name, metric, status, "
                        "threshold, peak_value, opened_at) "
                        "VALUES (?, ?, 'active', 0, 0, ?)",
                        (server_name, metric, now),
                    )
            elif active is not None and all(v == "active" for v in values):
                conn.execute(
                    "UPDATE alerts SET status = 'resolved', resolved_at = ? "
                    "WHERE id = ?",
                    (now, active["id"]),
                )
        conn.commit()