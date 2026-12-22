r"""Houdini style patterns of the Flows (01_ARCHITECTURE §11, 00_LOGIQUE n°12).

  pattern := word { space word }      word := [ "^" | "!" ] glob   (^ or ! = exclusion)
  glob    := ( char | "*" | "**" | "?" | "[" set "]" | "/" )+

"*" = 0 or more chars except "/", "**" crosses "/", "?" = one char except "/",
"[abc]" "[a-z]" "[!abc]". No escaping in V1 ("* ? [" are forbidden in Windows names).
Case insensitive unless case_sensitive. A word without "/" matches the basename,
with "/" the whole relative path (in "/", "\" is normalised).
Words are evaluated left to right on a set S: inclusive = S += matches, exclusive
= S -= matches; when the first word is exclusive, S starts from everything.
An empty pattern keeps nothing. Bad syntax raises PatternError (E_PARAM_INVALID).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from re import Pattern as RePattern

ERROR_CODE = "E_PARAM_INVALID"


class PatternError(ValueError):
    """The pattern text is malformed. ``message`` is shown to the artist (French)."""

    code = ERROR_CODE

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Word:
    """One word of a pattern, compiled."""

    text: str
    exclude: bool
    on_path: bool  # the glob holds a "/": match the whole path, else the basename
    regex: RePattern[str]

    def matches(self, name: str) -> bool:
        """True when the glob of this word covers *name*, excluded or not."""
        target = name.replace("\\", "/")
        if not self.on_path:
            target = target.rsplit("/", 1)[-1]
        return self.regex.fullmatch(target) is not None


def compile_pattern(text: str, case_sensitive: bool = False) -> list[Word]:
    """Parse ``text`` into words. Raises PatternError on bad syntax."""
    flags = 0 if case_sensitive else re.IGNORECASE
    words: list[Word] = []
    for raw in str(text or "").split():
        exclude = raw[0] in "^!"
        glob = raw[1:] if exclude else raw
        if not glob:
            raise PatternError(f"`{raw}` seul ne designe rien : ecris par exemple `{raw}*_tmp*`.")
        if glob[0] in "^!":
            raise PatternError(f"Double exclusion `{raw}`.")
        try:
            regex = re.compile(_glob_to_regex(glob), flags)
        except re.error as exc:  # e.g. a reversed range "[z-a]"
            raise PatternError(f"Ensemble invalide dans `{raw}` : {exc.msg}.") from exc
        words.append(Word(raw, exclude, "/" in glob, regex))
    return words


def check_pattern(text: str) -> str | None:
    """None when ``text`` is a valid pattern, else the French message (validator)."""
    try:
        compile_pattern(text)
    except PatternError as exc:
        return exc.message
    return None


def filter_names(text: str, names: Iterable[str], case_sensitive: bool = False) -> list[str]:
    """Names kept by the pattern, in input order (duplicates kept as given)."""
    items = list(names)
    kept = mask(text, items, case_sensitive)
    return [name for name, keep in zip(items, kept, strict=True) if keep]


def mask(text: str, names: Iterable[str], case_sensitive: bool = False) -> list[bool]:
    """One bool per name: kept by the pattern or not."""
    words = compile_pattern(text, case_sensitive)
    items = [str(n) for n in names]
    if not words:
        return [False] * len(items)
    kept = [words[0].exclude] * len(items)
    for word in words:
        for idx, name in enumerate(items):
            if kept[idx] == (not word.exclude):
                continue  # already in the state this word would put it in
            if word.matches(name):
                kept[idx] = not word.exclude
    return kept


def matches(text: str, name: str, case_sensitive: bool = False) -> bool:
    """True when the pattern keeps *name*."""
    return bool(filter_names(text, [name], case_sensitive))


def _glob_to_regex(glob: str) -> str:
    out: list[str] = []
    i, n = 0, len(glob)
    while i < n:
        c = glob[i]
        if c == "*":
            if i + 1 < n and glob[i + 1] == "*":
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            end = glob.find("]", i + 1)
            out.append(_set_to_regex(glob, i, end))
            i = end
        elif c == "]":
            raise PatternError(f"Crochet `]` sans `[` dans `{glob}`.")
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


def _set_to_regex(glob: str, start: int, end: int) -> str:
    """The "[...]" that opens at *start* and closes at *end* (-1 when it never does)."""
    # No escaping in V1: "[]" and "[!]" are refused, not read as shell globs do.
    if end == -1:
        raise PatternError(f"Crochet non ferme dans `{glob}`.")
    body = glob[start + 1 : end]
    negate = body.startswith("!")
    if negate:
        body = body[1:]
    if not body:
        raise PatternError(f"Ensemble vide `[]` dans `{glob}`.")
    if "/" in body:
        raise PatternError(f"Un ensemble `[...]` ne peut pas contenir `/` (`{glob}`).")

    chars = ""
    for char in body:
        chars += "\\" + char if char in "\\^[]" else char
    return "[" + ("^/" if negate else "") + chars + "]"
