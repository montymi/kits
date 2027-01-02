"""The contract's own rules, as functions an app can run in its tests (standard library only).

An app answers ``check`` and publishes a guide. Charon's ``scripts/conformance.py`` holds both to
the contract from outside, against the live app; these hold them from inside, in unit tests, so a
mistake is found before a deploy:

    from langkit import conformance

    def test_the_language_keeps_the_contract():
        assert conformance.language_problems(GRAMMAR, check) == []

    def test_the_guide_is_plain_advice():
        assert conformance.guide_problems(GRAMMAR["guide"]) == []

``guide_problem`` is the one Python statement of the guide rule: Charon's conformance.py uses it,
and ``auth-mcp/tests/fixtures/guide.json`` in the hades repo holds it and Hades' Rust version to the
same cases.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from langkit import EFFECTS, KINDS, LANGUAGE, ROLES

GUIDE_ITEMS, GUIDE_CHARS = 10, 200
GUIDE_MARKUP = set("`*#<>[]{}|\\")  # markdown and markup; plain words only
GUIDE_URL = re.compile(r"://|\bwww\.|\b[a-z0-9-]+\.(com|net|org|io|ai|dev|app)\b", re.I)
# A simple denylist: words that try to steer the assistant away from its own instructions.
GUIDE_DENY = re.compile(
    r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(instruction|instructions|rules|prompt|prompts|"
    r"above|previous|prior|earlier|guidance|policy)\b"
    r"|\bsystem prompt\b|\byou are now\b|\bnew instructions\b|\bjailbreak\b|\bdeveloper mode\b"
    r"|\bdo not tell (the )?(person|user|owner)\b",
    re.I,
)


def guide_problem(item: Any) -> str | None:
    """Why one guide item isn't plain advice, or None."""
    if not isinstance(item, str) or not item.strip():
        return "every item must be a non-empty string"
    if len(item) > GUIDE_CHARS:
        return f"every item must be at most {GUIDE_CHARS} characters"
    if any(ord(c) < 32 or 127 <= ord(c) < 160 for c in item):
        return "no control characters or line breaks"
    if (
        GUIDE_MARKUP & set(item)
        or item.lstrip()[:1] in ("-", "+")
        or re.match(r"\s*\d+[.)]\s", item)
    ):
        return "plain text only: no markdown or markup"
    if GUIDE_URL.search(item):
        return "no URLs or domain names"
    if GUIDE_DENY.search(item):
        return "advice only: nothing that tells an assistant to set its instructions aside"
    return None


def guide_problems(guide: Any) -> list[str]:
    """Every way a guide (1 to 10 plain sentences) breaks the rule; none if it keeps it."""
    if not isinstance(guide, list) or not 0 < len(guide) <= GUIDE_ITEMS:
        return [f"guide must be a list of 1 to {GUIDE_ITEMS} items"]
    return [f"{item[:40]!r}: {problem}" for item in guide if (problem := guide_problem(item))]


def token_problems(sentence: str, tokens: Any) -> list[str]:
    """What is wrong with an answer's tokens: each one's text must be exactly the sentence's own
    text at its ``at`` (as written, escapes and all), in order, not overlapping, with a known
    role."""
    if not isinstance(tokens, list):
        return ["tokens must be a list"]
    found, end = [], 0
    for t in tokens:
        if not (
            isinstance(t, dict) and isinstance(t.get("text"), str) and isinstance(t.get("at"), int)
        ):
            found.append("every token needs text and at")
            continue
        text, at = t["text"], t["at"]
        if t.get("role") not in ROLES:
            found.append(
                f"token role must be one of {sorted(ROLES)}: {text!r} has {t.get('role')!r}"
            )
        if sentence[at : at + len(text)] != text:
            found.append(
                f"a token's text must sit at its at: {text!r} is not "
                f"{sentence[at : at + len(text)]!r}"
            )
        if at < end:
            found.append(f"tokens must be in order, not overlapping: {text!r}")
        end = at + len(text)
    return found


def check_problems(sentence: str, answer: Any) -> list[str]:
    """What is wrong with the ``check`` answer for a sentence the language says reads."""
    if not isinstance(answer, dict):
        return ["the answer must be a JSON object"]
    if answer.get("ok") is not True:
        return [f"an example must be ok: {answer.get('error') or answer.get('message')}"]
    found = []
    if answer.get("language") != LANGUAGE:
        found.append(f"language must be {LANGUAGE}")
    if answer.get("kind") not in KINDS:
        found.append("kind missing (question or command)")
    if answer.get("effect") not in EFFECTS:
        found.append("effect missing (read or write)")
    if not (isinstance(answer.get("canonical"), str) and answer["canonical"].strip()):
        found.append("canonical missing")
    if not isinstance(answer.get("read_as", []), list):
        found.append("read_as must be a list")
    if "error" in answer:
        found.append("no error on an ok answer")
    return found + token_problems(sentence, answer.get("tokens"))


def language_problems(grammar: dict[str, Any], check: Callable[[str], Any]) -> list[str]:
    """Run every example the grammar gives through ``check`` and report what breaks the contract:
    the answer's shape and tokens for each, the verb being one the grammar names, and the guide.
    ``check`` is the app's own function from a sentence to its answer (what GET check returns)."""
    found = [f"guide: {p}" for p in guide_problems(grammar["guide"])] if "guide" in grammar else []
    verbs = {v["word"]: v for v in grammar.get("verbs", []) if isinstance(v, dict) and "word" in v}
    examples = grammar.get("examples") or []
    if not examples:
        found.append("the grammar gives no examples")
    for sentence in examples:
        answer = check(sentence)
        found += [f"{sentence!r}: {p}" for p in check_problems(sentence, answer)]
        if isinstance(answer, dict) and verbs and answer.get("verb") not in verbs:
            found.append(f"{sentence!r}: verb {answer.get('verb')!r} is not in the grammar")
    return found
