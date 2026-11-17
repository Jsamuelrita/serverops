from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from database import get_latest_reading, init_db, save_reading


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="ServerOps Backend", lifespan=lifespan)


class Reading(BaseModel):
    server_name: str = Field(min_length=1, max_length=100)
    cpu_percent: float = Field(ge=0, le=100)
    memory_percent: float = Field(ge=0, le=100)
    disk_percent: float = Field(ge=0, le=100)
    uptime_seconds: int = Field(ge=0)
    cpu_count: int = Field(ge=1)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/readings", status_code=201)
def receive_reading(reading: Reading):
    received_at = datetime.now(timezone.utc).isoformat()
    reading_id = save_reading(reading.model_dump(), received_at)
    return {"id": reading_id, "received_at": received_at, "reading": reading}


@app.get("/servers/{server_name}/latest")
def latest_reading(server_name: str):
    row = get_latest_reading(server_name)
    if row is None:
        raise HTTPException(status_code=404, detail="No readings for this server")
    return row