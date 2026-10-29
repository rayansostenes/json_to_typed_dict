import pytest

from json2type import Layout, Options, discover_layout
from tests.records import UUIDS, alternating, events


def test_plain_records_need_no_layout() -> None:
    assert discover_layout([{"a": 1}, {"a": 2, "b": "x"}]) == Layout()


def test_tag_on_the_object_itself() -> None:
    records = alternating({"type": "text", "text": "t"}, {"type": "image", "url": "u"})

    assert discover_layout(records) == Layout(discriminators={"$": "type"})


def test_tag_outside_the_payload_that_changes_shape() -> None:
    assert discover_layout(events()) == Layout(discriminators={"$": "event_type"})


def test_many_event_types_whose_payloads_pool_into_a_wide_object() -> None:
    # 40 event types with 3 payload keys each: 120 keys once pooled, above the
    # TypedDict key limit, though no single event type comes close
    records = [
        {"event_type": f"event_{i % 40}", "payload": {f"e{i % 40}_{k}": k for k in range(3)}}
        for i in range(400)
    ]

    assert discover_layout(records) == Layout(discriminators={"$": "event_type"})


def test_tag_inside_arrays() -> None:
    records = alternating(
        {"content": [{"type": "text", "text": "t"}]},
        {"content": [{"type": "image", "url": "u"}]},
    )

    assert discover_layout(records) == Layout(discriminators={"$/content/*": "type"})


def test_nested_tags_split_variants_again() -> None:
    records = alternating(
        {"type": "queue", "operation": "enqueue", "content": "c"},
        {"type": "queue", "operation": "dequeue"},
        {"type": "user", "message": {"text": "m"}},
        count=90,
    )

    assert discover_layout(records) == Layout(
        discriminators={"$": "type", "$[type=Queue]": "operation"}
    )


@pytest.mark.parametrize(
    "records",
    [
        pytest.param(
            [{"kind": "a" if i % 2 else "b", "value": i} for i in range(60)],
            id="same shape for every value",
        ),
        pytest.param([{"kind": "a", "x": 1}, {"kind": "b", "y": 1}], id="too few records"),
        pytest.param(
            alternating({"title": "Hello world", "a": 1}, {"title": "Bye now", "b": 1}),
            id="values with spaces",
        ),
        pytest.param(
            alternating({"text": "x" * 65, "a": 1}, {"text": "y" * 65, "b": 1}),
            id="values too long",
        ),
        pytest.param(
            alternating({"zip": "84101", "a": 1}, {"zip": "80202", "b": 1}),
            id="values without letters",
        ),
        pytest.param(
            alternating(
                {"owner": "1eb82428-961f-4f9a-8f3d-00dab617a111", "a": 1},
                {"owner": "f42f0e2f-fe81-40a1-a31e-69a4a596148d", "b": 1},
            ),
            id="formatted values",
        ),
    ],
)
def test_no_tag(records: list[object]) -> None:
    assert discover_layout(records) == Layout()


def test_max_variants() -> None:
    assert discover_layout(events(), Options(max_variants=2)) == Layout()


def test_min_samples_per_variant() -> None:
    records = alternating({"type": "a", "x": 1}, {"type": "b", "y": 1}, count=8)

    assert discover_layout(records) == Layout(discriminators={"$": "type"})
    assert discover_layout(records, Options(min_samples_per_variant=5)) == Layout()


def test_min_split_gain() -> None:
    # The tag explains `a`/`b` but not `noise`: two thirds of the disorder
    records = [
        {"kind": "a" if i % 2 else "b", ("a" if i % 2 else "b"): 1}
        | ({"noise": 1} if i % 4 < 2 else {})
        for i in range(80)
    ]

    assert discover_layout(records) == Layout(discriminators={"$": "kind"})
    assert discover_layout(records, Options(min_split_gain=0.8)) == Layout()


@pytest.mark.parametrize(
    "keys",
    [
        pytest.param(UUIDS, id="uuids"),
        pytest.param(["claude-opus-5-5", "claude-haiku-5-5"], id="dashes"),
        pytest.param(["/a/b.md", "c d"], id="paths and spaces"),
    ],
)
def test_non_identifier_keys_make_a_map(keys: list[str]) -> None:
    records = [{"artifacts": {key: {"savedAt": 1} for key in keys}}]

    assert discover_layout(records) == Layout(maps={"$/artifacts"})


def test_dollar_keys_stay_fields() -> None:
    assert discover_layout([{"$schema": "s", "$type": "t"}]) == Layout()


def test_too_many_keys_make_a_map() -> None:
    records = [{"wide": {f"field{i}": i for i in range(65)}}]

    assert discover_layout(records) == Layout(maps={"$/wide"})
    assert discover_layout(records, Options(max_typed_dict_keys=65)) == Layout()


def test_key_limit_applies_after_tag_splitting() -> None:
    wide_a = {f"a{i}": i for i in range(40)}
    wide_b = {f"b{i}": i for i in range(40)}
    records = alternating({"type": "a"} | wide_a, {"type": "b"} | wide_b)

    assert discover_layout(records) == Layout(discriminators={"$": "type"})


def test_tags_are_found_inside_map_values() -> None:
    records = [
        {"byId": {UUIDS[0]: {"type": "a", "x": i}, UUIDS[1]: {"type": "b", "y": i}}}
        for i in range(30)
    ]

    assert discover_layout(records) == Layout(
        discriminators={"$/byId/*": "type"}, maps={"$/byId"}
    )


def test_rejects_iterators() -> None:
    with pytest.raises(TypeError, match="re-iterable"):
        discover_layout(iter([{"a": 1}]))
