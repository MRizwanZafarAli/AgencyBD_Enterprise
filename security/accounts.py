"""Named accounts with an optional second sign-in step (TOTP, RFC 6238: any authenticator app). Sits beside the shared tier passwords."""

import base64
import hashlib
import hmac
import re
import secrets
import struct
import time
import urllib.parse
from typing import Any, Dict, List, Optional

from database.db import get_db
from security import passwords
from security.auth import ROLE_PERMISSIONS
from security.crypto import decrypt_secret, encrypt_secret

PREFIX = "user:"
USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
STEP, DIGITS = 30, 6


def totp(secret_b32: str, step_number: int) -> str:
    key = base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8))
    mac = hmac.new(key, struct.pack(">Q", step_number), hashlib.sha1).digest()
    at = mac[-1] & 0x0F
    return str((struct.unpack(">I", mac[at:at + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITS).zfill(DIGITS)


def _matching_step(secret_b32: str, code: str, after: int, now: Optional[float] = None) -> Optional[int]:
    """The time step a code belongs to (one either side, for clock drift), never one already used."""
    current = int((now or time.time()) // STEP)
    for s in (current - 1, current, current + 1):
        if s > after and hmac.compare_digest(totp(secret_b32, s), code):
            return s
    return None


def _public(row) -> Dict[str, Any]:
    return {"id": row["id"], "username": row["username"], "name": row["display_name"], "role": row["role"], "active": bool(row["active"]),
            "second_step": bool(row["totp_enabled"]), "created_at": row["created_at"], "last_sign_in_at": row["last_sign_in_at"]}


def get(org: str, user_id: int):
    with get_db() as db:
        return db.execute("SELECT * FROM users WHERE id = ? AND org_id = ?", (user_id, org)).fetchone()


def display_name(org: str, subject: str) -> str:
    """The person's name for a named account; the sign-in id otherwise."""
    if subject.startswith(PREFIX):
        row = get(org, int(subject[len(PREFIX):]))
        if row:
            return row["display_name"]
    return subject


def list_users(org: str) -> List[Dict[str, Any]]:
    with get_db() as db:
        return [_public(r) for r in db.execute("SELECT * FROM users WHERE org_id = ? ORDER BY active DESC, username", (org,))]


def create(org: str, username: str, name: str, role: str, password: str) -> Dict[str, Any]:
    username = username.strip().lower()
    if not USERNAME.match(username):
        raise ValueError("Use 3 to 32 letters, numbers, dots, dashes or underscores for the username.")
    if role not in ROLE_PERMISSIONS:
        raise ValueError("Unknown tier.")
    passwords.check_policy(password, role)
    salt = secrets.token_hex(16)
    with get_db() as db:
        if db.execute("SELECT 1 FROM users WHERE org_id = ? AND username = ?", (org, username)).fetchone():
            raise ValueError("That username is taken.")
        cur = db.execute("""INSERT INTO users (org_id, username, display_name, role, password_hash, salt, iterations, password_changed_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                         (org, username, name.strip() or username, role, passwords._hash(password, salt, passwords._iterations()), salt,
                          passwords._iterations(), time.time()))
        db.commit()
    return _public(get(org, cur.lastrowid))


def set_password(org: str, user_id: int, password: str) -> None:
    row = get(org, user_id)
    if not row:
        raise LookupError("No such account.")
    passwords.check_policy(password, row["role"])
    salt = secrets.token_hex(16)
    with get_db() as db:
        db.execute("UPDATE users SET password_hash = ?, salt = ?, iterations = ?, password_changed_at = ? WHERE id = ?",
                   (passwords._hash(password, salt, passwords._iterations()), salt, passwords._iterations(), time.time(), user_id))
        db.commit()


def check_password(row, password: str) -> bool:
    if row is None:                                   # same work for an unknown name, so it cannot be told apart by timing
        passwords._hash(password, "0" * 32, passwords._iterations())
        return False
    return hmac.compare_digest(passwords._hash(password, row["salt"], row["iterations"]), row["password_hash"])


def authenticate(org: str, username: str, password: str, code: str) -> str:
    """'ok:<id>', 'need_code' or 'no'."""
    with get_db() as db:
        row = db.execute("SELECT * FROM users WHERE org_id = ? AND username = ? AND active = 1", (org, username.strip().lower())).fetchone()
    if not check_password(row, password):
        return "no"
    step = row["totp_last_step"]
    if row["totp_enabled"]:
        if not code:
            return "need_code"
        step = _matching_step(decrypt_secret(row["totp_secret_enc"]), code.strip().replace(" ", ""), row["totp_last_step"])
        if step is None:
            return "no"
    with get_db() as db:
        db.execute("UPDATE users SET totp_last_step = ?, last_sign_in_at = CURRENT_TIMESTAMP WHERE id = ?", (step, row["id"]))
        db.commit()
    return f"ok:{row['id']}"


def session_is_current(org: str, subject: str, role: str, issued_at: float) -> bool:
    """A session ends at once when the account is switched off, changes tier, or gets a new password."""
    row = get(org, int(subject[len(PREFIX):]))
    return bool(row and row["active"] and row["role"] == role and issued_at >= row["password_changed_at"])


def start_second_step(org: str, user_id: int) -> Dict[str, str]:
    row = get(org, user_id)
    if row["totp_enabled"]:
        raise ValueError("The second step is already on.")
    secret = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    with get_db() as db:
        db.execute("UPDATE users SET totp_secret_enc = ? WHERE id = ?", (encrypt_secret(secret), user_id))
        db.commit()
    label = urllib.parse.quote(f"AgencyBD:{row['username']}")
    return {"secret": secret, "uri": f"otpauth://totp/{label}?secret={secret}&issuer=AgencyBD&digits={DIGITS}&period={STEP}"}


def confirm_second_step(org: str, user_id: int, code: str) -> None:
    row = get(org, user_id)
    step = row["totp_secret_enc"] and _matching_step(decrypt_secret(row["totp_secret_enc"]), code.strip(), row["totp_last_step"])
    if not step:
        raise ValueError("That code is not right. Check the time on your phone and try the next one.")
    with get_db() as db:
        db.execute("UPDATE users SET totp_enabled = 1, totp_last_step = ? WHERE id = ?", (step, user_id))
        db.commit()


def clear_second_step(org: str, user_id: int) -> None:
    with get_db() as db:
        db.execute("UPDATE users SET totp_enabled = 0, totp_secret_enc = NULL, totp_last_step = 0 WHERE id = ? AND org_id = ?", (user_id, org))
        db.commit()


def _protected_admins(db, org: str, excluding: Optional[int] = None) -> int:
    return db.execute("""SELECT COUNT(*) FROM users WHERE org_id = ? AND role = 'super_admin' AND active = 1 AND totp_enabled = 1 AND id != ?""",
                      (org, excluding or 0)).fetchone()[0]


def tier_sign_in_enabled(org: str) -> bool:
    with get_db() as db:
        row = db.execute("SELECT tier_login FROM auth_settings WHERE org_id = ?", (org,)).fetchone()
        # never lock everyone out: with no protected administrator left, the tier passwords work again
        return row is None or bool(row["tier_login"]) or _protected_admins(db, org) == 0


def set_tier_sign_in(org: str, enabled: bool) -> None:
    with get_db() as db:
        if not enabled and _protected_admins(db, org) == 0:
            raise ValueError("First create a Super admin account and turn on its second step.")
        db.execute("INSERT INTO auth_settings (org_id, tier_login) VALUES (?, ?) ON CONFLICT(org_id) DO UPDATE SET tier_login = excluded.tier_login",
                   (org, int(enabled)))
        db.commit()


def set_active(org: str, user_id: int, active: bool) -> None:
    with get_db() as db:
        if not db.execute("UPDATE users SET active = ? WHERE id = ? AND org_id = ?", (int(active), user_id, org)).rowcount:
            raise LookupError("No such account.")
        if not active:
            db.execute("UPDATE leads SET owner_user_id = NULL WHERE org_id = ? AND owner_user_id = ?", (org, user_id))
        db.commit()
