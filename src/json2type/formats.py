import enum
import functools
import ipaddress
import re
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple


@functools.cache
def key_tokens(key: str) -> tuple[str, ...]:
    """Lowercase words of a key: createdAt, created_at, CREATED-AT -> created, at."""
    spaced = re.sub(r"([a-z0-9])([A-Z])|([A-Z])([A-Z][a-z])", r"\1\3 \2\4", key)
    return tuple(word.lower() for word in re.split(r"[^A-Za-z0-9]+", spaced) if word)


def is_hash_key(tokens: tuple[str, ...]) -> bool:
    return any(
        token in {"hash", "digest", "checksum", "md5"} or re.fullmatch(r"sha\d*", token)
        for token in tokens
    )


def is_time_key(tokens: tuple[str, ...]) -> bool:
    """createdAt, updated_at, startTime, timestamp, ts, expiryDate, epoch..."""
    time_words = {"time", "timestamp", "epoch", "date", "datetime", "ts"}
    return bool(tokens) and (tokens[-1] == "at" or any(t in time_words for t in tokens))


def is_ip_address(version: int) -> Callable[[str], bool]:
    def check(value: str) -> bool:
        try:
            return ipaddress.ip_address(value).version == version
        except ValueError:
            return False

    return check


class Spec(NamedTuple):
    pattern: str
    annotation: str
    flags: int = 0
    # When set, the format also requires the field name's words to match
    key_check: Callable[[tuple[str, ...]], bool] | None = None
    check: Callable[[str], bool] | None = None


class StringFormat(enum.Enum):
    """Kinds of strings, in order of preference when several match."""

    regex: re.Pattern[str]
    annotation: str
    key_check: Callable[[tuple[str, ...]], bool] | None
    check: Callable[[str], bool] | None

    UUID = Spec(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        "uuid.UUID",
        re.IGNORECASE,
    )
    DATETIME = Spec(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})?",
        "datetime.datetime",
    )
    DATE = Spec(r"\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])", "datetime.date")
    # No stdlib URL value type: rendered as a NewType over str
    URL = Spec(r"[a-z][a-z0-9+.-]*://[^\s/?#]+[^\s]*", "UrlStr", re.IGNORECASE)
    EMAIL = Spec(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", "EmailStr", re.IGNORECASE)
    IPV4 = Spec(r"[\d.]{7,15}", "ipaddress.IPv4Address", check=is_ip_address(4))
    IPV6 = Spec(
        r"[0-9a-f:.]*:[0-9a-f:.]*", "ipaddress.IPv6Address", re.IGNORECASE,
        check=is_ip_address(6),
    )
    # Absolute or explicitly relative POSIX paths within NAME_MAX and PATH_MAX
    PATH = Spec(
        r"(?=[^\n]{1,4096}\Z)(~|\.{1,2})?(/|(/[^/\0\n]{1,255})+/?)", "pathlib.Path"
    )
    # Hex digests (MD5, SHA-1, SHA-256, SHA-512) in a field named like one
    HASH = Spec(
        r"[0-9a-f]{32}|[0-9a-f]{40}|[0-9a-f]{64}|[0-9a-f]{128}",
        "HashStr",
        re.IGNORECASE,
        key_check=is_hash_key,
    )
    SEMVER = Spec(
        r"v?\d+\.\d+\.\d+(-[0-9a-z.-]+)?(\+[0-9a-z.-]+)?", "SemVerStr", re.IGNORECASE
    )
    # ISO 8601 durations such as P3D or PT1H30M
    DURATION = Spec(
        r"P(?=.)(\d+Y)?(\d+M)?(\d+W)?(\d+D)?(T(?=\d)(\d+H)?(\d+M)?(\d+(\.\d+)?S)?)?",
        "IsoDurationStr",
    )
    NUMERIC = Spec(r"-?\d+(\.\d+)?", "NumericStr")

    def __init__(self, *fields: Any) -> None:
        spec = Spec(*fields)
        self.regex = re.compile(spec.pattern, spec.flags)
        self.annotation = spec.annotation
        self.key_check = spec.key_check
        self.check = spec.check

    @property
    def base(self) -> str:
        return "str"

    def accepts_key(self, key: str | None) -> bool:
        return self.key_check is None or (
            key is not None and self.key_check(key_tokens(key))
        )

    def accepts(self, value: str) -> bool:
        return bool(self.regex.fullmatch(value)) and (
            self.check is None or self.check(value)
        )

    @property
    def module(self) -> str | None:
        return module_of(self.annotation)

    @property
    def declaration(self) -> str:
        return f"{self.annotation} = NewType({self.annotation!r}, {self.base})"

    @classmethod
    def matching(cls, values: Iterable[str], key: str | None) -> set[StringFormat]:
        candidates = {fmt for fmt in cls if fmt.accepts_key(key)}
        for value in values:
            candidates &= matching_value(value)
        return candidates

    @classmethod
    def preferred(cls, formats: set[StringFormat]) -> StringFormat | None:
        return min(formats, key=list(cls).index, default=None)


@functools.lru_cache(maxsize=1 << 16)
def matching_value(value: str) -> frozenset[StringFormat]:
    """Formats `value` has, whatever its key: values repeat a lot."""
    return frozenset(fmt for fmt in StringFormat if fmt.accepts(value))


class NumberFormat(enum.Enum):
    """Unix timestamps, recognized by range in fields named like a time."""

    minimum: float
    maximum: float
    annotation: str

    # 2001-09-09 to 2286-11-20
    EPOCH_SECONDS = (1e9, 1e10, "EpochSeconds")
    EPOCH_MILLIS = (1e12, 1e13, "EpochMillis")

    def __init__(self, minimum: float, maximum: float, annotation: str) -> None:
        self.minimum = minimum
        self.maximum = maximum
        self.annotation = annotation

    @property
    def base(self) -> str:
        return "float"

    @property
    def module(self) -> str | None:
        return None

    @property
    def declaration(self) -> str:
        return f"{self.annotation} = NewType({self.annotation!r}, {self.base})"

    @classmethod
    def matching(cls, value: float, key: str | None) -> set[NumberFormat]:
        if key is None or not is_time_key(key_tokens(key)):
            return set()
        return {fmt for fmt in cls if fmt.minimum <= value < fmt.maximum}

    @classmethod
    def preferred(cls, formats: set[NumberFormat]) -> NumberFormat | None:
        return min(formats, key=list(cls).index, default=None)


type Format = StringFormat | NumberFormat

ALL_FORMATS: tuple[Format, ...] = (*StringFormat, *NumberFormat)


def module_of(annotation: str) -> str | None:
    module, sep, _ = annotation.rpartition(".")
    return module if sep else None
