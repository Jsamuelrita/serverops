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
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_readings_server "
            "ON readings (server_name, id)"
        )
        conn.commit()


def save_reading(reading: dict, received_at: str) -> int:
    with closing(get_connection()) as conn:
        cursor = conn.execute(
            """
            INSERT INTO readings (server_name, received_at, cpu_percent,
                memory_percent, disk_percent, uptime_seconds, cpu_count)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                reading["server_name"],
                received_at,
                reading["cpu_percent"],
                reading["memory_percent"],
                reading["disk_percent"],
                reading["uptime_seconds"],
                reading["cpu_count"],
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