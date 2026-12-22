from datetime import datetime, timedelta, timezone

from leadfinder import engine as lf


def ago(hours):
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def test_age_comes_from_the_source_date_first_and_is_never_guessed():
    assert lf._age_hours({"posted_at": ago(5)}, ago(1)) == 5
    assert lf._age_hours({}, ago(3)) == 3
    assert lf._age_hours({"posted_at": "soon"}, "also not a date") is None
    assert lf._action_window("hiring", {}, 5) == "Contact now: 5 h old"
    assert lf._action_window("hiring", {}, 24 * 6) == "6 days old"
    assert lf._action_window("hiring", {}, None) == "Age unknown"


def test_no_score_is_invented():
    assert lf._infer_score("social_intent", {}) is None
    assert lf._infer_score("hiring", {"fit_score": 0.4}) == 40
