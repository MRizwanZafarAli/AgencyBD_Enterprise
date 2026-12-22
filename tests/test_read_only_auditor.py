"""The Auditor can look at everything they are allowed to and change nothing."""

import re

from fastapi.testclient import TestClient

from api import app
from database.db import init_db
from engines.interactive_browser_session import get_browser_session
from security.auth import SecurityService

# Routes that are open to anyone or prove who is calling some other way.
PUBLIC = ("/api/auth/", "/api/webhooks", "/api/alerts/webhooks", "/p/", "/api/compliance/unsubscribe",
          "/api/integrations/crm/hubspot",
          "/api/search/parse")  # search only reads


def test_auditor_is_refused_on_every_write_route():
    """Walks the whole route list, so a new write route is covered the day it is added."""
    init_db()
    client = TestClient(app, raise_server_exceptions=False)
    headers = {"Authorization": f"Bearer {SecurityService.create_jwt_token('aud', 'org_default', 'auditor')}"}
    let_through = []
    for path, operations in app.openapi()["paths"].items():
        for method in operations:
            if method not in ("post", "put", "patch", "delete") or path.startswith(PUBLIC):
                continue
            url = re.sub(r"\{[^}]*id\}", "1", path)
            url = re.sub(r"\{[^}]*\}", "x", url)
            status = client.request(method.upper(), url, headers=headers, json={}).status_code
            if status not in (401, 403):
                let_through.append(f"{status} {method.upper()} {path}")
    assert let_through == []


def test_browser_sessions_are_private_to_a_workspace_and_safe_as_folder_names():
    mine = get_browser_session("../../etc", "org_a")
    assert mine is not get_browser_session("../../etc", "org_b")
    assert mine is get_browser_session("../../etc", "org_a")
    assert re.fullmatch(r"[0-9a-f]{32}", mine.session_id)
