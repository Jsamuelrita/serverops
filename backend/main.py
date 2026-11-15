from datetime import datetime, timezone

from fastapi import FastAPI
from pydantic import BaseModel, Field

app = FastAPI(title="ServerOps Backend")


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
    return {"received_at": received_at, "reading": reading}