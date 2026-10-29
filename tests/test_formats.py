import pytest

from json2type.formats import StringFormat
from tests.records import SHA256, UUIDS


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (UUIDS, StringFormat.UUID),
        (["2025-09-09T01:59:18.024485+00:00", "2025-09-09T01:59:18Z"], StringFormat.DATETIME),
        (["https://example.com/a?b=1", "git+ssh://host/repo"], StringFormat.URL),
        (["/Users/me/My Documents/a.md", "~/x", "../a/b/", "/"], StringFormat.PATH),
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
