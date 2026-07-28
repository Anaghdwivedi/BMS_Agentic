"""
tests/test_auth.py
==================
Tests for Phase 8: JWT authentication + RBAC.

All tests run with BMS_API_KEY="" (open-access mode) set in conftest.py,
meaning unauthenticated requests hit open-access (admin) by default.
These tests switch between using a real JWT and testing role enforcement.
"""
import os
import uuid as _uuid
import pytest
from fastapi.testclient import TestClient

# Unique suffix so usernames never clash when the DB persists across runs.
_RUN = _uuid.uuid4().hex[:8]


# ── Helpers ───────────────────────────────────────────────────────────────────

def _login(client: TestClient, username: str, password: str) -> str | None:
    """Return Bearer token or None on failure."""
    resp = client.post("/auth/login", json={"username": username, "password": password})
    if resp.status_code == 200:
        return resp.json()["access_token"]
    return None


def _auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ── /auth/login ───────────────────────────────────────────────────────────────

class TestLogin:
    def test_login_valid_default_admin(self, client: TestClient):
        resp = client.post("/auth/login", json={"username": "admin", "password": "admin1234"})
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert data["token_type"] == "bearer"
        assert data["username"] == "admin"
        assert data["role"] == "admin"

    def test_login_wrong_password(self, client: TestClient):
        resp = client.post("/auth/login", json={"username": "admin", "password": "wrongpass"})
        assert resp.status_code == 401

    def test_login_unknown_user(self, client: TestClient):
        resp = client.post("/auth/login", json={"username": "nobody", "password": "anything"})
        assert resp.status_code == 401

    def test_login_empty_credentials(self, client: TestClient):
        resp = client.post("/auth/login", json={"username": "", "password": ""})
        assert resp.status_code in (401, 422)

    def test_login_missing_body(self, client: TestClient):
        resp = client.post("/auth/login")
        assert resp.status_code == 422


# ── /auth/me ──────────────────────────────────────────────────────────────────

class TestMe:
    def test_me_with_valid_jwt(self, client: TestClient):
        token = _login(client, "admin", "admin1234")
        assert token is not None
        resp = client.get("/auth/me", headers=_auth_header(token))
        assert resp.status_code == 200
        data = resp.json()
        assert data["username"] == "admin"
        assert data["role"] == "admin"
        assert "hashed_password" not in data

    def test_me_without_token_open_mode(self, client: TestClient):
        # BMS_API_KEY="" -> open-access anon admin
        resp = client.get("/auth/me")
        assert resp.status_code == 200
        assert resp.json()["username"] == "anonymous"

    def test_me_invalid_token(self, client: TestClient):
        resp = client.get("/auth/me", headers={"Authorization": "Bearer invalid.token.here"})
        # In open-access mode, bad token falls through to anon — still 200
        # but in production (BMS_API_KEY set) it would be 401
        assert resp.status_code in (200, 401)


# ── /auth/users (admin CRUD) ──────────────────────────────────────────────────

