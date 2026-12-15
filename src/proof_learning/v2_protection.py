"""Literal reserved-content checks shared by offline and runtime validation."""

from collections.abc import Iterable
import unicodedata


def protected_literals(public, private, *, include_alternatives=True):
    """Collect existing strings even from incomplete historical drafts."""
    for text in (public.get("prompt"), private.get("reference_proof")):
        if isinstance(text, str):
            yield text
    hints = private.get("hints")
    if isinstance(hints, list):
        for hint in hints:
            if isinstance(hint, dict) and isinstance(hint.get("text"), str):
                yield hint["text"]
    alternatives = private.get("alternatives")
    if include_alternatives and isinstance(alternatives, list):
        yield from (text for text in alternatives if isinstance(text, str))


def _normalized(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def contains_protected_text(fields: Iterable[str], protected: Iterable[str]) -> bool:
    """Detect embedded copies despite formatting changes. Equivalence needs review."""
    needles = {_normalized(text) for text in protected}
    needles.discard("")
    return any(needle in field for field in map(_normalized, fields) for needle in needles)
