"""Canonical identifier rules for boards, reviews, items, and operations.

Three regimes exist in the legacy code and this module preserves each one
exactly, so stored data stays valid and URL routing keeps its current
contract:

- Stored identifiers (boards and reviews): 1 to 128 characters from
  letters, digits, and ``_ . @ + -``. The review validator already accepts
  the widest legacy set, so it is the canonical stored form.
- Path identifiers (URL segments and CLI identity flags): 1 to 80
  characters, without ``+``. This matches the workspace router and the CLI
  ``--identity`` check.

Path safety is not this module's job. ``..`` passes both patterns, as it
did under the legacy validators. Traversal defence lives in
``design.verify_path`` and in URL encoding at the HTTP layer.
"""

import re
from uuid import uuid4

IDENTIFIER = re.compile(r"[A-Za-z0-9_.@+-]{1,128}\Z")
PATH_IDENTIFIER = re.compile(r"[A-Za-z0-9_.@-]{1,80}\Z")


class IdentifierError(ValueError):
    """An identifier does not match the canonical stored or path form."""


def _valid(pattern: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def is_identifier(value: object) -> bool:
    """True when ``value`` is a valid stored identifier."""
    return _valid(IDENTIFIER, value)


def is_path_identifier(value: object) -> bool:
    """True when ``value`` is valid as a URL path segment or CLI identity."""
    return _valid(PATH_IDENTIFIER, value)


def validate_identifier(value: object, label: str = "identifier") -> str:
    """Return ``value`` when it is a valid stored identifier, else raise."""
    if not is_identifier(value):
        raise IdentifierError(f"Invalid {label}")
    return value  # type: ignore[return-value]


def validate_path_identifier(value: object, label: str = "identifier") -> str:
    """Return ``value`` when it is a valid path identifier, else raise."""
    if not is_path_identifier(value):
        raise IdentifierError(f"Invalid {label}")
    return value  # type: ignore[return-value]


def new_identifier() -> str:
    """Return a fresh identifier, matching the legacy uuid4 hex form."""
    return uuid4().hex
