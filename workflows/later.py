"""When someone answers "ask me next month", a dated follow-up task is created. Only clear time phrases count; nothing is inferred."""

import re
from datetime import date, timedelta
from typing import Optional

_REQUEST = re.compile(r"\b(contact|reach out|get back|come back|follow up|email|call|try|ping|speak|talk|check back|revisit|circle back|ask)\b", re.IGNORECASE)
_PHRASE = re.compile(r"\b(?:(next)\s+(week|month|quarter|year)|in\s+(\d{1,2}|a|one|two|three|six)\s+(day|week|month)s?)\b", re.IGNORECASE)
_WORDS = {"a": 1, "one": 1, "two": 2, "three": 3, "six": 6}
_DAYS = {"day": 1, "week": 7, "month": 30, "quarter": 91, "year": 365}


def follow_up_date(text: str, today: Optional[date] = None) -> Optional[date]:
    """The date asked for, only when one sentence both asks to be contacted and says when."""
    for sentence in re.split(r"(?<=[.!?\n])\s+", text or ""):
        when = _PHRASE.search(sentence)
        if not when or not _REQUEST.search(sentence) or re.search(r"\b(don'?t|do not|never|stop)\b", sentence, re.IGNORECASE):
            continue
        if when.group(1):
            days = _DAYS[when.group(2).lower()]
        else:
            n = when.group(3).lower()
            days = (_WORDS.get(n) or int(n)) * _DAYS[when.group(4).lower()]
        return (today or date.today()) + timedelta(days=days)
    return None
