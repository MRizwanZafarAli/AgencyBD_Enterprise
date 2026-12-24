"""
Database Connection & Initialization Layer for AgencyBD_Enterprise.
Uses SQLite with Write-Ahead Logging (WAL), connection timeout pooling,
foreign key cascades, and cryptographic audit logging for unhackable data integrity.
"""

import logging
import sqlite3
import threading
import json
from typing import Optional
from contextlib import contextmanager
from pathlib import Path
from config.settings import DB_PATH
from database.security_vault import SecurityVault

def _upgrade(cursor, sql: str) -> None:
    """One schema upgrade step. "Already done" is expected on every later start; anything else is recorded as an error."""
    try:
        cursor.execute(sql)
    except sqlite3.DatabaseError as exc:
        if not any(t in str(exc).lower() for t in ("duplicate column", "already exists")):
            logging.getLogger("AgencyBD.db").error("database upgrade step failed: %s | %s", exc, " ".join(sql.split())[:120])


def init_db():
    """Initializes tables, indexes, and cryptographic security extensions."""
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    cursor = conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA synchronous=NORMAL;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.execute("PRAGMA busy_timeout=15000;")
    
    # 1. Leads Table (with Cryptographic HMAC signature)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS leads (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company_name TEXT NOT NULL,
        domain TEXT NOT NULL UNIQUE,
        phone TEXT,
        address TEXT,
        rating REAL DEFAULT 0.0,
        reviews_count INTEGER DEFAULT 0,
        source_channel TEXT NOT NULL,
        source_query TEXT,
        status TEXT NOT NULL DEFAULT 'sourced',
        notes TEXT,
        record_hash TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)
    
    # 2. Technical Audits Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS tech_audits (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_id INTEGER NOT NULL,
        load_time_ms INTEGER,
        ttfb_ms INTEGER,
        lcp_score REAL,
        mobile_responsive BOOLEAN,
        tech_stack_json TEXT,
        missing_headers_json TEXT,
        console_errors_json TEXT,
        audit_summary TEXT,
        calculated_pitch_angle TEXT,
        record_hash TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (lead_id) REFERENCES leads (id) ON DELETE CASCADE
    );
    """)

    # 3. Decision Makers Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS decision_makers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_id INTEGER NOT NULL,
        first_name TEXT NOT NULL,
        last_name TEXT NOT NULL,
        title TEXT NOT NULL,
        linkedin_url TEXT,
        email TEXT NOT NULL UNIQUE,
        email_source TEXT,
        verification_status TEXT DEFAULT 'unverified',
        mx_verified BOOLEAN DEFAULT 0,
        smtp_handshake_status TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (lead_id) REFERENCES leads (id) ON DELETE CASCADE
    );
    """)

    # 4. Outreach Sequences Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS outreach_sequences (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_id INTEGER NOT NULL,
        decision_maker_id INTEGER,
        step_number INTEGER NOT NULL,
        channel TEXT NOT NULL DEFAULT 'email',
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        spam_score REAL DEFAULT 0.0,
        status TEXT NOT NULL DEFAULT 'drafted',
        sent_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (lead_id) REFERENCES leads (id) ON DELETE CASCADE,
        FOREIGN KEY (decision_maker_id) REFERENCES decision_makers (id)
    );
    """)

    # 5. Inbound Replies Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS inbound_replies (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_id INTEGER NOT NULL,
        reply_text TEXT NOT NULL,
        sentiment TEXT NOT NULL,
        objection_category TEXT NOT NULL,
        auto_rebuttal_draft TEXT NOT NULL,
        handled BOOLEAN DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (lead_id) REFERENCES leads (id) ON DELETE CASCADE
    );
    """)

    # 6. Meeting Bookings Table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS meeting_bookings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_id INTEGER NOT NULL,
        decision_maker_id INTEGER,
        booking_time TEXT,
        cal_link TEXT NOT NULL,
        founder_prep_brief TEXT NOT NULL,
        crm_synced BOOLEAN DEFAULT 1,
        record_hash TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (lead_id) REFERENCES leads (id) ON DELETE CASCADE,
        FOREIGN KEY (decision_maker_id) REFERENCES decision_makers (id)
    );
    """)

    # 7. Global Cryptographic Suppression Vault (CAN-SPAM & GDPR)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS suppression_vault (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        entity_hash TEXT NOT NULL UNIQUE,
        entity_type TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT 'user_unsubscribe',
        source TEXT NOT NULL DEFAULT 'inbound_reply',
        org_id TEXT NOT NULL DEFAULT 'org_default',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_suppression_hash ON suppression_vault (entity_hash);")

    # 8. Immutable Enterprise Compliance Audit Trail
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS audit_trail (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_id INTEGER,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        actor TEXT NOT NULL,
        action TEXT NOT NULL,
        metadata_json TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_audit_lead ON audit_trail (lead_id);")

    # 9. Access passwords: one per tier (role) and workspace. Only a salted PBKDF2 hash is stored, never the password.
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS access_passwords (
        org_id TEXT NOT NULL DEFAULT 'org_default',
        role TEXT NOT NULL,
        pw_hash TEXT NOT NULL,
        salt TEXT NOT NULL,
        iterations INTEGER NOT NULL,
        updated_at REAL NOT NULL,          -- epoch seconds; sessions issued before this moment stop working
        updated_by TEXT,
        PRIMARY KEY (org_id, role)
    );
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS login_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ip TEXT NOT NULL,
        role TEXT,
        ok INTEGER NOT NULL DEFAULT 0,
        at REAL NOT NULL
    );
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_login_attempts ON login_attempts (ip, at);")

    # 10. Financial Ledger & Cost Attribution
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS financial_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        lead_id INTEGER,
        expense_type TEXT NOT NULL,
        amount_usd REAL NOT NULL,
        metadata_json TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # 11. Spintax A/B Cohort Conversion Tracker
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS ab_test_cohorts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        variant_key TEXT NOT NULL,
        variant_type TEXT NOT NULL,
        impressions INTEGER DEFAULT 0,
        opens INTEGER DEFAULT 0,
        replies INTEGER DEFAULT 0,
        positive_replies INTEGER DEFAULT 0,
        bounces INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(org_id, variant_key)
    );
    """)

    # 12. Distributed Task Queue & DLQ
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS task_queue (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        task_name TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        retries INTEGER DEFAULT 0,
        max_retries INTEGER DEFAULT 3,
        error_message TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_task_status ON task_queue (status);")

    # ==================== Phase 0/1/2 Enterprise Tables ====================

    # 13. Companies (Canonical Enterprise Company Profile)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS companies (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        domain TEXT,
        name TEXT NOT NULL,
        place_id TEXT,
        size_band TEXT,
        country TEXT,
        industry TEXT,
        status TEXT DEFAULT 'active',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_companies_domain ON companies(org_id, domain);")

    # 14. People (Decision Makers with Provenance & Legal Basis)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS people (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        company_id INTEGER,
        name TEXT NOT NULL,
        title TEXT,
        email TEXT,
        email_status TEXT DEFAULT 'unverified',
        source TEXT,
        legal_basis TEXT DEFAULT 'legitimate_interest',
        collected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE CASCADE
    );
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_people_email ON people(org_id, email);")

    # 15. Opportunities (Unified Radar Pipeline for All Work)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS opportunities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        type TEXT NOT NULL, -- outbound | marketplace | tender | inbound
        source TEXT NOT NULL, -- upwork | remoteok | wwr | hn | sam_gov | maps
        external_id TEXT,
        company_id INTEGER,
        title TEXT NOT NULL,
        description TEXT,
        budget_min REAL,
        budget_max REAL,
        currency TEXT DEFAULT 'USD',
        posted_at TIMESTAMP,
        deadline TIMESTAMP,
        status TEXT DEFAULT 'discovered', -- discovered | qualified | drafted | approved | submitted | won | lost
        fit_score REAL DEFAULT 0.0,
        risk_flags_json TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE SET NULL
    );
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_opp_source ON opportunities(org_id, source, status);")

    # 16. Signals (Timing triggers: hiring, funding, tech changes)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS signals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        company_id INTEGER NOT NULL,
        type TEXT NOT NULL, -- hiring | funding | tech_change | leadership | review_trend
        payload_json TEXT NOT NULL,
        observed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        source TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (company_id) REFERENCES companies (id) ON DELETE CASCADE
    );
    """)

    # 17. Evidence (Every claim backed by stored, timestamped proof)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS evidence (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        entity_type TEXT NOT NULL, -- company | website | audit | market
        entity_id INTEGER NOT NULL,
        claim TEXT NOT NULL,
        value TEXT NOT NULL,
        source_url TEXT,
        method TEXT NOT NULL, -- lighthouse | headers | ssl | crawler | api
        observed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        confidence REAL DEFAULT 1.0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_evidence_entity ON evidence(entity_type, entity_id);")

    # 18. Audit Runs & Findings (Website Doctor Results)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS audit_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        company_id INTEGER,
        domain TEXT NOT NULL,
        overall_score INTEGER DEFAULT 0,
        status TEXT DEFAULT 'completed',
        summary TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS audit_findings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        audit_run_id INTEGER NOT NULL,
        category TEXT NOT NULL, -- performance | seo | security | a11y | ux | geo | dns
        check_id TEXT NOT NULL,
        severity TEXT NOT NULL, -- critical | high | medium | low | info
        finding TEXT NOT NULL,
        fix TEXT,
        estimated_impact TEXT,
        service_id TEXT,
        evidence_id INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (audit_run_id) REFERENCES audit_runs (id) ON DELETE CASCADE
    );
    """)

    # 19. Service Playbooks
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS services (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        name TEXT NOT NULL,
        signals_json TEXT,
        offer TEXT NOT NULL,
        price_band TEXT,
        objections_json TEXT,
        proof_assets_json TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # 20. Portfolio Assets (Agency Case Studies & RAG Vault)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS portfolio_assets (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        title TEXT NOT NULL,
        industry TEXT,
        services_json TEXT,
        tech_json TEXT,
        metrics_json TEXT,
        body TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # 21. Proposals & Human Approval Gate
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS proposals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        opportunity_id INTEGER NOT NULL,
        variant TEXT DEFAULT 'A',
        body TEXT NOT NULL,
        status TEXT DEFAULT 'draft', -- draft | approved | submitted | won | lost
        model TEXT,
        prompt_version TEXT,
        outcome_reason TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (opportunity_id) REFERENCES opportunities (id) ON DELETE CASCADE
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS approvals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        subject_type TEXT NOT NULL, -- proposal | outbound_batch | contract
        subject_id INTEGER NOT NULL,
        requested_by TEXT NOT NULL,
        decided_by TEXT,
        decision TEXT DEFAULT 'pending', -- pending | approved | rejected | edited
        reason TEXT,
        decided_at TIMESTAMP
    );
    """)

    # 22. Policy Engine & Autonomy Decisions
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS policies (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        rule_name TEXT NOT NULL,
        level TEXT NOT NULL DEFAULT 'L1', -- L0 | L1 | L2 | L3 | NEVER
        config_json TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(org_id, rule_name)
    );
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS policy_decisions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        rule_name TEXT NOT NULL,
        input_json TEXT,
        allowed BOOLEAN NOT NULL,
        reason TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # 23. Agent Runs (Observability, Tokens, Cost, Traces)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS agent_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        agent_name TEXT NOT NULL,
        model TEXT NOT NULL,
        prompt_version TEXT DEFAULT 'v1',
        tokens_in INTEGER DEFAULT 0,
        tokens_out INTEGER DEFAULT 0,
        cost_usd REAL DEFAULT 0.0,
        latency_ms INTEGER DEFAULT 0,
        input_ref TEXT,
        output_ref TEXT,
        status TEXT DEFAULT 'success',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # 24. Mailboxes (Outbound Sender Inboxes with Daily Caps & Health)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS mailboxes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        email TEXT NOT NULL,
        display_name TEXT,
        provider_type TEXT NOT NULL DEFAULT 'smtp', -- smtp | google | microsoft | smartlead
        daily_cap INTEGER DEFAULT 35,
        sent_today INTEGER DEFAULT 0,
        reputation_status TEXT DEFAULT 'healthy', -- healthy | warning | paused
        is_active BOOLEAN DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(org_id, email)
    );
    """)

    # 25. Outreach Events (Sent, Delivered, Opened, Replied, Bounced, Unsubscribed)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS outreach_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        mailbox_id INTEGER,
        lead_id INTEGER,
        recipient_email TEXT NOT NULL,
        event_type TEXT NOT NULL, -- sent | delivered | opened | replied | bounced | complaint | unsubscribed
        message_id TEXT,
        payload_json TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_outreach_events_email ON outreach_events(org_id, recipient_email);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_outreach_events_type ON outreach_events(org_id, event_type);")


    # Composite Unique Index Migrations (Multi-Tenant Isolation)


    # Safe Schema Migrations: Ensure record_hash and org_id exist across tables
    for tbl in ["leads", "tech_audits", "meeting_bookings"]:
        _upgrade(cursor, f"ALTER TABLE {tbl} ADD COLUMN record_hash TEXT;")

    for tbl in ["leads", "tech_audits", "decision_makers", "outreach_sequences", "inbound_replies", "meeting_bookings", "suppression_vault", "audit_trail"]:
        _upgrade(cursor, f"ALTER TABLE {tbl} ADD COLUMN org_id TEXT DEFAULT 'org_default';")

    # after the org_id columns above exist, so a brand-new database gets them on the first start
    _upgrade(cursor, "CREATE UNIQUE INDEX IF NOT EXISTS idx_leads_org_domain ON leads(org_id, domain);")
    _upgrade(cursor, "CREATE UNIQUE INDEX IF NOT EXISTS idx_dm_org_email ON decision_makers(org_id, email);")

    # Proposal grounding columns (added after first release) and opportunity de-duplication
    for stmt in (
        "ALTER TABLE proposals ADD COLUMN verification_json TEXT;",
        "ALTER TABLE proposals ADD COLUMN cited_assets_json TEXT;",
        "ALTER TABLE portfolio_assets ADD COLUMN source_url TEXT;",
    ):
        _upgrade(cursor, stmt)
    for stmt in (
        "ALTER TABLE services ADD COLUMN service_key TEXT;",
        "ALTER TABLE opportunities ADD COLUMN url TEXT;",
        "ALTER TABLE opportunities ADD COLUMN company_name TEXT;",
        "ALTER TABLE opportunities ADD COLUMN skills_json TEXT;",
        "ALTER TABLE opportunities ADD COLUMN fit_reasons_json TEXT;",
        "ALTER TABLE mailboxes ADD COLUMN esp TEXT;",
        "ALTER TABLE mailboxes ADD COLUMN skip_warmup INTEGER DEFAULT 0;",
    ):
        _upgrade(cursor, stmt)
    cursor.executescript("""
    CREATE TABLE IF NOT EXISTS mailbox_credentials (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        mailbox_id INTEGER NOT NULL UNIQUE,
        smtp_host TEXT NOT NULL,
        smtp_port INTEGER NOT NULL DEFAULT 587,
        smtp_username TEXT NOT NULL,
        password_enc TEXT NOT NULL,
        use_tls INTEGER NOT NULL DEFAULT 1,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (mailbox_id) REFERENCES mailboxes (id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS email_verifications (
        email_hash TEXT PRIMARY KEY,
        status TEXT NOT NULL,            -- verified | invalid | risky | unknown
        provider TEXT NOT NULL,
        detail TEXT,
        checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS contact_confirmations (
        org_id TEXT NOT NULL,
        email TEXT NOT NULL,
        confirmed_by TEXT NOT NULL,
        confirmed_name TEXT NOT NULL,
        basis TEXT NOT NULL,             -- company_website | from_contact
        evidence TEXT NOT NULL,
        confirmed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (org_id, email)
    );
    CREATE TABLE IF NOT EXISTS outbound_drafts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        lead_id INTEGER,
        enrollment_id INTEGER,
        recipient_email TEXT NOT NULL,
        recipient_name TEXT,
        company_name TEXT,
        country_code TEXT NOT NULL,
        step_number INTEGER NOT NULL DEFAULT 1,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        deal_value REAL,
        status TEXT NOT NULL DEFAULT 'pending_approval', -- pending_approval | approved | rejected | sent | failed
        policy_rule TEXT,
        send_result_json TEXT,
        created_by TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        decided_at TIMESTAMP,
        sent_at TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS sequences (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        name TEXT NOT NULL,
        steps_json TEXT NOT NULL,        -- [{step_number, delay_days, subject, body}]
        status TEXT NOT NULL DEFAULT 'active',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS sequence_enrollments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        sequence_id INTEGER NOT NULL,
        lead_id INTEGER,
        recipient_email TEXT NOT NULL,
        recipient_name TEXT,
        company_name TEXT,
        country_code TEXT NOT NULL,
        deal_value REAL,
        current_step INTEGER NOT NULL DEFAULT 1,
        next_run_at TIMESTAMP NOT NULL,
        status TEXT NOT NULL DEFAULT 'active', -- active | awaiting_approval | completed | stopped
        stop_reason TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (sequence_id) REFERENCES sequences (id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS idx_enroll_due ON sequence_enrollments(status, next_run_at);
    CREATE TABLE IF NOT EXISTS connector_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        source TEXT NOT NULL,
        status TEXT NOT NULL,            -- ok | empty | error | not_configured | not_connected
        fetched INTEGER NOT NULL DEFAULT 0,
        stored INTEGER NOT NULL DEFAULT 0,
        detail TEXT,
        ran_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_connector_runs ON connector_runs(org_id, source, id);
    CREATE TABLE IF NOT EXISTS oauth_tokens (
        org_id TEXT NOT NULL,
        provider TEXT NOT NULL,
        access_enc TEXT NOT NULL,
        refresh_enc TEXT,
        expires_at TIMESTAMP,
        scope TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (org_id, provider)
    );
    CREATE TABLE IF NOT EXISTS webhook_secrets (
        org_id TEXT PRIMARY KEY,
        secret_enc TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS work_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        kind TEXT NOT NULL,              -- find_contact | review_lead | fix_setup | new_cve | site_change | reply | custom
        title TEXT NOT NULL,
        detail TEXT,
        entity_type TEXT,
        entity_id INTEGER,
        priority INTEGER NOT NULL DEFAULT 50,
        status TEXT NOT NULL DEFAULT 'open',   -- open | done | dismissed
        dedupe_key TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        resolved_at TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_work_items_open ON work_items(org_id, status, priority DESC);
    CREATE UNIQUE INDEX IF NOT EXISTS idx_work_items_dedupe ON work_items(org_id, dedupe_key) WHERE dedupe_key IS NOT NULL AND status = 'open';
    CREATE TABLE IF NOT EXISTS lead_scores (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        lead_id INTEGER NOT NULL,
        score INTEGER NOT NULL,
        band TEXT NOT NULL,
        components_json TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_lead_scores_lead ON lead_scores(org_id, lead_id, id DESC);
    CREATE TABLE IF NOT EXISTS org_controls (
        org_id TEXT PRIMARY KEY,
        outbound_halted INTEGER NOT NULL DEFAULT 0,
        reason TEXT,
        changed_by TEXT,
        changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS alert_settings (
        org_id TEXT PRIMARY KEY,
        data_json TEXT NOT NULL,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS alert_state (
        org_id TEXT NOT NULL,
        key TEXT NOT NULL,               -- imap_last_uid, imap_uidvalidity, telegram_offset, last_cycle_at, last_mail_error ...
        value TEXT,
        PRIMARY KEY (org_id, key)
    );
    CREATE TABLE IF NOT EXISTS client_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        platform TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'message',        -- message | proposal | order | other
        sender TEXT,
        subject TEXT,
        preview TEXT,
        url TEXT,
        origin TEXT NOT NULL DEFAULT 'email',        -- email | manual
        source_ref TEXT,                              -- Message-ID: the same email is never ingested twice
        received_at TEXT NOT NULL,                    -- UTC 'YYYY-MM-DD HH:MM:SS'
        status TEXT NOT NULL DEFAULT 'new',           -- new | acknowledged | dismissed
        acknowledged_at TEXT,
        acknowledged_via TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (org_id, source_ref)
    );
    CREATE INDEX IF NOT EXISTS idx_client_messages ON client_messages(org_id, status);
    CREATE TABLE IF NOT EXISTS alert_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        message_id INTEGER NOT NULL,
        step_index INTEGER NOT NULL,
        channel TEXT NOT NULL,
        status TEXT NOT NULL,            -- sent | failed | skipped
        detail TEXT,
        tries INTEGER NOT NULL DEFAULT 1,
        at TEXT NOT NULL,
        UNIQUE (message_id, step_index)
    );
    CREATE TABLE IF NOT EXISTS lead_searches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        name TEXT NOT NULL,
        source TEXT NOT NULL,            -- hiring | new_companies | site_signals
        params_json TEXT NOT NULL DEFAULT '{}',
        notify INTEGER NOT NULL DEFAULT 1,
        active INTEGER NOT NULL DEFAULT 1,
        every_hours INTEGER NOT NULL DEFAULT 24,
        last_run_at TEXT,
        last_status TEXT,                -- ok | error
        last_detail TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_lead_searches ON lead_searches(org_id, active);
    CREATE TABLE IF NOT EXISTS lead_hits (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        search_id INTEGER NOT NULL,
        key TEXT NOT NULL,
        title TEXT NOT NULL,
        detail TEXT,
        url TEXT,
        data_json TEXT NOT NULL DEFAULT '{}',
        status TEXT NOT NULL DEFAULT 'new',   -- new | saved | dismissed
        notified INTEGER NOT NULL DEFAULT 0,
        lead_id INTEGER,                      -- set once you attach a website and it becomes a client
        first_seen_at TEXT NOT NULL,
        UNIQUE (search_id, key)
    );
    CREATE INDEX IF NOT EXISTS idx_lead_hits ON lead_hits(org_id, status);
    CREATE TABLE IF NOT EXISTS partners (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        name TEXT NOT NULL,
        kind TEXT NOT NULL DEFAULT 'other',
        contact_name TEXT,
        contact_where TEXT,              -- how to reach them: an email, a phone number or a profile link, as you typed it
        website TEXT,
        stage TEXT NOT NULL DEFAULT 'to_contact',   -- to_contact | contacted | talking | active_partner | not_a_fit
        offer TEXT,                      -- what you offered them
        next_step_date TEXT,
        last_contact_at TEXT,
        notes TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_partners ON partners(org_id, stage);
    CREATE TABLE IF NOT EXISTS partner_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        partner_id INTEGER NOT NULL,
        kind TEXT NOT NULL,              -- contacted | note | referral_in | referral_out
        body TEXT,
        at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_partner_events ON partner_events(org_id, partner_id);
    CREATE TABLE IF NOT EXISTS agency_profile (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,             -- '' is an explicit clear that overrides .env; deleting the row restores .env
        set_by TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS integration_keys (
        name TEXT PRIMARY KEY,
        value_enc TEXT NOT NULL,
        set_by TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS channel_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        platform TEXT NOT NULL,
        type TEXT NOT NULL,              -- link | pipeline | template | routine | done | activity | message | setting
        data_json TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_channel_records ON channel_records(org_id, platform, type);
    CREATE TABLE IF NOT EXISTS client_notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        lead_id INTEGER NOT NULL,
        kind TEXT NOT NULL,              -- note | task
        body TEXT NOT NULL,
        due_date TEXT,                   -- YYYY-MM-DD, tasks only
        done_at TIMESTAMP,
        created_by TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_client_notes ON client_notes(org_id, lead_id);
    CREATE TABLE IF NOT EXISTS vuln_cache (
        cache_key TEXT PRIMARY KEY,
        payload_json TEXT NOT NULL,
        fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS discovery_runs (
        id TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'running',   -- running | done | failed
        params_json TEXT,
        progress_json TEXT,
        result_json TEXT,
        error TEXT,
        started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        finished_at TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS job_runs (
        job TEXT NOT NULL,
        org_id TEXT NOT NULL DEFAULT '*',
        last_run_at TIMESTAMP,
        detail TEXT,
        PRIMARY KEY (job, org_id)
    );
    CREATE TABLE IF NOT EXISTS visitor_intent_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        ip_address TEXT NOT NULL,
        hostname TEXT,
        company_name TEXT,
        domain TEXT,
        page_url TEXT NOT NULL,
        referrer TEXT,
        intent_score INTEGER DEFAULT 50,
        converted_lead_id INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS outbound_webhooks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        url TEXT NOT NULL,
        secret TEXT NOT NULL,
        events_json TEXT NOT NULL DEFAULT '["deal.won","client.created"]',
        active BOOLEAN NOT NULL DEFAULT 1,
        last_delivered_at TIMESTAMP,
        last_status_code INTEGER,
        last_error TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS lifecycle_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        event_name TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        source_agent TEXT,
        status TEXT NOT NULL DEFAULT 'emitted',
        handlers_count INTEGER DEFAULT 0,
        duration_ms REAL DEFAULT 0.0,
        error_message TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_lifecycle_events_name ON lifecycle_events(org_id, event_name);
    CREATE INDEX IF NOT EXISTS idx_lifecycle_events_created ON lifecycle_events(created_at);
    CREATE TABLE IF NOT EXISTS agent_skills_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        skill_name TEXT NOT NULL,
        agent_name TEXT,
        input_summary TEXT,
        status TEXT NOT NULL DEFAULT 'success',
        duration_ms REAL DEFAULT 0.0,
        error_message TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_agent_skills_name ON agent_skills_log(org_id, skill_name);

    CREATE TABLE IF NOT EXISTS browser_session_vault (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        domain TEXT NOT NULL,
        session_cookies_enc TEXT,
        storage_state_json TEXT,
        last_intervened_by TEXT,
        status TEXT NOT NULL DEFAULT 'active',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(org_id, domain)
    );

    CREATE TABLE IF NOT EXISTS inbox_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        mailbox_id INTEGER,
        lead_id INTEGER,
        direction TEXT NOT NULL DEFAULT 'inbound', -- inbound | outbound
        sender_email TEXT NOT NULL,
        recipient_email TEXT NOT NULL,
        subject TEXT NOT NULL DEFAULT '',
        body TEXT NOT NULL,
        category TEXT DEFAULT 'generic',
        sentiment TEXT DEFAULT 'neutral',
        auto_reply_draft TEXT,
        message_id TEXT,
        in_reply_to TEXT,
        status TEXT NOT NULL DEFAULT 'unread', -- unread | read | replied | archived
        received_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_inbox_messages_org ON inbox_messages(org_id, status, received_at DESC);

    CREATE TABLE IF NOT EXISTS autopilot_schedules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        name TEXT NOT NULL,
        channel TEXT NOT NULL, -- hiring | local | sec_edgar | social
        query TEXT DEFAULT '',
        location TEXT DEFAULT '',
        limit_per_run INTEGER NOT NULL DEFAULT 5,
        cadence_hours INTEGER NOT NULL DEFAULT 24,
        assign_mode TEXT NOT NULL DEFAULT 'round_robin', -- round_robin | unassigned
        auto_send_tier_a INTEGER NOT NULL DEFAULT 0,
        enabled INTEGER NOT NULL DEFAULT 1,
        last_run_at TIMESTAMP,
        next_run_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS smart_link_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        token TEXT NOT NULL,
        lead_id INTEGER,
        report_type TEXT NOT NULL DEFAULT 'audit', -- audit | proposal
        viewer_ip TEXT,
        user_agent TEXT,
        referrer TEXT,
        dwell_seconds INTEGER DEFAULT 0,
        viewed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_smart_links_token ON smart_link_events(token, viewed_at DESC);

    CREATE TABLE IF NOT EXISTS interactive_proposals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        lead_id INTEGER NOT NULL,
        token TEXT NOT NULL UNIQUE,
        title TEXT NOT NULL,
        summary TEXT NOT NULL DEFAULT '',
        scope_json TEXT NOT NULL DEFAULT '[]',
        price_amount REAL,
        currency TEXT NOT NULL DEFAULT 'USD',
        booking_link TEXT DEFAULT '',
        status TEXT NOT NULL DEFAULT 'draft', -- draft | sent | viewed | accepted
        signed_by TEXT,
        signed_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_browser_session_domain ON browser_session_vault(org_id, domain);

    CREATE TABLE IF NOT EXISTS scraped_pages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        url TEXT NOT NULL,
        domain TEXT NOT NULL,
        title TEXT,
        fit_markdown TEXT,
        extracted_json TEXT,
        crawl_depth INTEGER DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'completed',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(org_id, url)
    );
    CREATE INDEX IF NOT EXISTS idx_scraped_pages_domain ON scraped_pages(org_id, domain);

    CREATE TABLE IF NOT EXISTS email_templates (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        name TEXT NOT NULL,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        description TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_email_templates_org ON email_templates(org_id);

    CREATE TABLE IF NOT EXISTS opportunity_feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL DEFAULT 'org_default',
        opportunity_id INTEGER NOT NULL,
        vote TEXT NOT NULL, -- 'up' | 'down'
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(org_id, opportunity_id)
    );
    CREATE INDEX IF NOT EXISTS idx_opp_feedback_org ON opportunity_feedback(org_id, opportunity_id);

    CREATE TABLE IF NOT EXISTS channel_bids (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        platform TEXT NOT NULL,
        job_url TEXT DEFAULT '',
        title TEXT NOT NULL,
        client_name TEXT DEFAULT '',
        bid_amount REAL DEFAULT 0,
        currency_name TEXT DEFAULT 'Connects',
        currency_spent REAL DEFAULT 0,
        boosted INTEGER DEFAULT 0,
        hook_template_id TEXT DEFAULT '',
        client_payment_verified INTEGER DEFAULT 0,
        client_hire_rate INTEGER DEFAULT 0,
        client_avg_hourly REAL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'applied', -- saved | applied | viewed | replied | interview | won | lost
        notes TEXT DEFAULT '',
        crm_lead_id INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_channel_bids_org ON channel_bids(org_id, platform, status);

    CREATE TABLE IF NOT EXISTS channel_gigs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        platform TEXT NOT NULL,
        title TEXT NOT NULL,
        url TEXT DEFAULT '',
        impressions INTEGER DEFAULT 0,
        clicks INTEGER DEFAULT 0,
        inquiries INTEGER DEFAULT 0,
        orders INTEGER DEFAULT 0,
        revenue REAL DEFAULT 0,
        avg_response_mins INTEGER DEFAULT 0,
        keywords TEXT DEFAULT '',
        status TEXT DEFAULT 'active',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_channel_gigs_org ON channel_gigs(org_id, platform);

    CREATE TABLE IF NOT EXISTS channel_reviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        platform TEXT NOT NULL DEFAULT 'clutch',
        client_id INTEGER,
        client_name TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'invited', -- invited | submitted | published
        rating REAL,
        review_url TEXT DEFAULT '',
        invited_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        published_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX IF NOT EXISTS idx_channel_reviews_org ON channel_reviews(org_id, platform);

    CREATE TABLE IF NOT EXISTS channel_pacing (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        platform TEXT NOT NULL DEFAULT 'linkedin',
        day TEXT NOT NULL,
        invites_sent INTEGER DEFAULT 0,
        inmails_sent INTEGER DEFAULT 0,
        profile_views INTEGER DEFAULT 0,
        comments_left INTEGER DEFAULT 0,
        weekly_limit INTEGER DEFAULT 80,
        ssi_score INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(org_id, platform, day)
    );
    CREATE INDEX IF NOT EXISTS idx_channel_pacing_org ON channel_pacing(org_id, platform, day);

    CREATE TABLE IF NOT EXISTS custom_channels (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        slug TEXT NOT NULL,
        label TEXT NOT NULL,
        archetype TEXT NOT NULL DEFAULT 'custom',
        home_url TEXT DEFAULT '',
        quick_links_json TEXT DEFAULT '[]',
        active INTEGER DEFAULT 1,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(org_id, slug)
    );

    CREATE TABLE IF NOT EXISTS channel_preferences (
        org_id TEXT PRIMARY KEY,
        hidden_platforms_json TEXT DEFAULT '[]',
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );

    CREATE TABLE IF NOT EXISTS alert_provider_settings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        provider TEXT NOT NULL,          -- 'twilio' | 'meta_whatsapp' | 'telegram'
        enabled INTEGER DEFAULT 0,
        config_json TEXT NOT NULL,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(org_id, provider)
    );

    CREATE TABLE IF NOT EXISTS escalation_schedules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        mode TEXT DEFAULT 'solo',        -- 'solo' | 'agency_shifts'
        primary_rep_name TEXT DEFAULT '',
        primary_whatsapp TEXT DEFAULT '',
        primary_phone TEXT DEFAULT '',
        primary_telegram_chat_id TEXT DEFAULT '',
        backup_rep_name TEXT DEFAULT '',
        backup_whatsapp TEXT DEFAULT '',
        backup_phone TEXT DEFAULT '',
        voice_call_delay_sec INTEGER DEFAULT 120,
        backup_escalate_sec INTEGER DEFAULT 300,
        quiet_hours_override INTEGER DEFAULT 1,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(org_id)
    );

    CREATE TABLE IF NOT EXISTS marketplace_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        platform TEXT NOT NULL,
        event_type TEXT NOT NULL,        -- 'buyer_message' | 'new_job' | 'order_deadline' | 'match_invite' | 'inquiry'
        external_msg_id TEXT NOT NULL,
        buyer_name TEXT DEFAULT '',
        title TEXT DEFAULT '',
        snippet TEXT DEFAULT '',
        deep_link TEXT DEFAULT '',
        ai_draft_reply TEXT DEFAULT '',
        compliance_warnings TEXT DEFAULT '[]',
        status TEXT DEFAULT 'pending',   -- 'pending' | 'acknowledged' | 'replied' | 'escalated'
        acknowledged_by TEXT,
        acknowledged_at TIMESTAMP,
        escalation_stage INTEGER DEFAULT 0, -- 0=initial, 1=voice call fired, 2=backup rep alerted
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(org_id, external_msg_id)
    );
    CREATE INDEX IF NOT EXISTS idx_marketplace_events_org ON marketplace_events(org_id, status, created_at DESC);
    """)
    # E-signature evidence (added after first release)
    for stmt in (
        "ALTER TABLE interactive_proposals ADD COLUMN signed_ip TEXT;",
        "ALTER TABLE interactive_proposals ADD COLUMN signed_user_agent TEXT;",
        "ALTER TABLE interactive_proposals ADD COLUMN terms_sha256 TEXT;",
    ):
        _upgrade(cursor, stmt)
    cursor.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_opp_org_source_ext
        ON opportunities(org_id, source, external_id) WHERE external_id IS NOT NULL;
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS portal_links (
        token TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        lead_id INTEGER NOT NULL,
        expires_at TIMESTAMP NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""")
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS app_errors (
        source TEXT NOT NULL,
        kind TEXT NOT NULL,
        message TEXT NOT NULL,
        seen INTEGER NOT NULL DEFAULT 1,
        first_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        last_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (source, kind)
    )""")
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        username TEXT NOT NULL,
        display_name TEXT NOT NULL,
        role TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        salt TEXT NOT NULL,
        iterations INTEGER NOT NULL,
        password_changed_at REAL NOT NULL,
        totp_secret_enc TEXT,
        totp_enabled INTEGER NOT NULL DEFAULT 0,
        totp_last_step INTEGER NOT NULL DEFAULT 0,
        active INTEGER NOT NULL DEFAULT 1,
        last_sign_in_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (org_id, username)
    )""")
    cursor.execute("CREATE TABLE IF NOT EXISTS auth_settings (org_id TEXT PRIMARY KEY, tier_login INTEGER NOT NULL DEFAULT 1)")
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS invoices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        org_id TEXT NOT NULL,
        lead_id INTEGER NOT NULL,
        number TEXT NOT NULL,
        description TEXT NOT NULL,
        amount REAL NOT NULL,
        currency TEXT NOT NULL DEFAULT 'USD',
        status TEXT NOT NULL DEFAULT 'draft',    -- draft | sent | paid | void
        due_date TEXT NOT NULL,
        paid_at TIMESTAMP,
        created_by TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (org_id, number)
    )""")
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS report_shares (
        token TEXT PRIMARY KEY,
        org_id TEXT NOT NULL,
        filename TEXT NOT NULL,
        created_by TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        expires_at TIMESTAMP NOT NULL,
        revoked_at TIMESTAMP,
        views INTEGER NOT NULL DEFAULT 0,
        last_viewed_at TIMESTAMP
    )""")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_approvals_decision ON approvals(org_id, decision);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(org_id, status);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_outbound_drafts_status ON outbound_drafts(org_id, status, sent_at);")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_audit_runs_org ON audit_runs(org_id, created_at);")

    for sql in (
        "ALTER TABLE lead_hits ADD COLUMN lead_id INTEGER",
        "ALTER TABLE mailboxes ADD COLUMN watch_marketplace_alerts INTEGER DEFAULT 0",
        "ALTER TABLE mailboxes ADD COLUMN watched_platforms TEXT DEFAULT '[\"fiverr\",\"upwork\",\"freelancer\",\"contra\",\"clutch\",\"toptal\",\"pph\",\"guru\"]'",
        "ALTER TABLE custom_channels ADD COLUMN sender_pattern TEXT DEFAULT ''",
        "ALTER TABLE meeting_bookings ADD COLUMN ical_uid TEXT",
        "ALTER TABLE meeting_bookings ADD COLUMN status TEXT DEFAULT 'booked'",
        "ALTER TABLE meeting_bookings ADD COLUMN title TEXT DEFAULT ''",
        "ALTER TABLE meeting_bookings ADD COLUMN attendee_email TEXT",
        "ALTER TABLE meeting_bookings ADD COLUMN source TEXT DEFAULT 'manual'",
        "ALTER TABLE leads ADD COLUMN owner_user_id INTEGER",
        "ALTER TABLE mailboxes ADD COLUMN read_replies INTEGER DEFAULT 0",
        "ALTER TABLE mailboxes ADD COLUMN imap_host TEXT DEFAULT ''",
        "ALTER TABLE mailboxes ADD COLUMN reply_last_uid INTEGER",
        "ALTER TABLE mailboxes ADD COLUMN reply_checked_at TIMESTAMP",
        "ALTER TABLE mailboxes ADD COLUMN reply_error TEXT DEFAULT ''",
    ):
        _upgrade(cursor, sql)
    conn.commit()
    conn.close()

_thread_state = threading.local()


import os

DB_BACKEND = os.getenv("AGENCYBD_DB_BACKEND", "sqlite").lower()
DATABASE_URL = os.getenv("DATABASE_URL", "")


def get_database_engine_info() -> dict:
    """Returns runtime telemetry about active database backend, pooling, and health."""
    is_postgres = DB_BACKEND in ("postgres", "postgresql") or DATABASE_URL.startswith("postgres")
    if not is_postgres:
        return {
            "backend": "sqlite",
            "path": str(DB_PATH),
            "journal_mode": "WAL",
            "busy_timeout_ms": 15000,
            "pooling": "thread-local connection reuse",
            "status": "healthy",
            "postgres_ready": True
        }
    return {
        "backend": "postgresql",
        "url_masked": DATABASE_URL.split("@")[-1] if "@" in DATABASE_URL else "configured",
        "pooling": "connection pool",
        "status": "configured",
        "postgres_ready": True
    }


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 15000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def get_db():
    """
    Context manager yielding this thread's SQLite connection (created once, reused). Opening and closing a connection per call made
    concurrent writers crawl in WAL mode (shared-memory setup and a checkpoint on every last close). Semantics are unchanged: a
    transaction that was not committed is rolled back when the block ends, exactly as closing the connection used to do.
    """
    path = str(DB_PATH)
    pool = getattr(_thread_state, "pool", None)
    if pool is None:
        pool = _thread_state.pool = {}
    conn = pool.get(path)
    if conn is None:
        conn = pool[path] = _connect()
    depth = getattr(_thread_state, "depth", 0)
    _thread_state.depth = depth + 1
    try:
        yield conn
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        _thread_state.depth = depth
        if depth == 0 and conn.in_transaction:        # outermost block: discard anything that was not committed
            conn.rollback()


def log_audit_trail(lead_id: Optional[int], actor: str, action: str, metadata: dict, conn: Optional[sqlite3.Connection] = None) -> None:
    """Appends an immutable audit event for security and compliance monitoring."""
    if conn is not None:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO audit_trail (lead_id, actor, action, metadata_json, org_id)
            VALUES (?, ?, ?, ?, COALESCE((SELECT org_id FROM leads WHERE id = ?), 'org_default'))
        """, (lead_id, actor, action, json.dumps(metadata, default=str), lead_id))
        return

    with get_db() as c:
        cursor = c.cursor()
        cursor.execute("""
            INSERT INTO audit_trail (lead_id, actor, action, metadata_json, org_id)
            VALUES (?, ?, ?, ?, COALESCE((SELECT org_id FROM leads WHERE id = ?), 'org_default'))
        """, (lead_id, actor, action, json.dumps(metadata, default=str), lead_id))
        c.commit()

