import enum
import re
from collections.abc import Iterable


class StringFormat(enum.Enum):
    regex: re.Pattern[str]
    annotation: str
    # When set, the format also requires the field name to match
    key_regex: re.Pattern[str] | None

    UUID = (
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        re.IGNORECASE,
        "uuid.UUID",
    )
    DATETIME = (
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})?",
        0,
        "datetime.datetime",
    )
    # No stdlib URL value type: rendered as a NewType over str
    URL = (r"[a-z][a-z0-9+.-]*://[^\s/?#]+[^\s]*", re.IGNORECASE, "UrlStr")
    # Absolute or explicitly relative POSIX paths within NAME_MAX and PATH_MAX
    PATH = (
        r"(?=[^\n]{1,4096}\Z)(~|\.{1,2})?(/|(/[^/\0\n]{1,255})+/?)",
        0,
        "pathlib.Path",
    )
    # Hex digests (MD5, SHA-1, SHA-256, SHA-512) in a field named like one
    HASH = (
        r"[0-9a-f]{32}|[0-9a-f]{40}|[0-9a-f]{64}|[0-9a-f]{128}",
        re.IGNORECASE,
        "HashStr",
        r"hash|sha\d*|digest|checksum",
    )

    def __init__(
        self, pattern: str, flags: int, annotation: str, key_pattern: str | None = None
    ) -> None:
        self.regex = re.compile(pattern, flags)
        self.annotation = annotation
        self.key_regex = re.compile(key_pattern, re.IGNORECASE) if key_pattern else None

    def accepts_key(self, key: str | None) -> bool:
        return self.key_regex is None or (
            key is not None and bool(self.key_regex.search(key))
        )

    @property
    def module(self) -> str | None:
        module, sep, _ = self.annotation.rpartition(".")
        return module if sep else None

    @property
    def declaration(self) -> str:
        return f"{self.annotation} = NewType({self.annotation!r}, str)"

    @classmethod
    def matching(cls, values: Iterable[str], key: str | None) -> set[StringFormat]:
        candidates = {fmt for fmt in cls if fmt.accepts_key(key)}
        for value in values:
            candidates = {fmt for fmt in candidates if fmt.regex.fullmatch(value)}
        return candidates

    @classmethod
    def preferred(cls, formats: set[StringFormat]) -> StringFormat | None:
        """The first format in declaration order, when several match."""
        return min(formats, key=list(cls).index, default=None)
