import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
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




SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
MIN_PASSWORD_LENGTH = 12
USERNAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{3,64}")
ROLES = ("admin", "viewer")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_hex, hash_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        digest = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt_hex),
            n=int(n), r=int(r), p=int(p), dklen=32,
        )
        return hmac.compare_digest(digest, bytes.fromhex(hash_hex))
    except ValueError:
        return False


DUMMY_HASH = hash_password("dummy-password-used-for-timing")


def init_auth_db():
    with closing(get_connection()) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('admin', 'viewer')),
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def create_user(username: str, password: str, role: str) -> int:
    if not USERNAME_PATTERN.fullmatch(username):
        raise ValueError("Username must be 3-64 characters: letters, digits, _ . -")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    if role not in ROLES:
        raise ValueError("Role must be admin or viewer")
    with closing(get_connection()) as conn:
        cursor = conn.execute(
            "INSERT INTO users (username, password_hash, role, created_at) "
            "VALUES (?, ?, ?, ?)",
            (username, hash_password(password), role,
             datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
        return cursor.lastrowid


def authenticate(username: str, password: str):
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT id, username, role, password_hash FROM users WHERE username = ?",
            (username,),
        ).fetchone()
    stored = row["password_hash"] if row else DUMMY_HASH
    valid = verify_password(password, stored)
    if row is None or not valid:
        return None
    return {"id": row["id"], "username": row["username"], "role": row["role"]}


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id: int, hours: float) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    with closing(get_connection()) as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now.isoformat(),))
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, created_at, expires_at) "
            "VALUES (?, ?, ?, ?)",
            (_token_hash(token), user_id, now.isoformat(),
             (now + timedelta(hours=hours)).isoformat()),
        )
        conn.commit()
    return token


def get_session_user(token: str):
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT u.id, u.username, u.role FROM sessions s "
            "JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND s.expires_at > ?",
            (_token_hash(token), datetime.now(timezone.utc).isoformat()),
        ).fetchone()
        return dict(row) if row else None


def delete_session(token: str):
    with closing(get_connection()) as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
        conn.commit()




SERVER_NAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,100}")


def init_tokens_db():
    with closing(get_connection()) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_tokens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                server_name TEXT NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                revoked_at TEXT
            )
            """
        )
        conn.commit()


def create_agent_token(server_name: str, token: str | None = None) -> str:
    if not SERVER_NAME_PATTERN.fullmatch(server_name):
        raise ValueError("Server name must be 1-100 characters: letters, digits, _ . -")
    token = token or "sop_" + secrets.token_urlsafe(32)
    with closing(get_connection()) as conn:
        conn.execute(
            "INSERT INTO agent_tokens (server_name, token_hash, created_at) "
            "VALUES (?, ?, ?)",
            (server_name, _token_hash(token), datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
    return token


def verify_agent_token(token: str):
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT server_name FROM agent_tokens "
            "WHERE token_hash = ? AND revoked_at IS NULL",
            (_token_hash(token),),
        ).fetchone()
    return row["server_name"] if row else None


def list_agent_tokens():
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT id, server_name, created_at, revoked_at "
            "FROM agent_tokens ORDER BY id"
        ).fetchall()
        return [dict(row) for row in rows]


def revoke_agent_token(token_id: int) -> bool:
    with closing(get_connection()) as conn:
        cursor = conn.execute(
            "UPDATE agent_tokens SET revoked_at = ? "
            "WHERE id = ? AND revoked_at IS NULL",
            (datetime.now(timezone.utc).isoformat(), token_id),
        )
        conn.commit()
        return cursor.rowcount == 1




LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_MINUTES = 10


def init_security_db():
    with closing(get_connection()) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS login_failures (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL,
                attempted_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_login_failures "
            "ON login_failures (username, attempted_at)"
        )
        conn.commit()


def record_login_failure(username: str):
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(minutes=LOGIN_WINDOW_MINUTES)
    with closing(get_connection()) as conn:
        conn.execute(
            "DELETE FROM login_failures WHERE attempted_at < ?",
            (cutoff.isoformat(),),
        )
        conn.execute(
            "INSERT INTO login_failures (username, attempted_at) VALUES (?, ?)",
            (username, now.isoformat()),
        )
        conn.commit()


def is_login_blocked(username: str) -> bool:
    since = datetime.now(timezone.utc) - timedelta(minutes=LOGIN_WINDOW_MINUTES)
    with closing(get_connection()) as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM login_failures "
            "WHERE username = ? AND attempted_at >= ?",
            (username, since.isoformat()),
        ).fetchone()[0]
    return count >= LOGIN_MAX_FAILURES


def clear_login_failures(username: str):
    with closing(get_connection()) as conn:
        conn.execute("DELETE FROM login_failures WHERE username = ?", (username,))
        conn.commit()


def purge_old_data(days: int) -> int:
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=days)).isoformat()
    with closing(get_connection()) as conn:
        deleted = conn.execute(
            "DELETE FROM readings WHERE received_at < ?", (cutoff,)
        ).rowcount
        conn.execute(
            "DELETE FROM sessions WHERE expires_at <= ?", (now.isoformat(),)
        )
        conn.commit()
        return deleted