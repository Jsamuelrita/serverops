import asyncio
import json
import logging
import math
import os
import re
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, Security
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field, field_validator

from database import (
    authenticate,
    clear_login_failures,
    create_session,
    delete_session,
    evaluate_alerts,
    evaluate_service_alerts,
    get_history,
    get_latest_per_server,
    get_latest_reading,
    get_rules,
    get_session_user,
    init_alerts_db,
    init_auth_db,
    init_db,
    init_security_db,
    init_tokens_db,
    is_login_blocked,
    list_alerts,
    purge_old_data,
    record_login_failure,
    save_reading,
    update_rule,
    verify_agent_token,
)

MAX_HISTORY_POINTS = 500

LOG_DEFAULT = Path(__file__).parent / "logs" / "serverops.log"
DEFAULT_RETENTION_DAYS = 30
PURGE_INTERVAL_SECONDS = 6 * 3600
DOCS_ENABLED = os.environ.get("SERVEROPS_ENABLE_DOCS") == "1"

logger = logging.getLogger("serverops")


def setup_logging():
    logger.setLevel(logging.INFO)
    target = os.environ.get("SERVEROPS_LOG", str(LOG_DEFAULT))
    if target.lower() == "off" or logger.handlers:
        return
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        path, maxBytes=1_000_000, backupCount=5, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def retention_days() -> int:
    try:
        value = int(os.environ.get("SERVEROPS_RETENTION_DAYS", DEFAULT_RETENTION_DAYS))
    except ValueError:
        return DEFAULT_RETENTION_DAYS
    return value if value > 0 else DEFAULT_RETENTION_DAYS


def run_purge():
    days = retention_days()
    deleted = purge_old_data(days)
    if deleted:
        logger.info("retention: deleted %d readings older than %d days", deleted, days)


async def purge_loop():
    while True:
        await asyncio.sleep(PURGE_INTERVAL_SECONDS)
        try:
            await asyncio.to_thread(run_purge)
        except Exception:
            logger.exception("retention purge failed")

SESSION_COOKIE = "serverops_session"
SESSION_HOURS = 12


def current_user(request: Request):
    token = request.cookies.get(SESSION_COOKIE)
    return get_session_user(token) if token else None



def require_login(request: Request):
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Login required")
    return user


def require_admin(user: dict = Depends(require_login)):
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Administrator role required")
    return user

DEFAULT_OFFLINE_SECONDS = 30


def offline_threshold() -> int:
    try:
        value = int(os.environ.get("SERVEROPS_OFFLINE_SECONDS", DEFAULT_OFFLINE_SECONDS))
    except ValueError:
        return DEFAULT_OFFLINE_SECONDS
    return value if value > 0 else DEFAULT_OFFLINE_SECONDS


def with_status(row: dict) -> dict:
    received = datetime.fromisoformat(row["received_at"])
    age = max(0, int((datetime.now(timezone.utc) - received).total_seconds()))
    status = "offline" if age > offline_threshold() else "online"
    services = json.loads(row["services"]) if row.get("services") else {}
    return {**row, "services": services, "age_seconds": age, "status": status}

STATIC_DIR = Path(__file__).parent / "static"

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_agent(
    request: Request, key: str | None = Security(api_key_header)
) -> str:
    server_name = verify_agent_token(key) if key else None
    if server_name is None:
        logger.warning("agent token rejected ip=%s", client_ip(request))
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
    return server_name


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    init_db()
    init_alerts_db()
    init_auth_db()
    init_tokens_db()
    init_security_db()
    run_purge()
    task = asyncio.create_task(purge_loop())
    yield
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


app = FastAPI(
    title="ServerOps Backend",
    lifespan=lifespan,
    docs_url="/docs" if DOCS_ENABLED else None,
    redoc_url=None,
    openapi_url="/openapi.json" if DOCS_ENABLED else None,
)



SERVICE_NAME = re.compile(r"[A-Za-z0-9@._:-]{1,64}")
SERVICE_STATE = re.compile(r"[a-z-]{1,32}")


