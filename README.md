# ServerOps
![tests](https://github.com/Jsamuelrita/serverops/actions/workflows/tests.yml/badge.svg)

A Linux server monitoring dashboard built with Python.

An agent on a Linux server reports CPU, memory, disk, uptime and service status to a backend. The backend stores readings, detects missing reports, evaluates alert rules, and serves a login-protected web dashboard.

## Status

Milestones 1 to 4 are complete. Milestone 5 (documentation, automated checks, screenshots, demonstration) is in progress. Tests run automatically on every push with GitHub Actions.

- [x] 1. Linux lab and system readings
- [x] 2. Send, store, and display readings
- [x] 3. History, charts, alerts, and missing-report detection
- [x] 4. Login, roles, per-server credentials, and reliability
- [ ] 5. Polish, document, and demonstrate

The setup instructions below have not yet been verified on a clean machine. That check is planned for part 5.4.

## Features

- Collects CPU, memory, disk usage, uptime, and the state of chosen systemd services
- Stores readings in SQLite and shows a 60-minute chart per server
- Marks a server offline when it stops reporting (30 seconds by default)
- Alert rules per metric (default 90% for 3 consecutive readings) and alerts for stopped services, with active and resolved states
- Login with administrator and viewer roles
- One revocable token per monitored server
- Rotating log file, login throttling, data retention, 78 automated tests

## Cost

Everything runs locally on free software. No paid hosting, subscriptions, domains, APIs, or trials are needed. Tools used: Python, FastAPI, Uvicorn, SQLite, pytest, psutil, VirtualBox, Ubuntu Server.

## Architecture

See [docs/architecture.md](docs/architecture.md) for a diagram, data flow, database tables, and endpoints. See [docs/security.md](docs/security.md) for the security design and known limits. The lab VM is described in [docs/lab-setup.md](docs/lab-setup.md).

## Setup

Tested with Python 3.14 on Windows 11 (backend) and Ubuntu Server 26.04 (agent).

### 1. Backend (Windows)

```
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If PowerShell blocks the activate script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

Create an administrator and a viewer. Passwords are typed at a hidden prompt (at least 12 characters). There is no public registration.

```
python create_user.py admin --role admin
python create_user.py viewer1 --role viewer
```

Create a token for the server you want to monitor. It is shown once, so copy it now.

```
python manage_tokens.py create serverops-lab
```

The name must match the `server_name` in the agent's config. List tokens with `python manage_tokens.py list` and revoke one with `python manage_tokens.py revoke <id>`.

Start the backend so other machines on your network can reach it:

```
uvicorn main:app --host 0.0.0.0 --port 8000
```

If the agent runs on another machine, allow port 8000 through the Windows firewall for your local network only. Windows may classify a home network as Public, which a Private-only rule will not match.

Open http://127.0.0.1:8000/ and sign in.

### 2. Agent (Linux server or VM)

Copy `agent/collect.py`, `agent/requirements.txt` and `agent/config.example.json` to the server, for example into `~/serverops-agent`.

```
cd ~/serverops-agent
sudo apt install -y python3-venv
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp config.example.json config.json
chmod 600 config.json
```

Edit `config.json`:

| Key | Meaning |
|---|---|
| `backend_url` | Address of the backend, for example `http://192.168.1.50:8000` |
| `server_name` | Must match the name the token was created for |
| `token` | The token printed by `manage_tokens.py create` |
| `interval_seconds` | Seconds between readings (10 is a good default) |
| `services` | systemd services to check, for example `["cron"]` |

Run it:

```
python collect.py
```

You should see `sent, backend replied 201` about every 11 seconds, and the server appears on the dashboard. Never commit `config.json` or a token.

### 3. Tests

```
cd backend
pip install -r requirements-dev.txt
pytest
```

## Roles

| Who | Can do |
|---|---|
| Not signed in | See `/health` and the login page |
| viewer | View the dashboard and all data |
| admin | Everything a viewer can, plus change alert rules |
| agent token | Send readings for its own server with `POST /readings`, nothing else |

## Configuration

Optional environment variables for the backend:

| Variable | Default | Purpose |
|---|---|---|
| `SERVEROPS_DB` | `backend/serverops.db` | Database file |
| `SERVEROPS_LOG` | `backend/logs/serverops.log` | Log file (`off` disables it) |
| `SERVEROPS_RETENTION_DAYS` | `30` | Days of readings to keep |
| `SERVEROPS_OFFLINE_SECONDS` | `30` | Silence before a server is shown offline |
| `SERVEROPS_ENABLE_DOCS` | unset | Set to `1` to enable `/docs` |

## Demonstration

Stop a monitored service on the server (`sudo systemctl stop cron`). After about 30 seconds the dashboard shows an active alert. Start it again (`sudo systemctl start cron`) and the alert resolves. The application only reads service status. It never starts or stops anything.

## Not included in version 1

Remote commands and service control, backup management, public registration, email or SMS notifications, HTTPS, cloud hosting, and high availability. See [docs/security.md](docs/security.md) for the security consequences.