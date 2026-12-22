"""Replies, bounces and auto-replies stop (or do not stop) follow-ups correctly, and nothing else in the mailbox is touched."""
from email.message import EmailMessage

import pytest

from database.db import get_db, init_db
from workflows import replywatch as rw

ORG = "org_replywatch"


@pytest.fixture(autouse=True)
def clean():
    init_db()
    with get_db() as db:
        for t in ("outreach_events", "sequence_enrollments", "inbox_messages", "outbound_drafts", "mailboxes", "mailbox_credentials", "work_items"):
            db.execute(f"DELETE FROM {t} WHERE org_id = ?", (ORG,))
        sid = db.execute("INSERT INTO sequences (org_id, name, steps_json) VALUES (?, 'x', '[]')", (ORG,)).lastrowid
        for a in ("ann@client.example", "bob@client.example", "cat@client.example", "dan@client.example"):
            db.execute("INSERT INTO sequence_enrollments (org_id, sequence_id, recipient_email, country_code, status, current_step, next_run_at) "
                       "VALUES (?, ?, ?, 'GB', 'active', 2, '2030-01-01')", (ORG, sid, a))
        db.commit()


def mail(sender, body, subject="Re: hello", **headers):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender, "me@agency.example", subject
    m["Message-ID"] = f"<{abs(hash((sender, body)))}@x>"
    for k, v in headers.items():
        m[k.replace("_", "-")] = v
    m.set_content(body)
    return m.as_bytes()


class Box:
    def __init__(self, messages):
        self.messages, self.calls = messages, []

    def select(self, folder, readonly=False):
        self.calls.append(("select", readonly))

    def uid(self, cmd, *args):
        self.calls.append((cmd, args))
        if cmd == "SEARCH":
            return "OK", [b" ".join(str(u).encode() for u in self.messages)]
        return "OK", [(b"x", self.messages[int(args[0])])]

    def logout(self):
        pass


def status(address):
    with get_db() as db:
        return db.execute("SELECT status FROM sequence_enrollments WHERE org_id = ? AND recipient_email = ?", (ORG, address)).fetchone()[0]


def test_only_contacted_people_are_stored_and_the_mailbox_is_left_alone():
    box = Box({5: mail("Ann <ann@client.example>", "Yes, let us talk."), 6: mail("mum@family.example", "Dinner on Sunday?")})
    out = rw.read(box, ORG, 1, "me@agency.example", None)
    assert out == {"counts": {"reply": 1, "auto_reply": 0, "bounce": 0, "duplicate": 0, "ignored": 1}, "last_uid": 6}
    assert status("ann@client.example") == "replied" and status("bob@client.example") == "active"
    assert ("select", True) in box.calls and all("BODY.PEEK" in c[1][1] for c in box.calls if c[0] == "FETCH")
    with get_db() as db:
        senders = [r[0] for r in db.execute("SELECT sender_email FROM inbox_messages WHERE org_id = ?", (ORG,))]
    assert senders == ["ann@client.example"]


def test_our_own_unsubscribe_footer_quoted_in_a_reply_does_not_unsubscribe_them():
    body = "Sounds good, call me Tuesday.\n\nOn Mon, 1 Dec, Me wrote:\n> Hello\n> To unsubscribe click here"
    rw.read(Box({1: mail("ann@client.example", body)}), ORG, 1, "me@agency.example", None)
    assert status("ann@client.example") == "replied"
    rw.read(Box({2: mail("bob@client.example", "Please remove me from your list.")}), ORG, 1, "me@agency.example", None)
    assert status("bob@client.example") == "stopped"


def test_out_of_office_keeps_the_follow_ups_and_a_hard_bounce_stops_them():
    report = "Delivery failed.\n\nFinal-Recipient: rfc822; cat@client.example\nAction: failed\nStatus: 5.1.1\n"
    soft = "Still trying.\n\nFinal-Recipient: rfc822; dan@client.example\nStatus: 4.4.1\n"
    out = rw.read(Box({1: mail("ann@client.example", "I am away until Monday.", Auto_Submitted="auto-replied"),
                       2: mail("mailer-daemon@mx.example", report, subject="Undelivered"),
                       3: mail("mailer-daemon@mx.example", soft, subject="Delayed")}), ORG, 1, "me@agency.example", None)
    assert out["counts"]["auto_reply"] == 1 and out["counts"]["bounce"] == 1
    assert status("ann@client.example") == "active" and status("cat@client.example") == "stopped" and status("dan@client.example") == "active"


def test_a_refused_sign_in_is_shown_and_becomes_a_to_do_without_echoing_the_password():
    import imaplib
    from security.crypto import encrypt_secret
    with get_db() as db:
        mid = db.execute("INSERT INTO mailboxes (org_id, email, read_replies) VALUES (?, 'me@agency.example', 1)", (ORG,)).lastrowid
        db.execute("INSERT INTO mailbox_credentials (org_id, mailbox_id, smtp_host, smtp_username, password_enc) VALUES (?, ?, 'smtp.gmail.com', 'me', ?)",
                   (ORG, mid, encrypt_secret("s3cret-app-pass")))
        db.commit()

    def refuse(host, port, user, password):
        assert host == "imap.gmail.com" and password == "s3cret-app-pass"
        raise imaplib.IMAP4.error(f"bad login {password}")

    (res,) = rw.poll_all(ORG, connect=refuse)
    assert "refused the sign-in" in res["error"] and "s3cret" not in res["error"]
    with get_db() as db:
        item = db.execute("SELECT title FROM work_items WHERE org_id = ?", (ORG,)).fetchone()
    assert "me@agency.example" in item[0]
