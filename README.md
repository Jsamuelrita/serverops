# ServerOps

A Linux server monitoring dashboard built with Python.

## Purpose

Monitor a Linux server, view its health and recent history,
and detect problems through dashboard alerts.

This is a portfolio project developed alongside practical
learning in Python, Linux, networking, and server administration.

## Cost requirement

The project must run locally using free software.
No paid hosting, subscriptions, domains, APIs, or trials are required.

## Version 1 scope

- Monitor one Linux virtual machine.
- Collect CPU, memory, disk usage, uptime, and selected service status.
- Display server health and recent readings in a web dashboard.
- Store readings in a database.
- Show configurable threshold alerts.
- Detect when a server stops reporting.
- Support administrator and viewer accounts.
- Include tests, setup instructions, and a demonstration.

## Out of scope for version 1

- Remote commands and service restarts.
- Backup management.
- Public registration.
- Email or SMS notifications.
- Cloud hosting.
- Enterprise-scale infrastructure.

## Planned architecture

1. Python agent collects readings on the Linux server (psutil).
2. Python backend (FastAPI) receives and validates readings.
3. Database stores readings, servers, accounts, and alerts (SQLite).
4. Web dashboard displays status and history (plain HTML and JavaScript).

All chosen tools are free and open source.

## Milestones

- [X] 1. Set up the Linux lab and collect system readings.
- [X] 2. Send, store, and display readings.
- [X] 3. Add history, charts, alerts, and missing-report detection.
- [X] 4. Add login, permissions, and reliability tests.
- [ ] 5. Polish, document, and demonstrate the application.

## Completion criteria

A user can follow the setup instructions, connect a Linux
virtual machine, view real readings and history, trigger an
alert, and observe it resolve.

Tests verify key behavior, including rejected credentials
and detection of missing readings.

## Current status

Early development.

- Milestone 1 (Foundation): complete. Ubuntu Server VM (VirtualBox, bridged network) and a Python script (`agent/collect.py`) that reads CPU, memory, disk, and uptime. Lab details are in `docs/lab-setup.md`.
- Milestone 2.1 (Backend skeleton): complete. FastAPI backend with a health check and a validated `POST /readings` endpoint.
- Milestone 2.2 (Storage and tests): complete. Readings are saved in SQLite, `GET /servers/{server_name}/latest` returns the newest one, and the first automated tests run with pytest.
- Milestoner 2.3 the agent sends real readings from the VM to the backend.
- Milestone 2.4 (Dashboard): complete. A web page at `http://127.0.0.1:8000/` shows each server's CPU, memory, disk, uptime, and last-contact time, refreshing every 5 seconds. Milestone 2 is complete.
- Milestone 3.1 (History and chart): complete. `GET /servers/{server_name}/history` returns recent readings, and each dashboard card shows a 60-minute line chart of CPU, memory, and disk.
- Milestone 3.2 (Offline detection): complete. The backend marks a server offline when it has not reported for 30 seconds (configurable with `SERVEROPS_OFFLINE_SECONDS`), and the dashboard shows an Online/Offline badge.
- Milestone 3.3 (Alerts): complete. Per-metric alert rules (default 90% for 3 consecutive readings) are stored in the database and can be changed with `PUT /alert-rules/{metric}`. Alerts open when a metric stays above its threshold, resolve when it recovers, and are listed by `GET /alerts`.
- Milestone 3.4 (Alerts on the dashboard and service checks): complete. The agent reports the status of configured systemd services, a service that is not active for 2 consecutive readings opens an alert, and the dashboard shows active alerts and recently resolved alerts. Milestone 3 is complete.
- Milestone 4.1 (Accounts and login): complete. Users are stored with salted scrypt password hashes, sign in on a login page, and receive an HttpOnly session cookie. The dashboard page redirects to login without a session. Read endpoints are still open until 4.2.
- Milestone 4.2 (Roles and protected endpoints): complete. All data endpoints require a login. Viewers can read everything, only administrators can change alert rules, and the agent token can only post readings.
- Milestone 4.3 (Agent credentials): complete. Each server has its own revocable token, created with `manage_tokens.py` and stored only as a hash. A token is valid only for its own server name. The shared token variable was removed.
- Milestone 4.4 (Reliability): complete. Rotating log file, login throttling (5 failures in 10 minutes blocks that username), readings kept for 30 days by default, API docs disabled by default, and 78 automated tests. Milestone 4 is complete.
- Next: Milestone 5, polish, documentation, screenshots, and a demonstration video.

## Run the backend (Windows)

```
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload
```

Then open http://127.0.0.1:8000/ and sign in. The API docs page is disabled by default; set `SERVEROPS_ENABLE_DOCS=1` to enable it for development.



## Run the tests (Windows)

```
cd backend
pip install -r requirements-dev.txt
pytest
```


## Run the agent (Linux VM)

```
cd ~/serverops-agent
source venv/bin/activate
cp config.example.json config.json   # then edit backend_url and token
python collect.py
```

Create a token for each server on the backend machine (it is shown once):

```
cd backend
python manage_tokens.py create serverops-lab
```

Put it in the agent's `config.json`. Revoke a token with `python manage_tokens.py revoke <id>`.
uvicorn main:app --host 0.0.0.0 --port 8000
```

Never commit `config.json` or the token.

## View the dashboard

Start the backend, then open http://127.0.0.1:8000/ in a browser.


## Create a user

```
cd backend
python create_user.py admin --role admin
python create_user.py viewer1 --role viewer
```

Passwords are typed at a hidden prompt (at least 12 characters). There is no public registration.



## Roles

- **admin**: view the dashboard and data, change alert rules.
- **viewer**: view the dashboard and data.
- **agent token**: one per server. Sends readings for that server only with `POST /readings`.



## Configuration

Optional environment variables for the backend:

| Variable | Default | Purpose |
|---|---|---|
| `SERVEROPS_DB` | `backend/serverops.db` | Database file |
| `SERVEROPS_LOG` | `backend/logs/serverops.log` | Log file (`off` disables it) |
| `SERVEROPS_RETENTION_DAYS` | `30` | Days of readings to keep |
| `SERVEROPS_OFFLINE_SECONDS` | `30` | Silence before a server is shown offline |
| `SERVEROPS_ENABLE_DOCS` | unset | Set to `1` to enable `/docs` |