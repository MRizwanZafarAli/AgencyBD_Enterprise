import time
import uuid

import pytest
from fastapi.testclient import TestClient

from api import app
from database.db import get_db, init_db
from database.models import LeadRepository
from security import accounts, passwords
from security.auth import SecurityService

PW = "Correct-Horse-9-Battery"


@pytest.fixture
def env(monkeypatch):
    init_db()
    org = f"org_acc_{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("AGENCYBD_LOGIN_ORG", org)
    c = TestClient(app)
    admin = {"Authorization": f"Bearer {SecurityService.create_jwt_token('super_admin', org, 'super_admin')}"}

    def account(name, role, headers=None):
        r = c.post("/api/accounts", json={"username": name, "name": name.title(), "role": role, "password": PW}, headers=headers or admin)
        assert r.status_code == 201, r.text
        return r.json()["id"]

    def login(name, password=PW, code=""):
        return c.post("/api/auth/login", json={"username": name, "password": password, "code": code})

    return c, org, admin, account, login


def bearer(response):
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_sign_in_second_step_and_no_code_reuse(env):
    c, org, admin, account, login = env
    uid = account("ann", "super_admin")
    session = bearer(login("ann"))
    secret = c.post("/api/auth/me/second-step", headers=session).json()["secret"]
    now = int(time.time() // accounts.STEP)
    assert c.post("/api/auth/me/second-step/confirm", json={"code": "000000" if accounts.totp(secret, now) != "000000" else "111111"}, headers=session).status_code == 422
    assert c.post("/api/auth/me/second-step/confirm", json={"code": accounts.totp(secret, now - 1)}, headers=session).status_code == 200
    asked = login("ann")
    assert asked.status_code == 401 and asked.headers["x-second-step"] == "required"
    assert login("ann", code=accounts.totp(secret, now)).status_code == 200
    assert login("ann", code=accounts.totp(secret, now)).status_code == 401           # the same code cannot be used twice
    assert login("ann", password="wrong-password-here").status_code == 401


def test_totp_matches_the_published_rfc_value():
    assert accounts.totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 59 // 30) == "287082"


def test_switching_an_account_off_ends_its_session_at_once(env):
    c, org, admin, account, login = env
    uid = account("sam", "growth_lead")
    session = bearer(login("sam"))
    assert c.get("/api/accounts", headers=session).status_code == 200
    assert c.post("/api/accounts", json={"username": "eve", "role": "super_admin", "password": PW}, headers=session).status_code == 403
    assert c.post(f"/api/accounts/{uid}", json={"active": False}, headers=admin).status_code == 200
    assert c.get("/api/accounts", headers=session).status_code == 401 and login("sam").status_code == 401


def test_tier_passwords_can_only_be_switched_off_with_a_protected_administrator(env):
    c, org, admin, account, login = env
    passwords.set_password("super_admin", "Tier-Secret-42-Words", by="test", org=org)
    admin = {"Authorization": f"Bearer {SecurityService.create_jwt_token('super_admin', org, 'super_admin')}"}   # changing a password ends older sessions
    tier = lambda: c.post("/api/auth/login", json={"role": "super_admin", "password": "Tier-Secret-42-Words"}).status_code
    assert c.post("/api/accounts/tier-sign-in", json={"enabled": False}, headers=admin).status_code == 422
    uid = account("boss", "super_admin", admin)
    accounts.start_second_step(org, uid)
    with get_db() as db:
        db.execute("UPDATE users SET totp_enabled = 1 WHERE id = ?", (uid,)); db.commit()
    assert c.post("/api/accounts/tier-sign-in", json={"enabled": False}, headers=admin).status_code == 200
    assert tier() == 401
    accounts.clear_second_step(org, uid)                                              # the last protection is gone: nobody is locked out
    assert tier() == 200


def test_one_owner_per_client(env):
    c, org, admin, account, login = env
    a, b = account("rep1", "sdr_rep"), account("rep2", "sdr_rep")
    lead = LeadRepository.create_or_get_lead(company_name="Acme", domain=f"{org}.example", org_id=org)
    one, two = bearer(login("rep1")), bearer(login("rep2"))
    url = f"/api/clients/{lead['id']}/owner"
    assert c.put(url, json={"user_id": a}, headers=one).status_code == 200
    assert c.put(url, json={"user_id": b}, headers=two).status_code == 409
    assert c.put(url, json={"user_id": b}, headers=one).status_code == 403
    assert c.get(url, headers=two).json() == {"owner_user_id": a, "owner_name": "Rep1"}
    assert c.put(url, json={"user_id": b}, headers=admin).status_code == 200


def test_the_read_only_tier_can_turn_on_its_own_second_step_but_change_nothing_else(env):
    c, org, admin, account, login = env
    account("aud", "auditor")
    session = bearer(login("aud"))
    assert c.post("/api/auth/me/second-step", headers=session).status_code == 200
    assert c.put("/api/clients/1/owner", json={"user_id": None}, headers=session).status_code == 403
    assert c.get("/api/auth/me", headers=session).json()["name"] == "Aud"
