"""Verbs open to services (charon docs/contracts/sesh-tracker.md): served only when true."""

import pytest

import langkit
from langkit import Verb

VERBS = [Verb("tickets", "question", "read", "Tickets.", services=True),
         Verb("notes", "question", "read", "Notes.")]
EXAMPLES = ["tickets", "notes", "tickets open"]


def test_a_verb_open_to_services_says_so_and_no_other_changes():
    g = langkit.grammar("the test language", "One sentence.", VERBS, EXAMPLES)
    tickets, notes = g["verbs"]
    assert tickets == {"word": "tickets", "kind": "question", "effect": "read", "about": "Tickets.",
                       "services": True}
    assert notes == {"word": "notes", "kind": "question", "effect": "read", "about": "Notes."}


def test_services_is_true_or_false():
    with pytest.raises(ValueError, match="services"):
        Verb("tickets", "question", "read", "Tickets.", services="yes")
