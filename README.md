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

1. Python agent collects readings on the Linux server.
2. Python backend receives and validates readings.
3. Database stores readings, servers, accounts, and alerts.
4. Web dashboard displays status and history.

Framework and database choices will be documented as development progresses.

## Milestones

- [ ] 1. Set up the Linux lab and collect system readings.
- [ ] 2. Send, store, and display readings.
- [ ] 3. Add history, charts, alerts, and missing-report detection.
- [ ] 4. Add login, permissions, and reliability tests.
- [ ] 5. Polish, document, and demonstrate the application.

## Completion criteria

A user can follow the setup instructions, connect a Linux
virtual machine, view real readings and history, trigger an
alert, and observe it resolve.

Tests verify key behavior, including rejected credentials
and detection of missing readings.

## Current status

Planning. Application code has not been implemented yet.