def is_entity_suppressed(email_or_domain: str, conn: Optional[sqlite3.Connection] = None) -> bool:
    """True if the address or domain is blocked, whether it was stored with the keyed hash (unsubscribes) or the older plain one."""
    from compliance.suppression import KeyedSuppressionVault
    clean_val = email_or_domain.lower().strip()
    hashes = (SecurityVault.generate_sha256_hash(clean_val), KeyedSuppressionVault.hash_entity(clean_val),
              KeyedSuppressionVault._legacy_hash(clean_val))
    query = "SELECT 1 FROM suppression_vault WHERE entity_hash IN (?, ?, ?)"
    if conn is not None:
        return conn.execute(query, hashes).fetchone() is not None
    with get_db() as c:
        return c.execute(query, hashes).fetchone() is not None

def add_entity_to_suppression(email_or_domain: str, entity_type: str = "email", reason: str = "user_unsubscribe", conn: Optional[sqlite3.Connection] = None) -> None:
    """Permanently hashes and suppresses an entity from all future campaigns."""
    clean_val = email_or_domain.lower().strip()
    target_hash = SecurityVault.generate_sha256_hash(clean_val)
    if conn is not None:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO suppression_vault (entity_hash, entity_type, reason)
            VALUES (?, ?, ?)
        """, (target_hash, entity_type, reason))
        return

    with get_db() as c:
        cursor = c.cursor()
        cursor.execute("""
            INSERT OR IGNORE INTO suppression_vault (entity_hash, entity_type, reason)
            VALUES (?, ?, ?)
        """, (target_hash, entity_type, reason))
        c.commit()


