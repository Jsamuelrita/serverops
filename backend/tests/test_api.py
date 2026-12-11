import pytest
from fastapi.testclient import TestClient

from main import app

TOKEN = "test-token"
HEADERS = {"X-API-Key": TOKEN}

VALID = {
    "server_name": "serverops-lab",
    "cpu_percent": 12.5,
    "memory_percent": 40.0,
    "disk_percent": 25.3,
    "uptime_seconds": 3600,
    "cpu_count": 2,
}


def add_agent(server="serverops-lab", token=TOKEN):
    from database import create_agent_token

    return create_agent_token(server, token)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVEROPS_DB", str(tmp_path / "test.db"))
    with TestClient(app, headers=HEADERS) as test_client:
        add_agent()
        make_user("admin")
        assert log_in(test_client).status_code == 200
        yield test_client


@pytest.fixture
def anon_client(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVEROPS_DB", str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def viewer_client(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVEROPS_DB", str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        add_agent()
        make_user("viewer")
        assert log_in(test_client).status_code == 200
        yield test_client

def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_valid_reading_is_accepted(client):
    response = client.post("/readings", json=VALID)
    assert response.status_code == 201
    assert response.json()["reading"]["server_name"] == "serverops-lab"


def test_cpu_over_100_is_rejected(client):
    bad = {**VALID, "cpu_percent": 150}
    response = client.post("/readings", json=bad)
    assert response.status_code == 422


def test_missing_field_is_rejected(client):
    bad = {k: v for k, v in VALID.items() if k != "disk_percent"}
    response = client.post("/readings", json=bad)
    assert response.status_code == 422


def test_latest_returns_most_recent_reading(client):
    client.post("/readings", json=VALID)
    client.post("/readings", json={**VALID, "cpu_percent": 77.0})
    response = client.get("/servers/serverops-lab/latest")
    assert response.status_code == 200
    assert response.json()["cpu_percent"] == 77.0


def test_latest_for_unknown_server_is_404(client):
    response = client.get("/servers/does-not-exist/latest")
    assert response.status_code == 404


def test_reading_survives_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVEROPS_DB", str(tmp_path / "restart.db"))
    with TestClient(app, headers=HEADERS) as first:
        add_agent()
        first.post("/readings", json=VALID)
    with TestClient(app) as second:
        make_user()
        log_in(second)
        response = second.get("/servers/serverops-lab/latest")
        assert response.status_code == 200


def test_missing_token_is_rejected_and_nothing_is_saved(anon_client):
    from database import get_latest_reading

    response = anon_client.post("/readings", json=VALID)
    assert response.status_code == 401
    assert get_latest_reading("serverops-lab") is None

def test_wrong_token_is_rejected(client):
    response = client.post(
        "/readings", json=VALID, headers={"X-API-Key": "wrong-token"}
    )
    assert response.status_code == 401





def test_servers_lists_latest_reading_per_server(client):
    from database import create_agent_token

    other = create_agent_token("other")
    client.post("/readings", json=VALID)
    client.post("/readings", json={**VALID, "cpu_percent": 77.0})
    client.post(
        "/readings",
        json={**VALID, "server_name": "other"},
        headers={"X-API-Key": other},
    )
    response = client.get("/servers")
    assert response.status_code == 200
    data = response.json()
    assert [s["server_name"] for s in data] == ["other", "serverops-lab"]
    lab = next(s for s in data if s["server_name"] == "serverops-lab")
    assert lab["cpu_percent"] == 77.0

def test_servers_is_empty_before_any_reading(client):
    assert client.get("/servers").json() == []


def test_dashboard_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]



def test_history_returns_readings_oldest_first(client):
    client.post("/readings", json={**VALID, "cpu_percent": 10.0})
    client.post("/readings", json={**VALID, "cpu_percent": 20.0})
    response = client.get("/servers/serverops-lab/history?minutes=60")
    assert response.status_code == 200
    assert [r["cpu_percent"] for r in response.json()] == [10.0, 20.0]


