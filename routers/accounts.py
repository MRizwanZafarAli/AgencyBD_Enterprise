"""Managing named accounts, lead ownership and results per person."""

import json
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from database.db import get_db
from security import accounts, passwords
from security.auth import Principal, get_current_principal, require_permission

router = APIRouter(tags=["Accounts"])
ADMIN = require_permission("users:manage")            # held only by the super admin's "*"


class NewAccount(BaseModel):
    username: str = Field(..., max_length=32)
    name: str = Field("", max_length=80)
    role: str = Field(..., max_length=32)
    password: str = Field(..., max_length=passwords.MAX_LENGTH + 64)


class AccountChange(BaseModel):
    active: Optional[bool] = None
    password: Optional[str] = Field(None, max_length=passwords.MAX_LENGTH + 64)
    reset_second_step: bool = False


class Code(BaseModel):
    code: str = Field(..., max_length=12)


class Flag(BaseModel):
    enabled: bool


class Owner(BaseModel):
    user_id: Optional[int] = None


def _me(principal: Principal) -> int:
    if not principal.user_id.startswith(accounts.PREFIX):
        raise HTTPException(status_code=409, detail="Sign in with your own account to do this. A shared tier password belongs to no one person.")
    return int(principal.user_id[len(accounts.PREFIX):])


def _do(work):
    try:
        return work()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/api/accounts")
def list_accounts(principal: Principal = Depends(require_permission("leads:read"))):
    """Everyone sees names, so owners can be shown and chosen. Only the super admin sees sign-in details."""
    users = accounts.list_users(principal.org_id)
    if not principal.has_permission("users:manage"):
        users = [{"id": u["id"], "name": u["name"], "role": u["role"], "active": u["active"]} for u in users]
    mine = None
    if principal.user_id.startswith(accounts.PREFIX):
        row = accounts.get(principal.org_id, _me(principal))
        mine = accounts._public(row)
    return {"accounts": users, "me": mine, "tier_sign_in": accounts.tier_sign_in_enabled(principal.org_id),
            "can_manage": principal.has_permission("users:manage")}


@router.post("/api/accounts", status_code=201)
def create_account(req: NewAccount, principal: Principal = Depends(ADMIN)):
    return _do(lambda: accounts.create(principal.org_id, req.username, req.name, req.role, req.password))


@router.post("/api/accounts/tier-sign-in")
def tier_sign_in(req: Flag, principal: Principal = Depends(ADMIN)):
    _do(lambda: accounts.set_tier_sign_in(principal.org_id, req.enabled))
    return {"tier_sign_in": req.enabled}


@router.post("/api/accounts/{user_id}")
def change_account(user_id: int, req: AccountChange, principal: Principal = Depends(ADMIN)):
    if not accounts.get(principal.org_id, user_id):
        raise HTTPException(status_code=404, detail="No such account.")
    if req.active is False and principal.user_id == f"{accounts.PREFIX}{user_id}":
        raise HTTPException(status_code=409, detail="You cannot switch off your own account.")

    def work():
        if req.password is not None:
            accounts.set_password(principal.org_id, user_id, req.password)
        if req.reset_second_step:
            accounts.clear_second_step(principal.org_id, user_id)
        if req.active is not None:
            accounts.set_active(principal.org_id, user_id, req.active)
    _do(work)
    return {"ok": True}


# one's own second step: any signed-in person, the read-only tier included (the /api/auth/ prefix is allowed for it)
@router.post("/api/auth/me/second-step")
def start(principal: Principal = Depends(get_current_principal)) -> Dict[str, str]:
    return _do(lambda: accounts.start_second_step(principal.org_id, _me(principal)))


@router.post("/api/auth/me/second-step/confirm")
def confirm(req: Code, principal: Principal = Depends(get_current_principal)):
    _do(lambda: accounts.confirm_second_step(principal.org_id, _me(principal), req.code))
    return {"second_step": True}


@router.put("/api/clients/{lead_id}/owner")
def set_owner(lead_id: int, req: Owner, principal: Principal = Depends(require_permission("leads:write"))):
    """A lead has one owner so two people do not chase the same client. A sales rep may take or release only their own."""
    if principal.role == "sdr_rep":
        me = _me(principal)
        if req.user_id not in (None, me):
            raise HTTPException(status_code=403, detail="Ask a Growth lead to give this client to someone else.")
    with get_db() as db:
        row = db.execute("SELECT owner_user_id FROM leads WHERE id = ? AND org_id = ?", (lead_id, principal.org_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Client not found")
        if principal.role == "sdr_rep" and row["owner_user_id"] not in (None, _me(principal)):
            raise HTTPException(status_code=409, detail="Someone else is already working on this client.")
        if req.user_id is not None:
            user = accounts.get(principal.org_id, req.user_id)
            if not user or not user["active"]:
                raise HTTPException(status_code=404, detail="No such account.")
        db.execute("UPDATE leads SET owner_user_id = ? WHERE id = ? AND org_id = ?", (req.user_id, lead_id, principal.org_id))
        db.commit()
    return {"ok": True, "owner_user_id": req.user_id}


@router.get("/api/clients/{lead_id}/owner")
def get_owner(lead_id: int, principal: Principal = Depends(require_permission("leads:read"))):
    with get_db() as db:
        row = db.execute("""SELECT l.owner_user_id, u.display_name FROM leads l LEFT JOIN users u ON u.id = l.owner_user_id
                            WHERE l.id = ? AND l.org_id = ?""", (lead_id, principal.org_id)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Client not found")
    return {"owner_user_id": row["owner_user_id"], "owner_name": row["display_name"]}


@router.get("/api/analytics/team")
def team_results(principal: Principal = Depends(require_permission("metrics:read"))) -> Dict[str, Any]:
    """Per person: emails they sent, people who answered them, clients they own and won. Shared tier sign-ins cannot be attributed."""
    org = principal.org_id
    with get_db() as db:
        sent = db.execute("SELECT LOWER(recipient_email) AS who, payload_json, created_at FROM outreach_events WHERE org_id = ? AND event_type = 'sent'", (org,)).fetchall()
        replies = db.execute("SELECT LOWER(sender_email) AS who, received_at FROM inbox_messages WHERE org_id = ? AND category != 'out_of_office'", (org,)).fetchall()
        owned = db.execute("""SELECT owner_user_id AS id, COUNT(*) AS n, SUM(status = 'won') AS won FROM leads
                              WHERE org_id = ? AND owner_user_id IS NOT NULL GROUP BY owner_user_id""", (org,)).fetchall()
    stats = {u["id"]: {"name": u["name"], "sent": 0, "people": set(), "replied": set(), "clients": 0, "won": 0} for u in accounts.list_users(org)}
    for r in sent:
        try:
            by = json.loads(r["payload_json"] or "{}").get("by", "")
        except ValueError:
            continue
        if by.startswith(accounts.PREFIX) and (s := stats.get(int(by[len(accounts.PREFIX):]))):
            s["sent"] += 1
            s["people"].add(r["who"])
            if any(x["who"] == r["who"] and x["received_at"] >= r["created_at"] for x in replies):
                s["replied"].add(r["who"])
    for o in owned:
        if o["id"] in stats:
            stats[o["id"]].update(clients=o["n"], won=o["won"] or 0)
    return {"people": [{**s, "people": len(s["people"]), "replied": len(s["replied"])} for s in stats.values()]}
