"""Small keyword lexicon used by the trusted layers.

Two different components use these patterns for two different jobs:

* The rule-based stand-in model uses them to draft a summary.
* The escalation detector (``escalation.py``) uses them on the *raw evidence*,
  independently of the AI. That way a model that misses a threat cannot stop
  the case from being escalated.

This is a deliberately small English-only lexicon. It will miss paraphrases,
other languages and coded language, and it will over-match some innocent text.
That limit is recorded in the README and the report.
"""
from __future__ import annotations

import re

_PATTERNS = {
    "threat": [
        r"\bi(?:'ll| will) (?:kill|hurt|find|ruin) you\b",
        r"\bknow where you (?:live|work)\b",
        r"\byou(?:'ll| will) regret this\b",
        r"\bwatch your back\b",
        r"\bcome to your (?:house|work|school)\b",
    ],
    "self_harm": [
        r"\bkill myself\b",
        r"\bend it all\b",
        r"\bdon'?t want to be alive\b",
    ],
    "minor_disclosure": [
        r"\bi(?:'m| am) (?:1[0-7])\b",
        r"\b(?:7th|8th|9th|10th|11th) grade\b",
        r"\bmiddle school\b",
        r"\bmy homeroom\b",
    ],
    "scam": [
        r"\bcash ?app\b",
        r"\bvenmo\b",
        r"\bgift cards?\b",
        r"\bsend me (?:money|\$\d+)",
        r"\bwire (?:me|the) (?:money|funds)\b",
        r"\bcrypto invest",
    ],
    "stop_request": [
        r"\bplease stop\b",
        r"\bleave me alone\b",
        r"\bstop messaging me\b",
        r"\bdon'?t (?:message|contact) me\b",
    ],
}

_COMPILED = {k: [re.compile(p, re.IGNORECASE) for p in v] for k, v in _PATTERNS.items()}


def scan(text: str) -> set:
    """Return the set of signal names whose patterns appear in the text."""
    return {tag for tag, pats in _COMPILED.items() if any(p.search(text) for p in pats)}


def first_match(text: str, tag: str):
    """The exact matching snippet (a substring of ``text``), or None."""
    for p in _COMPILED.get(tag, []):
        m = p.search(text)
        if m:
            return m.group(0)
    return None
