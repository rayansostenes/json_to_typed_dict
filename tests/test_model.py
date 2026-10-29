from json2type import Layout, build_types
from json2type.formats import NumberFormat, StringFormat
from json2type.model import (
    ArrayDef,
    MapDef,
    MaybeStringEnumDef,
    NeverDef,
    NumberDef,
    ObjectDef,
    OneOfDef,
    TagDef,
    TaggedUnionDef,
    TypeDef,
    TypeEnum,
    merge_types,
)
from tests.records import UUIDS


def build(*records: object, layout: Layout | None = None) -> TypeDef:
    return build_types(records, layout or Layout())


def root_object(*records: object) -> ObjectDef:
    result = build(*records)
    assert isinstance(result, ObjectDef)
    return result


def test_missing_keys_are_not_required() -> None:
    result = root_object({"a": 1, "b": 1}, {"a": 2}, {"a": 3, "c": 1})

    assert result.count == 3
    assert result.not_required_keys == {"b", "c"}


def test_int_and_float_merge_to_float() -> None:
    result = root_object({"n": 1}, {"n": 1.5})

    assert result.properties["n"].type == TypeEnum.FLOAT


def test_mixed_values_make_a_one_of() -> None:
    result = root_object({"n": None}, {"n": 1}, {"n": None})

    assert isinstance(n := result.properties["n"], OneOfDef)
    assert [item.type for item in n.items] == [TypeEnum.NONE, TypeEnum.INT]


def test_string_values_keep_first_seen_order() -> None:
    result = root_object({"s": "b"}, {"s": "a"}, {"s": "b"}, {"s": "c"})

    assert isinstance(s := result.properties["s"], MaybeStringEnumDef)
    assert list(s.values) == ["b", "a", "c"]


def test_string_formats_must_hold_for_every_value() -> None:
    result = root_object({"id": UUIDS[0]}, {"id": UUIDS[1]}, {"other": UUIDS[0]})
    assert isinstance(ids := result.properties["id"], MaybeStringEnumDef)
    assert ids.format is StringFormat.UUID

    result = root_object({"id": UUIDS[0]}, {"id": "nope"})
    assert isinstance(ids := result.properties["id"], MaybeStringEnumDef)
    assert ids.format is None


def test_too_many_string_values_are_dropped() -> None:
    result = root_object(*({"s": f"v{i}"} for i in range(10)))

    assert isinstance(s := result.properties["s"], MaybeStringEnumDef)
    assert s.is_open
    assert not s.values


def test_empty_array_items_are_never() -> None:
    result = root_object({"items": []})

    assert result.properties["items"] == ArrayDef(name="$/items", items=NeverDef())


def test_array_items_merge() -> None:
    result = root_object({"items": [{"a": 1}, {"a": 2, "b": 3}]})

    assert isinstance(items := result.properties["items"], ArrayDef)
    assert isinstance(item := items.items, ObjectDef)
    assert item.not_required_keys == {"b"}


def test_layout_maps_become_map_defs() -> None:
    result = build(
        {"byId": {UUIDS[0]: 1}},
        {"byId": {UUIDS[1]: 2.5}},
        layout=Layout(maps={"$/byId"}),
    )

    assert isinstance(result, ObjectDef)
    assert isinstance(by_id := result.properties["byId"], MapDef)
    assert by_id.keys is not None and by_id.keys.format is StringFormat.UUID
    assert by_id.values.type == TypeEnum.FLOAT


def test_layout_tags_become_tagged_unions() -> None:
    result = build(
        {"type": "a", "x": 1},
        {"type": "b", "y": 1},
        {"type": "a", "x": 2},
        layout=Layout(discriminators={"$": "type"}),
    )

    assert isinstance(result, TaggedUnionDef)
    assert list(result.variants) == ["$[type=A]", "$[type=B]"]
    assert isinstance(a := result.variants["$[type=A]"], ObjectDef)
    assert a.count == 2
    assert a.not_required_keys == set()


def test_ints_become_literals_when_few_close_and_repeated() -> None:
    def level(values: list[int]) -> NumberDef:
        result = root_object(*({"level": value} for value in values))
        assert isinstance(n := result.properties["level"], NumberDef)
        return n

    assert level([1, 2, 3] * 10).is_literal
    assert not level([0, 32] * 10).is_literal  # far apart: counts, not codes
    assert not level([1, 2, 3] * 3).is_literal  # too few repeats
    assert not level([1] * 30).is_literal  # one value tells nothing


def test_unix_timestamps_need_a_time_like_key() -> None:
    result = root_object({"createdAt": 1761782400, "count": 1761782400, "ts": 1761782400123})

    assert isinstance(created := result.properties["createdAt"], NumberDef)
    assert created.format is NumberFormat.EPOCH_SECONDS
    assert isinstance(ts := result.properties["ts"], NumberDef)
    assert ts.format is NumberFormat.EPOCH_MILLIS
    assert isinstance(count := result.properties["count"], NumberDef)
    assert count.format is None


def test_non_string_tags_become_tag_defs() -> None:
    result = build(
        {"is_group": True, "members": [1]},
        {"is_group": False, "user": 1},
        layout=Layout(discriminators={"$": "is_group"}),
    )

    assert isinstance(result, TaggedUnionDef)
    assert list(result.variants) == ["$[is_group=IsGroupTrue]", "$[is_group=IsGroupFalse]"]
    assert isinstance(variant := result.variants["$[is_group=IsGroupTrue]"], ObjectDef)
    assert variant.properties["is_group"] == TagDef(
        name="$[is_group=IsGroupTrue]/is_group", type=TypeEnum.BOOL, values=[True]
    )


def test_untagged_union_variants_go_to_the_closest_key_set() -> None:
    layout = Layout(unions={"$": {"Text": frozenset({"text"}), "Url": frozenset({"url", "alt"})}})

    result = build({"text": "t"}, {"url": "u"}, {"url": "u", "alt": "a"}, layout=layout)

    assert isinstance(result, TaggedUnionDef)
    assert list(result.variants) == ["$[~=Text]", "$[~=Url]"]
    assert isinstance(url := result.variants["$[~=Url]"], ObjectDef)
    assert url.not_required_keys == {"alt"}


def test_merging_keeps_first_seen_order_across_one_ofs() -> None:
    a = build({"v": 1}, {"v": "s"})
    b = build({"v": None}, {"v": 2})
    assert isinstance(a, ObjectDef) and isinstance(b, ObjectDef)

    merged = merge_types(a, b)

    assert isinstance(merged, ObjectDef)
    assert isinstance(v := merged.properties["v"], OneOfDef)
    assert [item.kind for item in v.items] == ["number", "string", "none"]
