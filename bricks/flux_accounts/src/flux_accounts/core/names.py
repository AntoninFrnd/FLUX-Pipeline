"""Artist identifiers: built from the first and last name, never given twice.

A new artist gets FIRSTNAME_<initials of the last name>, upper case, without accents (ADR 0079): one letter per word
of the last name (Fresne-Roux -> FR, Colin -> C). When it is taken: the shortest free prefix of the last name
(ADAM_CO, ADAM_COM... ADR 0065), then the full last name with _1, _2... Existing artists keep their identifier.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

MAX_DISPLAY_NAME_LENGTH = 60

# Letters NFKD does not decompose into a base letter + accent.
_SPECIAL_LETTERS = str.maketrans(
    {
        "æ": "ae",
        "Æ": "AE",
        "œ": "oe",
        "Œ": "OE",
        "ø": "o",
        "Ø": "O",
        "ß": "ss",
        "đ": "d",
        "Đ": "D",
        "ł": "l",
        "Ł": "L",
    }
)
_NOT_IDENTIFIER_CHARACTER = re.compile(r"[^A-Z0-9]")
_WORD_SEPARATORS = re.compile(r"[\s\-'\u2019_.]+")


def normalize_name(name: object) -> str:
    """A stored artist name as compared everywhere: trimmed, upper case ("" for None)."""
    return str(name or "").strip().upper()


def ascii_upper(text: str) -> str:
    """Upper case without accents, A-Z and 0-9 only ("Élodie-Anne" -> "ELODIEANNE")."""
    decomposed = unicodedata.normalize("NFKD", (text or "").translate(_SPECIAL_LETTERS))
    plain = "".join(character for character in decomposed if not unicodedata.combining(character))
    return _NOT_IDENTIFIER_CHARACTER.sub("", plain.upper())


def make_user_id(first_name: str, last_name: str, taken: Iterable[str]) -> str:
    """The first free identifier for *first_name* *last_name*.

    *taken* holds every name already used: current artists and retired names, so a new artist never inherits someone
    else's history. Raises ValueError when a part has no usable letter or digit.
    """
    first = ascii_upper(first_name)
    last = ascii_upper(last_name)
    if not first or not last:
        raise ValueError("Prénom et nom requis (lettres ou chiffres).")

    used = {normalize_name(name) for name in taken}
    for suffix in _suffix_candidates(last_name, last):
        candidate = f"{first}_{suffix}"
        if candidate not in used:
            return candidate

    return _first_numbered(f"{first}_{last}", used)


def id_for_rename(first_name: str, last_name: str, current: str, taken: Iterable[str], own_old_names: set[str]) -> str:
    """The identifier artist *current* gets when renamed to *first_name* *last_name*.

    *current* and *own_old_names* (the retired names that point to *current*) do not block: the same person keeps
    ADAM_FR, or takes an old name of their own back. Without a last name: the first name alone (artists who never gave
    one), then _1, _2... when taken. Raises ValueError when the first name has no usable letter or digit.
    """
    used = {normalize_name(name) for name in taken} - {normalize_name(current)} - own_old_names
    if (last_name or "").strip():
        return make_user_id(first_name, last_name, used)

    first = ascii_upper(first_name)
    if not first:
        raise ValueError("Prénom requis (lettres ou chiffres).")
    if first not in used:
        return first
    return _first_numbered(first, used)


def clean_display_name(text: object) -> str:
    """A display first or last name: spaces collapsed, accents kept, bounded length."""
    return " ".join(str(text or "").split())[:MAX_DISPLAY_NAME_LENGTH]


def _suffix_candidates(last_name: str, last: str) -> list[str]:
    # The initials of each word first, then every prefix of the whole last name, shortest first.
    words = [ascii_upper(part) for part in _WORD_SEPARATORS.split(last_name or "")]
    initials = "".join(word[0] for word in words if word)
    prefixes = [last[:length] for length in range(1, len(last) + 1)]
    return [initials, *prefixes]


def _first_numbered(base: str, used: set[str]) -> str:
    index = 1
    while f"{base}_{index}" in used:
        index += 1
    return f"{base}_{index}"