class Reading(BaseModel):
    server_name: str = Field(min_length=1, max_length=100)
    cpu_percent: float = Field(ge=0, le=100)
    memory_percent: float = Field(ge=0, le=100)
    disk_percent: float = Field(ge=0, le=100)
    uptime_seconds: int = Field(ge=0)
    cpu_count: int = Field(ge=1)
    services: dict[str, str] | None = Field(default=None, max_length=10)

    @field_validator("services")
    @classmethod
    def check_services(cls, value):
        if value is None:
            return value
        for name, state in value.items():
            if not SERVICE_NAME.fullmatch(name) or not SERVICE_STATE.fullmatch(state):
                raise ValueError("invalid service name or state")
        return value


@app.get("/", include_in_schema=False)
def dashboard(request: Request):
    if current_user(request) is None:
        return RedirectResponse("/login", status_code=303)
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/readings", status_code=201)
def receive_reading(
    reading: Reading, request: Request, agent_server: str = Depends(require_agent)
):
    if reading.server_name != agent_server:
        logger.warning(
            "token for %r used to post as %r ip=%s",
            agent_server, reading.server_name, client_ip(request),
        )
        raise HTTPException(
            status_code=403, detail="This token is not valid for that server"
        )
    received_at = datetime.now(timezone.utc).isoformat()
    reading_id = save_reading(reading.model_dump(), received_at)
    evaluate_alerts(reading.server_name, received_at)
    evaluate_service_alerts(reading.server_name, received_at)
    return {"id": reading_id, "received_at": received_at, "reading": reading}

@app.get("/servers", dependencies=[Depends(require_login)])
def list_servers():
    return [with_status(row) for row in get_latest_per_server()]


@app.get("/servers/{server_name}/latest", dependencies=[Depends(require_login)])
def latest_reading(server_name: str):
    row = get_latest_reading(server_name)
    if row is None:
        raise HTTPException(status_code=404, detail="No readings for this server")
    return with_status(row)

@app.get("/servers/{server_name}/history", dependencies=[Depends(require_login)])
def history(server_name: str, minutes: int = Query(60, ge=1, le=1440)):
    since = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
    rows = get_history(server_name, since)
    if len(rows) > MAX_HISTORY_POINTS:
        step = math.ceil(len(rows) / MAX_HISTORY_POINTS)
        rows = rows[::step]
    return rows



class RuleUpdate(BaseModel):
    threshold: float = Field(gt=0, le=100)
    consecutive: int = Field(ge=1, le=100)


@app.get("/alert-rules", dependencies=[Depends(require_login)])
def alert_rules():
    return get_rules()


@app.put("/alert-rules/{metric}")
def change_alert_rule(
    metric: str, rule: RuleUpdate, admin: dict = Depends(require_admin)
):
    if not update_rule(metric, rule.threshold, rule.consecutive):
        raise HTTPException(status_code=404, detail="Unknown metric")
    logger.info(
        "alert rule changed metric=%s threshold=%s consecutive=%s by=%r",
        metric, rule.threshold, rule.consecutive, admin["username"],
    )
    return {"metric": metric, **rule.model_dump()}


@app.get("/alerts", dependencies=[Depends(require_login)])
def alerts(
    status: str | None = Query(None, pattern="^(active|resolved)$"),
    limit: int = Query(100, ge=1, le=500),
):
    return list_alerts(status, limit)



@app.get("/login", include_in_schema=False)
def login_page():
    return FileResponse(STATIC_DIR / "login.html")


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


@app.post("/login")
def login(body: Login, request: Request, response: Response):
    ip = client_ip(request)
    if is_login_blocked(body.username):
        logger.warning("login blocked (too many failures) user=%r ip=%s", body.username, ip)
        raise HTTPException(
            status_code=429,
            detail="Too many failed attempts. Try again in a few minutes.",
            headers={"Retry-After": "600"},
        )
    user = authenticate(body.username, body.password)
    if user is None:
        record_login_failure(body.username)
        logger.warning("login failed user=%r ip=%s", body.username, ip)
        raise HTTPException(status_code=401, detail="Invalid username or password")
    clear_login_failures(body.username)
    token = create_session(user["id"], SESSION_HOURS)
    logger.info("login ok user=%r role=%s ip=%s", user["username"], user["role"], ip)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_HOURS * 3600),
        httponly=True,
        samesite="strict",
    )
    return {"username": user["username"], "role": user["role"]}


@app.post("/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        delete_session(token)
    response.delete_cookie(SESSION_COOKIE)
    return {"status": "logged out"}


@app.get("/me")
def me(request: Request):
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Not logged in")
    return {"username": user["username"], "role": user["role"]}