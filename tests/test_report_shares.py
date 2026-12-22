"""A prospect link opens without signing in, expires, can be withdrawn, and only ever serves that workspace's own report."""
import pytest
from fastapi.testclient import TestClient

from api import app
from database.db import get_db, init_db
from reports.client_report import client_report
from security.auth import SecurityService


def head(role="super_admin", org="org_share"):
    return {"Authorization": f"Bearer {SecurityService.create_jwt_token('u1', org, role)}"}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    init_db()
    monkeypatch.setattr(client_report, "storage_dir", tmp_path)
    (tmp_path / "report_org_share_acme_com_1.html").write_text("<html><head></head><body>Measured: slow<!-- INTERNAL_NOTES: secret price --></body></html>")
    (tmp_path / "report_org_other_acme_com_1.html").write_text("<html><head></head><body>other</body></html>")
    return TestClient(app)


def test_share_view_expire_and_revoke(setup):
    c = setup
    made = c.post("/api/reports/share", json={"filename": "report_org_share_acme_com_1.html"}, headers=head()).json()
    assert made["reachable_by_prospects"] is False or made["url"].startswith("http")
    page = c.get(made["path"])                                   # no sign-in
    assert page.status_code == 200 and "Measured: slow" in page.text and "secret price" not in page.text
    assert page.headers["x-robots-tag"].startswith("noindex")
    token = made["path"].split("/")[-1]
    assert [s for s in c.get("/api/reports/shares", headers=head()).json()["shares"] if s["token"] == token][0]["views"] == 1
    with get_db() as db:
        db.execute("UPDATE report_shares SET expires_at = '2000-01-01' WHERE token = ?", (token,)); db.commit()
    assert c.get(made["path"]).status_code == 404
    again = c.post("/api/reports/share", json={"filename": "report_org_share_acme_com_1.html"}, headers=head()).json()
    assert c.post(f"/api/reports/shares/{again['path'].split('/')[-1]}/revoke", headers=head()).status_code == 200
    assert c.get(again["path"]).status_code == 404 and c.get("/a/guess").status_code == 404


@pytest.mark.parametrize("name", ["report_org_other_acme_com_1.html", "../api.py", "report_org_share_/../../x.html", "report_org_share_nothing.html"])
def test_only_your_own_existing_report_can_be_shared(setup, name):
    assert setup.post("/api/reports/share", json={"filename": name}, headers=head()).status_code == 404


def test_the_auditor_and_anonymous_cannot_create_links(setup):
    body = {"filename": "report_org_share_acme_com_1.html"}
    assert setup.post("/api/reports/share", json=body, headers=head("auditor")).status_code == 403
    assert setup.post("/api/reports/share", json=body).status_code == 401
