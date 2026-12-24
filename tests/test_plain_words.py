"""The first email is written for a business owner, and says only what was measured."""

from agents.outreach_drafter import draft_from_brief
from agents.plain_words import PLAIN, interest, sentence
from compliance.content_guard import check_outreach_text


def _finding(check_id, text, severity="medium"):
    return {"check_id": check_id, "finding": text, "severity": severity, "measured": "raw", "evidence_ids": [1]}


def test_no_jargon_and_no_repeats():
    body = draft_from_brief({"digital_health": {"top_findings": [
        _finding("slow_ttfb", "Server took 2400 ms to start responding (Google: good <= 800 ms).", "high"),
        _finding("missing_hsts", "No HSTS header (Strict-Transport-Security)."),
        _finding("missing_csp", "No Content-Security-Policy header."),
        _finding("images_missing_alt", "7 image(s) have no alt attribute"),
    ]}}, "Dana", "acme.example")["body"]
    assert "2.4 seconds" in body and "7 pictures" in body
    assert body.count("browser protections") == 1
    for jargon in ("HSTS", "Content-Security-Policy", "TTFB", "raw", "alt attribute", "quick to fix"):
        assert jargon not in body


def test_every_plain_sentence_passes_the_content_guard():
    for text, _ in PLAIN.values():
        assert check_outreach_text("A quick note", text.format("3")) is None, text


def test_a_missing_number_falls_back_instead_of_guessing():
    assert sentence(_finding("slow_lcp", "Largest Contentful Paint is slow.")) is None


def test_what_customers_see_comes_before_server_settings():
    assert interest("slow_ttfb") < interest("missing_meta_description") < interest("missing_csp") < interest("unknown")
