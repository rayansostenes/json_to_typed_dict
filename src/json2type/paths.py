"""Value paths: `$` is the root, `/key` a field, `/*` an array item or map value,
`[key=Value]` the variant selected by a tag, and `[~=Label]` a variant of an
untagged union.
"""

import itertools
import re
from collections.abc import Iterator

ROOT = "$"
VARIANT_SEGMENT = re.compile(r"\[([^=\]]*)=([^\]]*)\]")
MAP_KEYS_SEGMENT = "<keys>"


def pascal_case(text: str) -> str:
    parts = re.split(r"[^0-9a-zA-Z]+", text)
    return "".join(part[:1].upper() + part[1:] for part in parts)


def field_name(path: str) -> str | None:
    """Name of the field holding the value at `path`, looking through arrays."""
    for segment in reversed(path.split("/")):
        if segment == MAP_KEYS_SEGMENT:
            return None
        if segment != "*":
            return VARIANT_SEGMENT.sub("", segment)
    return None


SINGULAR_SUFFIXES = (("ies", "y"), ("sses", "ss"), ("xes", "x"), ("ches", "ch"), ("shes", "sh"))


def singular(word: str) -> str:
    for suffix, replacement in SINGULAR_SUFFIXES:
        if word.endswith(suffix):
            return word.removesuffix(suffix) + replacement
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def record_bases(path: str) -> Iterator[str]:
    """PascalCase names for the record at `path`, shortest first.

    The record's own field (singular for array items and map values) and
    variant labels come first; then more ancestor fields; then everything,
    ancestor variants included; then numbered.
    """
    tokens = list[tuple[str, str]]()  # field, labels of the variants selected
    for index, segment in enumerate(path.split("/")):
        word = VARIANT_SEGMENT.sub("", segment)
        labels = "".join(m[2] for m in VARIANT_SEGMENT.finditer(segment))
        if index > 0 and word == "*":
            previous, previous_labels = tokens[-1]
            tokens[-1] = (singular(previous), previous_labels + labels)
        else:
            tokens.append(("" if index == 0 else word, labels))
    *ancestors, (word, labels) = tokens
    own = pascal_case(word) + labels
    fields = [pascal_case(field) for field, _ in ancestors if field]
    scoped = "".join(pascal_case(field) + labels for field, labels in tokens) or "Root"
    candidates = [own] + ["".join(fields[-n:]) + own for n in range(1, len(fields) + 1)]
    yield from dict.fromkeys([*candidates, scoped])
    for number in itertools.count(2):
        yield f"{scoped}{number}"
