from json2type import Layout, build_types
from json2type.formats import StringFormat
from json2type.model import (
    ArrayDef,
    LiteralTypeDef,
    MapDef,
    MaybeStringEnumDef,
    NeverDef,
    ObjectDef,
    OneOfDef,
    TaggedUnionDef,
    TypeDef,
    TypeEnum,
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

    assert result.properties["n"] == LiteralTypeDef(name="$/n", type=TypeEnum.FLOAT)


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
    assert by_id.values == LiteralTypeDef(name="$/byId/*", type=TypeEnum.FLOAT)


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
