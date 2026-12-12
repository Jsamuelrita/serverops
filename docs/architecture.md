# Architecture

## Overview

```mermaid
flowchart LR
    subgraph VM["Linux server (VM)"]
        A["Agent: collect.py<br/>psutil + systemctl is-active"]
    end
    subgraph PC["Windows PC"]
        B["FastAPI backend<br/>validation, alerts, auth"]
        D[("SQLite<br/>serverops.db")]
        L["Rotating log file"]
        B --> D
        B --> L
    end
    U["Browser<br/>dashboard"]
    A -- "POST /readings<br/>X-API-Key: per-server token" --> B
    U -- "session cookie<br/>GET /servers, /alerts, ..." --> B
```

Two kinds of client use two separate credentials. Agents use a per-server token and can only post readings. People use a login session and can only read, except admins, who can also change alert rules. Neither credential works for the other's job.

## Data flow

1. The agent collects CPU, memory, disk, uptime, CPU count and service states every `interval_seconds`.
2. It sends them as JSON to `POST /readings` with its token in the `X-API-Key` header.
3. The backend hashes the token and looks it up. An unknown or revoked token gets `401`. A valid token used for a different `server_name` gets `403`.
4. The backend validates the values (ranges and service-name patterns), stamps the reading with **its own** UTC time, and saves it.
5. It then evaluates alert rules and service alerts for that server, opening or resolving alerts.
6. The dashboard polls the backend every 5 seconds. Online or offline status is computed by the backend from the age of the newest reading, never from the agent's clock or the browser's.

## Alert logic

- **Metric alert:** opens when the last N readings (default 3) are all above the threshold (default 90%). Resolves when the last N are all at or below it. Mixed readings keep the current state, which prevents flapping.
- **Service alert:** opens after 2 consecutive readings where the service is not `active`, and resolves after 2 consecutive `active` readings.
- Only one active alert exists per server and metric. Metric alerts track their peak value.
- **Offline detection** is a status, not an alert record.

## Database tables

| Table | Holds |
|---|---|
| `readings` | One row per reading: server, receive time, metrics, uptime, CPU count, services (JSON) |
| `alert_rules` | Threshold and consecutive-reading count per metric |
| `alerts` | Active and resolved alerts, with open and resolve times |
| `users` | Username, scrypt password hash, role |
| `sessions` | SHA-256 hash of the session token, expiry |
| `agent_tokens` | Server name, SHA-256 hash of the token, revocation time |
| `login_failures` | Failed login attempts used for throttling |

All SQL uses placeholders. Values are never pasted into SQL text.

## Endpoints

| Method and path | Who | Purpose |
|---|---|---|
| `GET /health` | Anyone | Liveness check |
| `GET /login`, `POST /login` | Anyone | Login page and login |
| `POST /logout`, `GET /me` | Signed in | End a session, show the current user |
| `GET /` | Signed in | Dashboard page |
| `POST /readings` | Agent token | Submit a reading |
| `GET /servers` | Signed in | Latest reading, status and age for each server |
| `GET /servers/{name}/latest` | Signed in | One server's latest reading |
| `GET /servers/{name}/history?minutes=N` | Signed in | Readings for the last 1 to 1440 minutes (at most 500 points) |
| `GET /alert-rules` | Signed in | Current alert rules |
| `PUT /alert-rules/{metric}` | Admin | Change a rule |
| `GET /alerts?status=&limit=` | Signed in | Active or resolved alerts |

## Source layout

| Path | Purpose |
|---|---|
| `agent/collect.py` | The agent |
| `backend/main.py` | API, authentication, logging, retention |
| `backend/database.py` | All SQL, password hashing, alert evaluation |
| `backend/create_user.py`, `backend/manage_tokens.py` | Local administration commands |
| `backend/static/` | Dashboard and login pages (plain HTML and JavaScript) |
| `backend/tests/` | Automated tests |
| `docs/` | This documentation |

## Design decisions

- **SQLite:** free, built in, no server to run. Fine for one-writer, home-lab scale. PostgreSQL would be the next step for many servers.
- **No JavaScript framework or build step:** the dashboard is two static files, so there is nothing extra to install. All dynamic text is set with `textContent`, which prevents injected markup.
- **Backend-side status and timestamps:** one trusted clock.
- **Local commands for accounts and tokens:** there is no web endpoint to attack. Anyone with access to the database file already controls the system.