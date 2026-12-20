"""Comprehensive test suite covering SCAR IG PANEL backend, security, and task engines."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from app import create_app
from config import TestConfig
from database import dispose_db
from integrations.base import ErrorCategory, IntegrationResult
from logging_system.event_bus import event_bus
from security.crypto import CredentialCipher, CryptoError
from security.redaction import redact_text
from security.validators import validate_thread_id


def _make_auth_client(app):
    client = app.test_client()
    # Fetch CSRF token
    r = client.get("/api/auth/csrf")
    token = r.get_json()["csrf_token"]
    headers = {"X-CSRF-Token": token}
    # Setup admin
    resp = client.post(
        "/api/auth/setup",
        json={"username": "scaradmin", "password": "StrongPassword!123", "confirm_password": "StrongPassword!123"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.get_json()
    new_token = resp.get_json()["csrf_token"]
    return client, {"X-CSRF-Token": new_token}


@pytest.fixture()
def app_ctx(tmp_path: Path):
    db_file = tmp_path / "test_panel.db"

    class LocalTestConfig(TestConfig):
        DATABASE_URL = f"sqlite:///{db_file.as_posix()}"

    app = create_app(LocalTestConfig)
    yield app, LocalTestConfig
    app.extensions["task_manager"].shutdown(timeout=2.0)
    dispose_db()


def test_health_and_pages_redirect(app_ctx):
    app, _ = app_ctx
    client = app.test_client()
    r = client.get("/health")
    assert r.status_code == 200
    body = r.get_json()
    assert body["status"] == "ok"
    assert body["app"] == "SCAR IG PANEL"
    assert body["db_backend"] == "sqlite"

    # Unauthenticated root redirects to /setup before admin creation
    root = client.get("/", follow_redirects=False)
    assert root.status_code == 302
    assert "/setup" in root.headers["Location"]


def test_csrf_protection_and_auth_flow(app_ctx):
    app, _ = app_ctx
    client = app.test_client()

    # Missing CSRF rejected
    r = client.post("/api/auth/setup", json={"username": "admin1", "password": "StrongPassword!1"})
    assert r.status_code == 403
    assert r.get_json()["code"] == "CSRF_INVALID"

    # Setup & login work cleanly
    client, headers = _make_auth_client(app)
    dash = client.get("/dashboard")
    assert dash.status_code == 200
    assert b"SCAR IG PANEL" in dash.data

    # Logout and re-login
    out = client.post("/api/auth/logout", headers=headers)
    assert out.status_code == 200
    new_csrf = out.get_json()["csrf_token"]

    denied = client.get("/api/accounts")
    assert denied.status_code == 401

    bad = client.post(
        "/api/auth/login",
        json={"username": "scaradmin", "password": "wrongpassword"},
        headers={"X-CSRF-Token": new_csrf},
    )
    assert bad.status_code == 401

    good = client.post(
        "/api/auth/login",
        json={"username": "scaradmin", "password": "StrongPassword!123"},
        headers={"X-CSRF-Token": new_csrf},
    )
    assert good.status_code == 200


def test_encryption_and_redaction():
    cipher = CredentialCipher("any-production-passphrase-for-render")
    secret = {"session_id": "123456789%3AabcdefSecret%3A12", "password": "SuperSecretPassword!"}
    enc = cipher.encrypt_dict(secret)
    assert "SuperSecretPassword" not in enc
    assert "123456789" not in enc
    assert cipher.decrypt_dict(enc) == secret

    other = CredentialCipher("different-key")
    with pytest.raises(CryptoError):
        other.decrypt_dict(enc)

    scrubbed = redact_text(
        "sessionid=987654321%3AsecretValue%3A28; access_token=EAA1234567890abcdefghijklmno; password=MyPassword123"
    )
    assert "secretValue" not in scrubbed
    assert "EAA1234567890" not in scrubbed
    assert "MyPassword123" not in scrubbed


def test_account_creation_isolation_and_no_secret_exposure(app_ctx):
    app, _ = app_ctx
    client, headers = _make_auth_client(app)

    r1 = client.post(
        "/api/accounts",
        json={
            "username": "@alpha_store",
            "display_name": "Alpha",
            "connection_method": "graph_api",
            "integration_type": "meta_graph",
            "access_token": "EAA_SUPER_SECRET_TOKEN_ALPHA_999999",
            "verify_now": False,
        },
        headers=headers,
    )
    assert r1.status_code == 201, r1.get_json()
    acc1 = r1.get_json()["account"]
    assert acc1["username"] == "alpha_store"
    assert "EAA_SUPER_SECRET_TOKEN_ALPHA_999999" not in str(acc1)
    assert "encrypted_credentials" not in acc1

    r2 = client.post(
        "/api/accounts",
        json={
            "username": "beta_store",
            "connection_method": "session_id",
            "integration_type": "instagrapi",
            "session_id": "55555555%3ASecretBetaSession%3A17",
            "verify_now": False,
        },
        headers=headers,
    )
    assert r2.status_code == 201
    acc2 = r2.get_json()["account"]
    assert "SecretBetaSession" not in str(acc2)

    # Duplicate account rejected
    dup = client.post(
        "/api/accounts",
        json={
            "username": "alpha_store",
            "connection_method": "graph_api",
            "access_token": "EAA_ANOTHER_TOKEN_123456789",
        },
        headers=headers,
    )
    assert dup.status_code == 400

    # Update account 1 settings independently
    upd = client.put(
        f"/api/accounts/{acc1['id']}/settings",
        json={
            "message_text": "Hello from Alpha",
            "message_delay_sec": 7.5,
            "rename_delay_sec": 18.0,
            "custom_group_name": "Alpha VIP",
            "cooldown_after_messages": 5,
            "cooldown_duration_sec": 120,
            "max_requests_per_minute": 8,
            "schedule_enabled": True,
            "schedule_start_time": "09:00",
            "schedule_end_time": "17:00",
        },
        headers=headers,
    )
    assert upd.status_code == 200
    assert upd.get_json()["settings"]["message_text"] == "Hello from Alpha"

    # Account 2 must remain completely untouched
    b = client.get(f"/api/accounts/{acc2['id']}").get_json()["account"]["settings"]
    assert b["message_text"] == ""
    assert b["custom_group_name"] == ""
    assert b["message_delay_sec"] != 7.5
    assert b["rename_delay_sec"] != 18.0

    # Console logs never expose credentials
    logs = client.get("/api/console/logs?limit=100").get_json()["logs"]
    joined = str(logs)
    assert "EAA_SUPER_SECRET_TOKEN_ALPHA_999999" not in joined
    assert "SecretBetaSession" not in joined


def test_session_validation_and_error_classification(app_ctx):
    app, _ = app_ctx
    client, headers = _make_auth_client(app)

    acc = client.post(
        "/api/accounts",
        json={
            "username": "graph_acct",
            "connection_method": "graph_api",
            "access_token": "EAA_VALID_FORMAT_TOKEN_123456",
            "verify_now": False,
        },
        headers=headers,
    ).get_json()["account"]

    # Expired token (HTTP 401)
    adapter = app.extensions["integration_registry"].get("meta_graph")
    with patch.object(
        adapter,
        "validate_session",
        return_value=IntegrationResult(
            ok=False,
            error_category=ErrorCategory.AUTH_EXPIRED,
            error_message="Token expired",
            http_status=401,
            should_stop_task=True,
            reconnect_instructions="Generate a new token.",
        ),
    ):
        v = client.post(f"/api/accounts/{acc['id']}/verify", headers=headers)
        assert v.status_code == 400
        body = v.get_json()
        assert body["account"]["connection_status"] == "expired"
        assert "Generate a new token" in body["account"]["reconnect_instructions"]

    # Valid verification updates status to connected
    with patch.object(
        adapter,
        "validate_session",
        return_value=IntegrationResult(
            ok=True,
            data={"ig_user_id": "17841400001234", "username": "graph_acct", "display_name": "Graph Brand", "account_type": "BUSINESS"},
            http_status=200,
        ),
    ):
        v2 = client.post(f"/api/accounts/{acc['id']}/verify", headers=headers)
        assert v2.status_code == 200
        assert v2.get_json()["account"]["connection_status"] == "connected"
        assert v2.get_json()["account"]["session_status"] == "active"


def test_group_validation_manual_and_defensive_gc_fetch(app_ctx):
    app, _ = app_ctx
    client, headers = _make_auth_client(app)

    assert validate_thread_id("3402823668417103001")[0] is True
    assert validate_thread_id("t_1029384756")[0] is True
    assert validate_thread_id("bad id with space")[0] is False
    assert validate_thread_id("12345")[0] is False
    assert validate_thread_id("")[0] is False

    acc = client.post(
        "/api/accounts",
        json={
            "username": "grp_acct",
            "connection_method": "graph_api",
            "access_token": "EAA_GROUP_TEST_TOKEN_123456",
            "verify_now": False,
        },
        headers=headers,
    ).get_json()["account"]

    # Manual bulk add with 1 valid, 1 invalid, 1 duplicate
    manual = client.post(
        f"/api/accounts/{acc['id']}/groups/manual",
        json={
            "groups": [
                {"thread_id": "3402823668417103001", "name": "Ops Room"},
                {"thread_id": "3402823668417103001", "name": "Duplicate"},
                {"thread_id": "not valid!", "name": "Bad"},
            ]
        },
        headers=headers,
    )
    assert manual.status_code == 201
    mbody = manual.get_json()
    assert len(mbody["added"]) == 1
    assert len(mbody["skipped"]) == 1
    assert len(mbody["invalid"]) == 1

    # Defensive GC FETCH with mixed/malformed API payload items
    adapter = app.extensions["integration_registry"].get("meta_graph")
    with patch.object(
        adapter,
        "fetch_groups",
        return_value=IntegrationResult(
            ok=True,
            http_status=200,
            data=[
                {"thread_id": "t_900000001", "name": "VIP Launch", "member_count": 12, "is_group": True},
                {"id": "t_900000002"},  # Missing name & member_count
                None,
                "invalid_string_item",
                {"thread_id": "bad id!"},
            ],
        ),
    ):
        fetched = client.post(f"/api/accounts/{acc['id']}/groups/fetch", headers=headers)
        assert fetched.status_code == 200
        fbody = fetched.get_json()
        assert fbody["new_count"] == 2
        assert fbody["skipped_invalid"] == 3

    # Search filter
    filtered = client.get(f"/api/accounts/{acc['id']}/groups?search=vip").get_json()["groups"]
    assert len(filtered) == 1
    assert filtered[0]["thread_id"] == "t_900000001"

    # Separate messaging & rename selection
    all_groups = client.get(f"/api/accounts/{acc['id']}/groups").get_json()["groups"]
    vip = next(g for g in all_groups if g["thread_id"] == "t_900000001")
    other = next(g for g in all_groups if g["thread_id"] == "t_900000002")

    s_msg = client.put(
        f"/api/accounts/{acc['id']}/groups/selection",
        json={"purpose": "messaging", "selected_group_ids": [vip["id"]]},
        headers=headers,
    )
    assert s_msg.status_code == 200 and s_msg.get_json()["selected_count"] == 1

    s_ren = client.put(
        f"/api/accounts/{acc['id']}/groups/selection",
        json={"purpose": "rename", "selected_group_ids": [other["id"]]},
        headers=headers,
    )
    assert s_ren.status_code == 200 and s_ren.get_json()["selected_count"] == 1

    refreshed = client.get(f"/api/accounts/{acc['id']}/groups").get_json()["groups"]
    vip_after = next(g for g in refreshed if g["id"] == vip["id"])
    other_after = next(g for g in refreshed if g["id"] == other["id"])
    assert vip_after["selected_for_messaging"] is True
    assert vip_after["selected_for_rename"] is False
    assert other_after["selected_for_messaging"] is False
    assert other_after["selected_for_rename"] is True


def test_task_execution_duplicate_prevention_stop_and_no_retry_on_auth_error(app_ctx):
    app, _ = app_ctx
    client, headers = _make_auth_client(app)

    acc = client.post(
        "/api/accounts",
        json={
            "username": "task_acct",
            "connection_method": "graph_api",
            "access_token": "EAA_TASK_TEST_TOKEN_12345678",
            "verify_now": False,
        },
        headers=headers,
    ).get_json()["account"]

    # Configure target group & settings
    client.post(
        f"/api/accounts/{acc['id']}/groups/manual",
        json={"thread_id": "3402823668417103099", "name": "Test Group"},
        headers=headers,
    )
    client.put(
        f"/api/accounts/{acc['id']}/settings",
        json={
            "message_text": "Ping",
            "single_group_thread_id": "3402823668417103099",
            "message_delay_sec": 0.2,
            "message_repeat_count": 3,
            "custom_group_name": "New Title",
            "rename_delay_sec": 0.1,
            "max_requests_per_minute": 60,
        },
        headers=headers,
    )

    adapter = app.extensions["integration_registry"].get("meta_graph")
    tm = app.extensions["task_manager"]

    # 1) Rename on official Graph API must halt immediately with NOT_SUPPORTED (no retry)
    ren = client.post(
        "/api/tasks/start",
        json={"account_id": acc["id"], "task_type": "rename_single"},
        headers=headers,
    )
    assert ren.status_code == 201
    ren_id = ren.get_json()["task"]["id"]
    tm.wait_for_task(ren_id, timeout=3.0)
    ren_done = client.get(f"/api/tasks/{ren_id}").get_json()["task"]
    assert ren_done["status"] == "failed"
    assert ren_done["error_category"] == "not_supported"
    assert ren_done["failure_count"] == 1

    # 2) Messaging stops immediately on AUTH_EXPIRED without retrying remaining cycles
    call_count = {"n": 0}

    def fake_auth_fail(_creds, _method, _tid, _text):
        call_count["n"] += 1
        return IntegrationResult(
            ok=False,
            error_category=ErrorCategory.AUTH_EXPIRED,
            error_message="Token revoked",
            http_status=401,
            should_stop_task=True,
        )

    with patch.object(adapter, "send_message", side_effect=fake_auth_fail):
        t = client.post(
            "/api/tasks/start",
            json={"account_id": acc["id"], "task_type": "message_single"},
            headers=headers,
        )
        assert t.status_code == 201
        tid = t.get_json()["task"]["id"]
        tm.wait_for_task(tid, timeout=3.0)
        done = client.get(f"/api/tasks/{tid}").get_json()["task"]
        assert done["status"] == "failed"
        assert call_count["n"] == 1  # Zero silent retries!
        assert done["failure_count"] == 1

    # Account status should automatically reflect expired session
    refreshed_acc = client.get(f"/api/accounts/{acc['id']}").get_json()["account"]
    assert refreshed_acc["connection_status"] == "expired"

    # 3) Duplicate prevention & clean stop during slow task
    started_ev = threading.Event()

    def slow_send(_creds, _method, _tid, _text):
        started_ev.set()
        return IntegrationResult(ok=True, data={"message_id": "m_1"}, http_status=200)

    with patch.object(adapter, "send_message", side_effect=slow_send):
        t1 = client.post(
            "/api/tasks/start",
            json={
                "account_id": acc["id"],
                "task_type": "message_single",
                "overrides": {"delay_sec": 5, "repeat_count": 5},
            },
            headers=headers,
        )
        assert t1.status_code == 201
        t1_id = t1.get_json()["task"]["id"]
        assert started_ev.wait(timeout=2.0)

        # Duplicate task must be blocked
        dup = client.post(
            "/api/tasks/start",
            json={"account_id": acc["id"], "task_type": "message_multi"},
            headers=headers,
        )
        assert dup.status_code == 400
        assert "already active" in dup.get_json()["error"].lower()

        stop_resp = client.post(f"/api/tasks/{t1_id}/stop", headers=headers)
        assert stop_resp.status_code == 200
        tm.wait_for_task(t1_id, timeout=3.0)
        final = client.get(f"/api/tasks/{t1_id}").get_json()["task"]
        assert final["status"] == "stopped"
        assert final["success_count"] >= 1


def test_integrations_status_console_clear_and_db_persistence(tmp_path: Path):
    db_file = tmp_path / "persist.db"

    class PersistConfig(TestConfig):
        DATABASE_URL = f"sqlite:///{db_file.as_posix()}"

    app1 = create_app(PersistConfig)
    client1, headers1 = _make_auth_client(app1)
    client1.post(
        "/api/accounts",
        json={
            "username": "persist_user",
            "connection_method": "graph_api",
            "access_token": "EAA_PERSIST_TOKEN_1234567890",
            "verify_now": False,
        },
        headers=headers1,
    )
    ints = client1.get("/api/integrations/status").get_json()["integrations"]
    ids = {i["id"] for i in ints}
    assert {"meta_graph", "instagrapi", "websocket", "graphql", "mobile_api", "playwright"}.issubset(ids)

    event_bus.emit("Sensitive check sessionid=123456%3Ahiddensecret%3A11", level="info", account_username="persist_user")
    logs = client1.get("/api/console/logs").get_json()["logs"]
    assert all("hiddensecret" not in row["message"] for row in logs)

    cleared = client1.post("/api/console/clear", headers=headers1)
    assert cleared.status_code == 200
    assert client1.get("/api/console/logs").get_json()["logs"] == []
    dispose_db()

    # Re-create app pointing at same SQLite DB -> account must persist
    app2 = create_app(PersistConfig)
    client2 = app2.test_client()
    csrf2 = client2.get("/api/auth/csrf").get_json()["csrf_token"]
    login = client2.post(
        "/api/auth/login",
        json={"username": "scaradmin", "password": "StrongPassword!123"},
        headers={"X-CSRF-Token": csrf2},
    )
    assert login.status_code == 200
    accounts = client2.get("/api/accounts").get_json()["accounts"]
    assert len(accounts) == 1
    assert accounts[0]["username"] == "persist_user"
    dispose_db()
