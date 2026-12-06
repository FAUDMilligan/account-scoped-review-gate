"""Plain-language wording for flags and user notices (NFR-06), plus a readability proxy.

``reading_grade`` is a rough Flesch-Kincaid grade estimate. It is an automated
proxy only. NFR-06 also calls for a comprehension check with non-technical
reviewers, which this prototype has NOT done (see README, "Known limitations").
"""
from __future__ import annotations

import re

from .models import Action, FlagCode

FLAG_TEMPLATES = {
    FlagCode.UNCITED_CLAIM:
        "The AI made a statement with no source: \"{text}\". Check it against the evidence before you rely on it.",
    FlagCode.UNRESOLVABLE_CITATION:
        "The AI pointed to evidence {ids} that is not part of this case. Do not rely on that statement.",
    FlagCode.UNSUPPORTED_QUOTE:
        "The AI quoted words that do not appear in the evidence it cited ({ids}). Check the original.",
    FlagCode.CROSS_CASE_LEAK:
        "The AI draft mentions details that belong to a different case ({terms}). Do not use this draft.",
    FlagCode.CONTRADICTION:
        "The evidence does not agree with itself: {detail}. The AI did not pick a side. A person must decide.",
    FlagCode.MISSING_EVIDENCE:
        "Evidence needed for this recommendation is missing: {detail}. Do not assume the answer.",
    FlagCode.LOW_CONFIDENCE:
        "The AI is not very sure about this draft (confidence {confidence}). Read the evidence yourself.",
    FlagCode.IRREVERSIBLE_ON_WEAK_EVIDENCE:
        "The AI suggests {action}, which cannot easily be undone, but the evidence has problems. Take extra care.",
    FlagCode.PROVIDER_FAILURE:
        "The AI could not produce a draft. This case needs a full manual review.",
    FlagCode.RESOLVED_DISCREPANCY:
        "An earlier mismatch ({detail}) was settled by a later identity check.",
}

ACTION_LABEL = {
    Action.NO_ACTION: "no action",
    Action.WARN: "a warning",
    Action.SUSPEND_7D: "a 7-day suspension",
    Action.BAN: "a permanent ban",
    Action.REFER_LE: "a referral to law enforcement",
}


def flag_message(code: FlagCode, **kw) -> str:
    return FLAG_TEMPLATES[code].format(**kw)


def notice_for_reported_user(action: Action) -> str:
    return {
        Action.NO_ACTION: "We reviewed a report about your account and took no action.",
        Action.WARN: "We reviewed a report about your account. This is a warning. "
                     "Please follow our community rules.",
        Action.SUSPEND_7D: "We reviewed a report about your account. "
                           "Your account is suspended for 7 days. You can ask for a review.",
        Action.BAN: "We reviewed a report about your account. "
                    "Your account is closed. You can ask for a review.",
        Action.REFER_LE: "We reviewed a report about your account and are required to share "
                         "some information with the authorities.",
    }[action]


def notice_for_reporter(action: Action) -> str:
    if action is Action.NO_ACTION:
        return "Thank you for your report. A person reviewed it and no action was needed."
    return "Thank you for your report. A person reviewed it and we took action."


# ---- readability proxy -------------------------------------------------------
def _syllables(word: str) -> int:
    word = word.lower()
    word = re.sub(r"[^a-z]", "", word)
    if not word:
        return 0
    groups = re.findall(r"[aeiouy]+", word)
    n = len(groups)
    if word.endswith("e") and not word.endswith("le") and n > 1:
        n -= 1
    return max(n, 1)


def reading_grade(text: str) -> float:
    sentences = [s for s in re.split(r"[.!?]+", text) if s.strip()]
    words = re.findall(r"[A-Za-z']+", text)
    if not sentences or not words:
        return 0.0
    syl = sum(_syllables(w) for w in words)
    return 0.39 * (len(words) / len(sentences)) + 11.8 * (syl / len(words)) - 15.59