def test_history_excludes_readings_outside_the_window(client):
    from datetime import datetime, timedelta, timezone

    from database import save_reading

    old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    save_reading({**VALID, "cpu_percent": 99.0}, old)
    client.post("/readings", json={**VALID, "cpu_percent": 5.0})
    response = client.get("/servers/serverops-lab/history?minutes=60")
    assert [r["cpu_percent"] for r in response.json()] == [5.0]


def test_history_for_unknown_server_is_empty(client):
    assert client.get("/servers/nothing/history").json() == []


def test_history_rejects_invalid_window(client):
    assert client.get("/servers/serverops-lab/history?minutes=0").status_code == 422
    assert client.get("/servers/serverops-lab/history?minutes=99999").status_code == 422



def test_recent_reading_is_online(client):
    client.post("/readings", json=VALID)
    server = client.get("/servers").json()[0]
    assert server["status"] == "online"


def test_old_reading_is_offline(client):
    from datetime import datetime, timedelta, timezone

    from database import save_reading

    old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    save_reading(VALID, old)
    server = client.get("/servers").json()[0]
    assert server["status"] == "offline"
    assert server["age_seconds"] >= 300


def test_offline_threshold_is_configurable(client, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from database import save_reading

    old = (datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat()
    save_reading(VALID, old)
    assert client.get("/servers").json()[0]["status"] == "offline"
    monkeypatch.setenv("SERVEROPS_OFFLINE_SECONDS", "120")
    assert client.get("/servers").json()[0]["status"] == "online"


def test_latest_endpoint_includes_status(client):
    client.post("/readings", json=VALID)
    body = client.get("/servers/serverops-lab/latest").json()
    assert body["status"] == "online"




def post_cpu(client, *values):
    for value in values:
        response = client.post("/readings", json={**VALID, "cpu_percent": value})
        assert response.status_code == 201


def test_default_alert_rules(client):
    rules = client.get("/alert-rules").json()
    assert [r["metric"] for r in rules] == [
        "cpu_percent", "disk_percent", "memory_percent"
    ]
    assert all(r["threshold"] == 90.0 and r["consecutive"] == 3 for r in rules)


def test_single_spike_does_not_open_alert(client):
    post_cpu(client, 95, 10, 10, 95, 10)
    assert client.get("/alerts").json() == []


def test_sustained_breach_opens_one_alert(client):
    post_cpu(client, 95, 95, 95, 95, 95)
    alerts = client.get("/alerts?status=active").json()
    assert len(alerts) == 1
    assert alerts[0]["metric"] == "cpu_percent"
    assert alerts[0]["server_name"] == "serverops-lab"
    assert alerts[0]["resolved_at"] is None


def test_alert_peak_is_tracked(client):
    post_cpu(client, 95, 95, 95, 99)
    assert client.get("/alerts").json()[0]["peak_value"] == 99


def test_alert_resolves_after_recovery(client):
    post_cpu(client, 95, 95, 95)
    post_cpu(client, 10)
    assert client.get("/alerts").json()[0]["status"] == "active"
    post_cpu(client, 10, 10)
    alert = client.get("/alerts").json()[0]
    assert alert["status"] == "resolved"
    assert alert["resolved_at"] is not None


def test_rule_update_requires_token(anon_client):
    response = anon_client.put(
        "/alert-rules/cpu_percent", json={"threshold": 50, "consecutive": 2}
    )
    assert response.status_code == 401


def test_updated_rule_changes_alerting(client):
    response = client.put(
        "/alert-rules/cpu_percent", json={"threshold": 50, "consecutive": 2}
    )
    assert response.status_code == 200
    post_cpu(client, 60, 60)
    assert len(client.get("/alerts?status=active").json()) == 1


def test_invalid_rule_update_is_rejected(client):
    too_high = {"threshold": 150, "consecutive": 2}
    zero_count = {"threshold": 50, "consecutive": 0}
    assert client.put("/alert-rules/cpu_percent", json=too_high).status_code == 422
    assert client.put("/alert-rules/cpu_percent", json=zero_count).status_code == 422
    unknown = {"threshold": 50, "consecutive": 2}
    assert client.put("/alert-rules/nonsense", json=unknown).status_code == 404


def test_alerts_can_be_filtered_by_status(client):
    post_cpu(client, 95, 95, 95, 10, 10, 10, 95, 95, 95)
    assert len(client.get("/alerts").json()) == 2
    assert len(client.get("/alerts?status=active").json()) == 1
    assert len(client.get("/alerts?status=resolved").json()) == 1
    assert client.get("/alerts?status=bogus").status_code == 422   




def post_services(client, *states):
    for state in states:
        response = client.post(
            "/readings", json={**VALID, "services": {"cron": state}}
        )
        assert response.status_code == 201


def test_services_are_stored_and_returned(client):
    post_services(client, "active")
    body = client.get("/servers/serverops-lab/latest").json()
    assert body["services"] == {"cron": "active"}


def test_reading_without_services_still_works(client):
    client.post("/readings", json=VALID)
    assert client.get("/servers/serverops-lab/latest").json()["services"] == {}


def test_invalid_services_are_rejected(client):
    bad_name = {**VALID, "services": {"bad name!": "active"}}
    assert client.post("/readings", json=bad_name).status_code == 422
    too_many = {**VALID, "services": {f"svc{i}": "active" for i in range(11)}}
    assert client.post("/readings", json=too_many).status_code == 422


def test_service_down_opens_alert(client):
    post_services(client, "active", "inactive", "inactive")
    alerts = client.get("/alerts?status=active").json()
    assert [a["metric"] for a in alerts] == ["service:cron"]


def test_single_failed_service_check_does_not_alert(client):
    post_services(client, "active", "inactive", "active")
    assert client.get("/alerts").json() == []


def test_service_alert_resolves_when_service_returns(client):
    post_services(client, "inactive", "inactive")
    post_services(client, "active")
    assert client.get("/alerts").json()[0]["status"] == "active"
    post_services(client, "active")
    assert client.get("/alerts").json()[0]["status"] == "resolved"




PASSWORD = "correct horse battery"


def make_user(role="viewer"):
    from database import create_user

    return create_user("alice", PASSWORD, role)


def log_in(client):
    return client.post("/login", json={"username": "alice", "password": PASSWORD})


def test_dashboard_redirects_to_login_without_session(anon_client):
    response = anon_client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_login_page_is_public(anon_client):
    assert anon_client.get("/login").status_code == 200


def test_correct_login_sets_cookie_and_opens_dashboard(anon_client):
    make_user()
    response = log_in(anon_client)
    assert response.status_code == 200
    assert response.json() == {"username": "alice", "role": "viewer"}
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    page = anon_client.get("/")
    assert page.status_code == 200
    assert "Log out" in page.text


def test_wrong_password_is_rejected(anon_client):
    make_user()
    response = anon_client.post(
        "/login", json={"username": "alice", "password": "not the password"}
    )
    assert response.status_code == 401
    assert "set-cookie" not in response.headers
    assert anon_client.get("/", follow_redirects=False).status_code == 303


def test_unknown_user_is_rejected(anon_client):
    response = anon_client.post(
        "/login", json={"username": "nobody", "password": PASSWORD}
    )
    assert response.status_code == 401


def test_logout_ends_session(anon_client):
    make_user()
    log_in(anon_client)
    assert anon_client.get("/", follow_redirects=False).status_code == 200
    assert anon_client.post("/logout").status_code == 200
    assert anon_client.get("/", follow_redirects=False).status_code == 303


def test_me_requires_login(anon_client):
    assert anon_client.get("/me").status_code == 401
    make_user("admin")
    log_in(anon_client)
    assert anon_client.get("/me").json() == {"username": "alice", "role": "admin"}


def test_passwords_are_stored_hashed(anon_client):
    from database import get_connection

    make_user()
    conn = get_connection()
    stored = conn.execute("SELECT password_hash FROM users").fetchone()[0]
    conn.close()
    assert stored.startswith("scrypt$")
    assert PASSWORD not in stored


def test_duplicate_username_is_rejected(anon_client):
    import sqlite3

    make_user()
    with pytest.raises(sqlite3.IntegrityError):
        make_user()


def test_expired_session_is_rejected(anon_client):
    from database import create_session

    token = create_session(make_user(), -1)
    anon_client.cookies.set("serverops_session", token)
    assert anon_client.get("/", follow_redirects=False).status_code == 303


def test_weak_password_bad_username_and_bad_role_are_rejected(anon_client):
    from database import create_user

    with pytest.raises(ValueError):
        create_user("alice", "short", "viewer")
    with pytest.raises(ValueError):
        create_user("a b!", PASSWORD, "viewer")
    with pytest.raises(ValueError):
        create_user("alice", PASSWORD, "root")





PROTECTED = [
    "/servers",
    "/servers/serverops-lab/latest",
    "/servers/serverops-lab/history",
    "/alert-rules",
    "/alerts",
]


@pytest.mark.parametrize("path", PROTECTED)
def test_read_endpoints_require_login(anon_client, path):
    assert anon_client.get(path).status_code == 401


def test_agent_token_cannot_read_data(anon_client):
    assert anon_client.get("/servers", headers=HEADERS).status_code == 401


def test_viewer_can_read_all_endpoints(viewer_client):
    viewer_client.post("/readings", json=VALID, headers=HEADERS)
    for path in PROTECTED:
        assert viewer_client.get(path).status_code == 200, path


def test_viewer_cannot_change_alert_rules(viewer_client):
    body = {"threshold": 50, "consecutive": 2}
    response = viewer_client.put("/alert-rules/cpu_percent", json=body, headers=HEADERS)
    assert response.status_code == 403
    rules = viewer_client.get("/alert-rules").json()
    assert all(r["threshold"] == 90.0 for r in rules)


def test_agent_token_cannot_change_alert_rules(anon_client):
    body = {"threshold": 50, "consecutive": 2}
    response = anon_client.put("/alert-rules/cpu_percent", json=body, headers=HEADERS)
    assert response.status_code == 401


def test_login_session_cannot_post_readings(viewer_client):
    assert viewer_client.post("/readings", json=VALID).status_code == 401


def test_health_is_public(anon_client):
    assert anon_client.get("/health").status_code == 200


def test_expired_session_cannot_read_data(anon_client):
    from database import create_session

    token = create_session(make_user(), -1)
    anon_client.cookies.set("serverops_session", token)
    assert anon_client.get("/servers").status_code == 401





def test_token_cannot_post_for_another_server(client):
    from database import get_latest_reading

    response = client.post("/readings", json={**VALID, "server_name": "other"})
    assert response.status_code == 403
    assert get_latest_reading("other") is None


def test_revoked_token_is_rejected(client):
    from database import list_agent_tokens, revoke_agent_token

    assert client.post("/readings", json=VALID).status_code == 201
    token_id = list_agent_tokens()[0]["id"]
    assert revoke_agent_token(token_id) is True
    assert client.post("/readings", json=VALID).status_code == 401


def test_revoking_unknown_or_repeated_token_returns_false(client):
    from database import list_agent_tokens, revoke_agent_token

    assert revoke_agent_token(9999) is False
    token_id = list_agent_tokens()[0]["id"]
    assert revoke_agent_token(token_id) is True
    assert revoke_agent_token(token_id) is False


def test_agent_tokens_are_stored_hashed(client):
    from database import get_connection

    add_agent("other", "plain-text-example-token")
    conn = get_connection()
    hashes = [r[0] for r in conn.execute("SELECT token_hash FROM agent_tokens")]
    conn.close()
    assert all("plain-text-example-token" not in h for h in hashes)
    assert all(len(h) == 64 for h in hashes)


def test_generated_tokens_are_unique_and_prefixed(client):
    from database import create_agent_token

    first = create_agent_token("one")
    second = create_agent_token("two")
    assert first != second
    assert first.startswith("sop_")


def test_invalid_server_name_for_token_is_rejected(client):
    from database import create_agent_token

    with pytest.raises(ValueError):
        create_agent_token("bad name!")




def bad_login(client, times, username="alice"):
    for _ in range(times):
        response = client.post(
            "/login", json={"username": username, "password": "wrong password here"}
        )
        assert response.status_code == 401


def test_five_failures_block_even_the_correct_password(anon_client):
    make_user()
    bad_login(anon_client, 5)
    response = log_in(anon_client)
    assert response.status_code == 429
    assert response.headers["retry-after"] == "600"
    assert anon_client.get("/", follow_redirects=False).status_code == 303


def test_four_failures_do_not_block(anon_client):
    make_user()
    bad_login(anon_client, 4)
    assert log_in(anon_client).status_code == 200


def test_successful_login_clears_failure_count(anon_client):
    make_user()
    bad_login(anon_client, 4)
    assert log_in(anon_client).status_code == 200
    bad_login(anon_client, 4)
    assert log_in(anon_client).status_code == 200


def test_block_applies_only_to_that_username(anon_client):
    make_user()
    bad_login(anon_client, 5)
    response = anon_client.post(
        "/login", json={"username": "someone-else", "password": PASSWORD}
    )
    assert response.status_code == 401


def test_unknown_usernames_are_throttled_too(anon_client):
    bad_login(anon_client, 5, username="nobody")
    response = anon_client.post(
        "/login", json={"username": "nobody", "password": PASSWORD}
    )
    assert response.status_code == 429


def test_old_failures_do_not_count(anon_client):
    from datetime import datetime, timedelta, timezone

    from database import get_connection

    make_user()
    old = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    conn = get_connection()
    for _ in range(5):
        conn.execute(
            "INSERT INTO login_failures (username, attempted_at) VALUES (?, ?)",
            ("alice", old),
        )
    conn.commit()
    conn.close()
    assert log_in(anon_client).status_code == 200


def test_failed_login_is_logged_without_the_password(anon_client, caplog):
    import logging

    make_user()
    with caplog.at_level(logging.INFO, logger="serverops"):
        anon_client.post(
            "/login", json={"username": "alice", "password": "wrong password here"}
        )
    assert "login failed" in caplog.text
    assert "wrong password here" not in caplog.text


def test_rejected_agent_token_is_logged_without_the_token(anon_client, caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="serverops"):
        anon_client.post(
            "/readings", json=VALID, headers={"X-API-Key": "secret-wrong-token"}
        )
    assert "agent token rejected" in caplog.text
    assert "secret-wrong-token" not in caplog.text


@pytest.mark.parametrize("path", ["/docs", "/openapi.json", "/redoc"])
def test_api_docs_are_disabled_by_default(anon_client, path):
    assert anon_client.get(path).status_code == 404


def test_purge_removes_only_old_readings(client):
    from datetime import datetime, timedelta, timezone

    from database import get_connection, purge_old_data, save_reading

    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
    save_reading(VALID, old)
    client.post("/readings", json=VALID)
    assert purge_old_data(30) == 1
    conn = get_connection()
    count = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
    conn.close()
    assert count == 1


def test_purge_also_removes_expired_sessions(anon_client):
    from database import create_session, get_connection, purge_old_data

    create_session(make_user(), -1)
    purge_old_data(30)
    conn = get_connection()
    count = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    conn.close()
    assert count == 0


def test_retention_days_default_and_overrides(monkeypatch):
    from main import retention_days

    monkeypatch.delenv("SERVEROPS_RETENTION_DAYS", raising=False)
    assert retention_days() == 30
    monkeypatch.setenv("SERVEROPS_RETENTION_DAYS", "7")
    assert retention_days() == 7
    for bad in ("abc", "0", "-5"):
        monkeypatch.setenv("SERVEROPS_RETENTION_DAYS", bad)
        assert retention_days() == 30