class TestUserManagement:
    @pytest.fixture(autouse=True)
    def admin_token(self, client: TestClient):
        token = _login(client, "admin", "admin1234")
        assert token is not None, "Default admin login must succeed"
        self._token = token
        return token

    def test_list_users_as_admin(self, client: TestClient):
        resp = client.get("/auth/users", headers=_auth_header(self._token))
        assert resp.status_code == 200
        users = resp.json()["users"]
        assert isinstance(users, list)
        assert any(u["username"] == "admin" for u in users)

    def test_create_viewer_user(self, client: TestClient):
        uname = f"testviewer_{_RUN}"
        resp = client.post(
            "/auth/users",
            json={"username": uname, "password": "pass1234", "role": "viewer"},
            headers=_auth_header(self._token),
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["username"] == uname
        assert data["role"] == "viewer"
        assert "user_id" in data

    def test_create_duplicate_user_fails(self, client: TestClient):
        uname = f"dupuser_{_RUN}"
        # First creation
        client.post(
            "/auth/users",
            json={"username": uname, "password": "pass1234", "role": "viewer"},
            headers=_auth_header(self._token),
        )
        # Second creation with same username must 409
        resp = client.post(
            "/auth/users",
            json={"username": uname, "password": "pass1234", "role": "viewer"},
            headers=_auth_header(self._token),
        )
        assert resp.status_code == 409

    def test_create_user_invalid_role(self, client: TestClient):
        resp = client.post(
            "/auth/users",
            json={"username": "badrole", "password": "pass1234", "role": "superuser"},
            headers=_auth_header(self._token),
        )
        assert resp.status_code == 400

    def test_change_user_role(self, client: TestClient):
        create_resp = client.post(
            "/auth/users",
            json={"username": f"roletest_{_RUN}", "password": "pass1234", "role": "viewer"},
            headers=_auth_header(self._token),
        )
        assert create_resp.status_code == 201
        user_id = create_resp.json()["user_id"]

        patch_resp = client.patch(
            f"/auth/users/{user_id}/role",
            json={"role": "analyst"},
            headers=_auth_header(self._token),
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["role"] == "analyst"

    def test_deactivate_user(self, client: TestClient):
        create_resp = client.post(
            "/auth/users",
            json={"username": f"deactivatetest_{_RUN}", "password": "pass1234", "role": "viewer"},
            headers=_auth_header(self._token),
        )
        assert create_resp.status_code == 201
        user_id = create_resp.json()["user_id"]

        deact_resp = client.patch(
            f"/auth/users/{user_id}/deactivate",
            headers=_auth_header(self._token),
        )
        assert deact_resp.status_code == 200
        assert deact_resp.json()["is_active"] is False

    def test_cannot_deactivate_self(self, client: TestClient):
        # Get own user_id
        me = client.get("/auth/me", headers=_auth_header(self._token)).json()
        user_id = me["id"]
        resp = client.patch(
            f"/auth/users/{user_id}/deactivate",
            headers=_auth_header(self._token),
        )
        assert resp.status_code == 400

    def test_deactivate_nonexistent_user(self, client: TestClient):
        resp = client.patch(
            "/auth/users/nonexistent-id-xyz/deactivate",
            headers=_auth_header(self._token),
        )
        assert resp.status_code == 404

    def test_change_role_invalid(self, client: TestClient):
        me = client.get("/auth/me", headers=_auth_header(self._token)).json()
        resp = client.patch(
            f"/auth/users/{me['id']}/role",
            json={"role": "god"},
            headers=_auth_header(self._token),
        )
        assert resp.status_code == 400


# ── Role enforcement on pipeline endpoints ────────────────────────────────────

class TestRoleEnforcement:
    """
    These tests create users with insufficient roles and verify 403 is returned.
    In open-access mode (BMS_API_KEY=""), unauthenticated = anon admin, so we
    explicitly pass a JWT for a limited-role user to test enforcement.
    """

    @pytest.fixture(autouse=True)
    def setup_users(self, client: TestClient):
        admin_token = _login(client, "admin", "admin1234")
        assert admin_token is not None

        # Create a viewer user
        vname = f"rl_viewer_{_RUN}"
        rname = f"rl_reviewer_{_RUN}"
        client.post(
            "/auth/users",
            json={"username": vname, "password": "viewer1234", "role": "viewer"},
            headers=_auth_header(admin_token),
        )
        # Create a reviewer user
        client.post(
            "/auth/users",
            json={"username": rname, "password": "reviewer1234", "role": "reviewer"},
            headers=_auth_header(admin_token),
        )

        self._viewer_token   = _login(client, vname, "viewer1234")
        self._reviewer_token = _login(client, rname, "reviewer1234")
        self._admin_token    = admin_token

    def test_viewer_cannot_run_pipeline(self, client: TestClient):
        payload = {"tender": "Test tender document with sufficient length for validation.", "vendor_id": "v1"}
        resp = client.post(
            "/run-pipeline",
            json=payload,
            headers=_auth_header(self._viewer_token),
        )
        assert resp.status_code == 403

    def test_viewer_cannot_upload_transcript(self, client: TestClient):
        resp = client.post(
            "/upload-transcript",
            files={"file": ("test.txt", b"hello", "text/plain")},
            headers=_auth_header(self._viewer_token),
        )
        assert resp.status_code == 403

    def test_reviewer_can_approve_hitl(self, client: TestClient):
        # approve a nonexistent task — should 404, NOT 403
        resp = client.post(
            "/hitl/fake-task-id/approve",
            json={"comment": "looks good"},
            headers=_auth_header(self._reviewer_token),
        )
        assert resp.status_code == 404  # auth passed, task not found

    def test_viewer_cannot_approve_hitl(self, client: TestClient):
        resp = client.post(
            "/hitl/fake-task-id/approve",
            json={"comment": "looks good"},
            headers=_auth_header(self._viewer_token),
        )
        assert resp.status_code == 403

    def test_viewer_cannot_reject_hitl(self, client: TestClient):
        resp = client.post(
            "/hitl/fake-task-id/reject",
            json={"comment": "nope"},
            headers=_auth_header(self._viewer_token),
        )
        assert resp.status_code == 403

    def test_analyst_can_run_pipeline(self, client: TestClient):
        # Create analyst user
        admin_token = self._admin_token
        aname = f"rl_analyst_{_RUN}"
        client.post(
            "/auth/users",
            json={"username": aname, "password": "analyst1234", "role": "analyst"},
            headers=_auth_header(admin_token),
        )
        analyst_token = _login(client, aname, "analyst1234")
        assert analyst_token is not None

        payload = {"tender": "Test tender document with sufficient length for validation.", "vendor_id": "v1"}
        resp = client.post(
            "/run-pipeline",
            json=payload,
            headers=_auth_header(analyst_token),
        )
        assert resp.status_code == 200  # queued successfully

    def test_admin_can_create_user(self, client: TestClient):
        resp = client.post(
            "/auth/users",
            json={"username": f"newbytest_{_RUN}", "password": "pass1234", "role": "viewer"},
            headers=_auth_header(self._admin_token),
        )
        assert resp.status_code == 201

    def test_viewer_cannot_list_users(self, client: TestClient):
        resp = client.get("/auth/users", headers=_auth_header(self._viewer_token))
        assert resp.status_code == 403
