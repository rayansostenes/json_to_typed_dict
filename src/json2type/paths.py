"""Value paths: `$` is the root, `/key` a field, `/*` an array item or map value,
and `[key=Value]` the variant selected by a tag.
"""

import re

ROOT = "$"
VARIANT_SEGMENT = re.compile(r"\[[^=\]]*=([^\]]*)\]")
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
