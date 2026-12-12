# Security notes

ServerOps is a home-lab project. This page states what it protects against and what it does not.

## What is in place

| Area | Design |
|---|---|
| Passwords | Salted scrypt hashes, minimum 12 characters, no public registration |
| Login errors | Same message and timing path for wrong password and unknown user |
| Sessions | Random 256-bit token in an `HttpOnly`, `SameSite=Strict` cookie. Only a SHA-256 hash is stored. 12-hour lifetime, deleted on logout |
| Login throttling | 5 failures in 10 minutes blocks that username (stored in the database, so a restart does not reset it) |
| Agent credentials | One token per server, stored hashed, revocable. A token only works for its own `server_name` |
| Separation | An agent token cannot read data or change rules. A login session cannot post readings |
| Roles | Viewers read. Only admins change alert rules (`403` for viewers) |
| Input validation | Numeric ranges, name patterns, and a limit on service entries |
| SQL | Parameterized queries only |
| Dashboard | All dynamic text uses `textContent` |
| Secrets | Tokens and passwords are never logged or committed. `config.json`, databases and logs are ignored by Git |
| Logging | Logins, failures, blocked logins, rejected tokens and rule changes, with rotation. Usernames are escaped to prevent forged log lines |
| Surface | `/docs` and `/openapi.json` are disabled by default |
| Retention | Readings older than 30 days and expired sessions are deleted |

## Known limits

- **No HTTPS.** Passwords, cookies and agent tokens cross the network unencrypted. This is acceptable on a trusted home network and is not acceptable on the internet. A reverse proxy with TLS would be the fix.
- **Throttling is per username, not per IP.** Someone who knows a username can lock that account for up to 10 minutes.
- **Tokens do not expire.** They work until revoked.
- **The agent token is stored in `config.json` on the monitored server.** `chmod 600` restricts it to one user, but root can read it.
- **Anyone who can read the database file can read all data.** Hashes protect secrets, not the readings themselves.
- **Read access is by role, not by server.** Every signed-in user sees every server.
- **No account management in the web interface.** Users and tokens are created from local commands.
- **Logs contain usernames and IP addresses.** Keep them private.
- **Alert history is not purged.**
- **The agent runs `systemctl is-active` with fixed arguments.** It never uses a shell, and service names come from its own config file.

## Reporting a problem

This is a personal portfolio project. Open an issue on the GitHub repository.