"""Canonical identifiers accept every ID the legacy validators accepted.

The three legacy regimes are boards (128 chars, no @ or +), reviews (128
chars, widest set), and workspace path segments (80 chars, no +). The
canonical stored form is the review set because it is a superset of the
board set, so no stored board or review ID becomes invalid.
"""

import pytest

from spec_workbench.identifiers import (
    IdentifierError,
    is_identifier,
    is_path_identifier,
    new_identifier,
    validate_identifier,
    validate_path_identifier,
)

STORED_VALID = [
    "a",
    "study-board",
    "a.b_c-d",
    "user@example.org",
    "a+b",
    "x" * 128,
]

STORED_INVALID = [
    "",
    "x" * 129,
    "a/b",
    "a\\b",
    "a b",
    "a:b",
    "ümlaut",
    None,
    42,
    b"bytes",
]

PATH_VALID = [
    "a",
    "study-board",
    "user@example.org",
    "x" * 80,
]

PATH_INVALID = [
    "",
    "x" * 81,
    "a+b",
    "a/b",
    "a b",
    None,
    42,
]


@pytest.mark.parametrize("value", STORED_VALID)
def test_stored_identifier_accepts_legacy_forms(value):
    assert is_identifier(value)
    assert validate_identifier(value, "item ID") == value


@pytest.mark.parametrize("value", STORED_INVALID)
def test_stored_identifier_rejects_nonconforming_values(value):
    assert not is_identifier(value)
    with pytest.raises(IdentifierError, match="Invalid item ID"):
        validate_identifier(value, "item ID")


@pytest.mark.parametrize("value", PATH_VALID)
def test_path_identifier_accepts_routed_forms(value):
    assert is_path_identifier(value)
    assert validate_path_identifier(value) == value


@pytest.mark.parametrize("value", PATH_INVALID)
def test_path_identifier_rejects_unrouted_forms(value):
    assert not is_path_identifier(value)
    with pytest.raises(IdentifierError):
        validate_path_identifier(value)


def test_dotdot_is_an_identifier_not_a_path_escape():
    # Legacy behaviour, preserved on purpose: pattern checks describe the
    # alphabet, and traversal defence stays in design.verify_path.
    assert is_identifier("..")
    assert is_path_identifier("..")


def test_generated_identifiers_are_valid_and_unique():
    generated = {new_identifier() for _ in range(100)}
    assert len(generated) == 100
    assert all(is_identifier(value) and is_path_identifier(value) for value in generated)
