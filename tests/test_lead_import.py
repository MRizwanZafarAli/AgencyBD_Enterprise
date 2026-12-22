import uuid

from fastapi.testclient import TestClient

from api import app
from security.auth import SecurityService


def test_import_adds_good_rows_reports_bad_ones_and_never_guesses():
    org = f"org_csv_{uuid.uuid4().hex[:6]}"
    tag = uuid.uuid4().hex[:6]
    c = TestClient(app)
    hdr = lambda role: {"Authorization": f"Bearer {SecurityService.create_jwt_token('u', org, role)}"}
    text = (f"\ufeffBusiness Name;Website;Email;Contact\n"
            f"Acme;https://www.acme-{tag}.com/about;jo@acme-{tag}.com;Jo Smith\n"
            f"No Site;;x@y.example;\n"
            f"Acme again;acme-{tag}.com;not-an-email;\n")
    first = c.post("/api/leads/import", json={"csv_text": text}, headers=hdr("growth_lead")).json()
    assert (first["created"], first["already_there"], first["contacts_added"]) == (1, 1, 1)
    assert [s["line"] for s in first["skipped"]] == [3, 4]
    assert c.post("/api/leads/import", json={"csv_text": text}, headers=hdr("growth_lead")).json()["created"] == 0
    assert c.post("/api/leads/import", json={"csv_text": "a,b\n1,2"}, headers=hdr("growth_lead")).status_code == 422
    assert c.post("/api/leads/import", json={"csv_text": text}, headers=hdr("auditor")).status_code == 403
