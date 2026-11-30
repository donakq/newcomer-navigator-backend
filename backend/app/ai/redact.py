"""Remove identity numbers from a student's message before any model sees it (PRD: PII redaction).

Dates, form names (I-20, I-765) and ordinary numbers are kept: the assistant needs them.
"""

import re

MASK = "[REDACTED]"
PATTERNS = [
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),  # SSN
    re.compile(r"\bN\d{10}\b"),  # SEVIS ID
    re.compile(r"\bA-?\d{8,9}\b"),  # USCIS A-number
    re.compile(r"\b(?:IOE|EAC|WAC|LIN|SRC|NBC|MSC|YSC)\d{10}\b", re.IGNORECASE),  # USCIS receipt number
    re.compile(r"\b\d{11}\b|\b\d{9}[A-Z]\d\b"),  # I-94 number (numeric and new alphanumeric format)
    re.compile(r"\b[A-Z]{1,2}\d{7,8}\b"),  # passport number
    re.compile(r"\b\d{7}\b"),  # UW student ID
]


def redact(text: str) -> str:
    for pattern in PATTERNS:
        text = pattern.sub(MASK, text)
    return text
