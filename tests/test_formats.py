import pytest

from json2type.formats import NumberFormat, StringFormat, key_tokens
from tests.records import SHA256, UUIDS


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (UUIDS, StringFormat.UUID),
        (["2025-09-09T01:59:18.024485+00:00", "2025-09-09T01:59:18Z"], StringFormat.DATETIME),
        (["https://example.com/a?b=1", "git+ssh://host/repo"], StringFormat.URL),
        (["/Users/me/My Documents/a.md", "~/x", "../a/b/", "/"], StringFormat.PATH),
        (["2026-09-01", "1999-12-31"], StringFormat.DATE),
        (["a@b.co", "first.last+tag@mail.example.org"], StringFormat.EMAIL),
        (["10.0.0.1", "255.255.255.255"], StringFormat.IPV4),
        (["::1", "2001:db8::8a2e:370:7334"], StringFormat.IPV6),
        (["1.2.3", "v2.0.76-beta.1+build.5"], StringFormat.SEMVER),
        (["P3D", "PT1H30M", "P1Y2M10DT2H30M"], StringFormat.DURATION),
        (["84101", "-1.5"], StringFormat.NUMERIC),
    ],
)
def test_detects_format(values: list[str], expected: StringFormat) -> None:
    assert StringFormat.matching(values, key="field") == {expected}


@pytest.mark.parametrize(
    "values",
    [
        [UUIDS[0], "not-a-uuid"],
        ["text/plain", "docs/design/agents.md"],
        ["/9j/" + "A" * 300],  # base64 JPEG: segment longer than NAME_MAX
        ["/" + "a" * 4096],  # longer than PATH_MAX
        ["/two\nlines"],
        ["2026-13-01"],
        ["256.1.1.1"],
        ["12:30"],
        ["P", "PT"],
    ],
)
def test_rejects_values(values: list[str]) -> None:
    assert StringFormat.matching(values, key="field") == set()


@pytest.mark.parametrize("key", ["fileHash", "sha256", "requestDigest", "checksum"])
def test_hash_needs_a_hash_like_key(key: str) -> None:
    assert StringFormat.matching([SHA256], key=key) == {StringFormat.HASH}


@pytest.mark.parametrize("key", ["name", None])
def test_hex_without_hash_key_is_not_a_hash(key: str | None) -> None:
    assert StringFormat.matching([SHA256], key=key) == set()


def test_preferred_follows_declaration_order() -> None:
    both = {StringFormat.PATH, StringFormat.UUID}

    assert StringFormat.preferred(both) is StringFormat.UUID
    assert StringFormat.preferred(set()) is None


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("createdAt", 1761782400, {NumberFormat.EPOCH_SECONDS}),
        ("updated_at", 1761782400.5, {NumberFormat.EPOCH_SECONDS}),
        ("timestamp", 1761782400123, {NumberFormat.EPOCH_MILLIS}),
        ("chat", 1761782400, set[NumberFormat]()),
        ("createdAt", 42, set[NumberFormat]()),
        (None, 1761782400, set[NumberFormat]()),
    ],
)
def test_number_formats(key: str | None, value: float, expected: set[NumberFormat]) -> None:
    assert NumberFormat.matching(value, key) == expected


@pytest.mark.parametrize(
    ("key", "tokens"),
    [
        ("createdAt", ("created", "at")),
        ("created_at", ("created", "at")),
        ("created-at", ("created", "at")),
        ("CreatedAt", ("created", "at")),
        ("CREATED_AT", ("created", "at")),
        ("HTTPServerTime", ("http", "server", "time")),
        ("sha256Hash", ("sha256", "hash")),
    ],
)
def test_key_tokens(key: str, tokens: tuple[str, ...]) -> None:
    assert key_tokens(key) == tokens


def test_key_gates_match_whole_words() -> None:
    assert StringFormat.matching([SHA256], key="rehashed") == set()
    assert NumberFormat.matching(1761782400, "updated") == set()
