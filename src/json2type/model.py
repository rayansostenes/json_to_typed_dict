"""Type definitions inferred from the records, and how they merge."""

import builtins
import enum
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from types import NoneType
from typing import Literal, Self, assert_never, cast

from json2type.formats import StringFormat
from json2type.layout import Layout
from json2type.options import Options
from json2type.paths import MAP_KEYS_SEGMENT, ROOT, field_name

class TypeEnum(enum.Enum):
    STRING = "string"
    INT = "int"
    FLOAT = "float"
    BOOL = "bool"
    NONE = "none"

    OBJECT = "object"
    ARRAY = "array"

    MAP = "map"

    ONE_OF = "one_of"
    TAGGED_UNION = "tagged_union"
    NEVER = "never"


@dataclass(kw_only=True)
class TypeDef:
    name: str = field(repr=False)
    type: TypeEnum


@dataclass(kw_only=True)
class LiteralTypeDef(TypeDef):
    type: Literal[
        TypeEnum.STRING, TypeEnum.INT, TypeEnum.FLOAT, TypeEnum.BOOL, TypeEnum.NONE
    ]

    @classmethod
    def from_type(cls, t: builtins.type, name: str) -> Self:
        # Constructing a dict with a list of tuples allows pytight to infer a narrower type
        # for the dict keys and values
        type_map = dict(  # noqa: C406
            (
                (str, TypeEnum.STRING),
                (int, TypeEnum.INT),
                (float, TypeEnum.FLOAT),
                (bool, TypeEnum.BOOL),
                (NoneType, TypeEnum.NONE),
            )
        )
        return cls(name=name, type=type_map[t])


@dataclass(kw_only=True)
class MaybeStringEnumDef(LiteralTypeDef):
    type: Literal[TypeEnum.STRING] = field(
        init=False, default=TypeEnum.STRING, repr=False
    )
    values: Counter[str]
    options: Options = field(repr=False, compare=False)
    is_open: bool = field(default=False, init=False)
    formats: set[StringFormat] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.formats = StringFormat.matching(self.values, field_name(self.name))
        self._open_if_not_enum_like()

    def merge(self, other: MaybeStringEnumDef) -> Self:
        self.formats &= other.formats
        self.values.update(other.values)
        self.is_open = self.is_open or other.is_open
        self._open_if_not_enum_like()
        return self

    def _open_if_not_enum_like(self) -> None:
        if len(self.values) > self.options.max_literal_values or not all(
            map(self.options.is_literal_like, self.values)
        ):
            self.is_open = True
        if self.is_open:
            self.values.clear()

    @property
    def format(self) -> StringFormat | None:
        return StringFormat.preferred(self.formats)


@dataclass(kw_only=True)
class ObjectDef(TypeDef):
    properties: dict[str, TypeDef]
    type: Literal[TypeEnum.OBJECT] = field(
        init=False, default=TypeEnum.OBJECT, repr=False
    )
    count: int = field(default=1, repr=False, init=False)
    keys_statistic: Counter[str] = field(
        default_factory=Counter[str], repr=False, init=False
    )

    def __post_init__(self) -> None:
        self.keys_statistic.update(self.keys)

    def merge(self, other: ObjectDef) -> Self:
        self.count += other.count
        self.keys_statistic.update(other.keys_statistic)
        for other_key, other_value in other.properties.items():
            if other_key in self.properties:
                self.properties[other_key] = merge_types(
                    self.properties[other_key], other_value
                )
            else:
                self.properties[other_key] = other_value
        return self

    @property
    def keys(self) -> set[str]:
        return set(self.properties.keys())

    @property
    def not_required_keys(self) -> set[str]:
        return {key for key in self.properties if self.keys_statistic[key] < self.count}


@dataclass(kw_only=True)
class MapDef(TypeDef):
    keys: MaybeStringEnumDef | None
    values: TypeDef
    type: Literal[TypeEnum.MAP] = field(init=False, default=TypeEnum.MAP, repr=False)

    def merge(self, other: MapDef) -> Self:
        if self.keys is None or other.keys is None:
            self.keys = self.keys or other.keys
        else:
            self.keys.merge(other.keys)
        self.values = merge_types(self.values, other.values)
        return self


@dataclass(kw_only=True)
class TaggedUnionDef(TypeDef):
    # Variant path -> object definition of that variant
    variants: dict[str, MapDef | ObjectDef]
    type: Literal[TypeEnum.TAGGED_UNION] = field(
        init=False, default=TypeEnum.TAGGED_UNION, repr=False
    )

    def merge(self, other: TaggedUnionDef) -> Self:
        for path, variant in other.variants.items():
            if path in self.variants:
                variant = cast(
                    MapDef | ObjectDef, merge_types(self.variants[path], variant)
                )
            self.variants[path] = variant
        return self


@dataclass(kw_only=True)
class ArrayDef(TypeDef):
    items: TypeDef
    type: Literal[TypeEnum.ARRAY] = field(
        init=False, default=TypeEnum.ARRAY, repr=False
    )


@dataclass(kw_only=True)
class OneOfDef(TypeDef):
    items: list[ArrayDef | LiteralTypeDef | MapDef | ObjectDef | TaggedUnionDef]
    type: TypeEnum = field(init=False, default=TypeEnum.ONE_OF, repr=False)


@dataclass(kw_only=True)
class NeverDef(TypeDef):
    name: str = "__never__"
    type: Literal[TypeEnum.NEVER] = TypeEnum.NEVER


def merge_types(a: TypeDef, b: TypeDef) -> TypeDef:
    if a.name != b.name and not isinstance(a, NeverDef) and not isinstance(b, NeverDef):
        raise TypeError(f"Cannot merge {a.name=} and {b.name=}")

    match (a, b):
        case [NeverDef(), value] | [value, NeverDef()]:
            return value
        case [MaybeStringEnumDef(), MaybeStringEnumDef()]:
            return a.merge(b)
        case [LiteralTypeDef(), LiteralTypeDef()]:
            if a.type == b.type:
                return LiteralTypeDef(
                    name=a.name,
                    type=a.type,
                )
            elif {a.type, b.type} == {TypeEnum.INT, TypeEnum.FLOAT}:
                return LiteralTypeDef(name=a.name, type=TypeEnum.FLOAT)
            else:
                return OneOfDef(items=[a, b], name=a.name)
        case [OneOfDef() as one_of, other] | [
            other,
            OneOfDef() as one_of,
        ] if not isinstance(other, OneOfDef):
            if isinstance(other, MaybeStringEnumDef):
                for item in one_of.items:
                    if isinstance(item, MaybeStringEnumDef):
                        item.merge(other)
                        return one_of
            elif isinstance(other, LiteralTypeDef):
                for item in one_of.items:
                    if item == other:
                        return one_of
            elif isinstance(other, ObjectDef):
                for item in one_of.items:
                    if isinstance(item, ObjectDef):
                        item.merge(other)
                        return one_of
            elif isinstance(other, TaggedUnionDef):
                for item in one_of.items:
                    if isinstance(item, TaggedUnionDef):
                        item.merge(other)
                        return one_of
            elif isinstance(other, MapDef):
                for item in one_of.items:
                    if isinstance(item, MapDef):
                        item.merge(other)
                        return one_of
            elif isinstance(other, ArrayDef):
                for item in one_of.items:
                    if isinstance(item, ArrayDef):
                        item.items = merge_types(item.items, other.items)
                        return one_of
            elif isinstance(other, TypeDef):  # pyright: ignore [reportUnnecessaryIsInstance]
                raise NotImplementedError()
            else:
                assert_never(other)

            return OneOfDef(items=[*one_of.items, other], name=one_of.name)
        case [ArrayDef(), ArrayDef()]:
            return ArrayDef(
                name=a.name,
                items=merge_types(a.items, b.items),
            )
        case [ObjectDef(), ObjectDef()]:
            return a.merge(b)
        case [TaggedUnionDef(), TaggedUnionDef()]:
            return a.merge(b)
        case [MapDef(), MapDef()]:
            return a.merge(b)
        case [OneOfDef(), OneOfDef()]:
            result = a
            for item in b.items:
                result = merge_types(result, item)
            return result
        case [
            (ArrayDef() | LiteralTypeDef() | MapDef() | ObjectDef() | TaggedUnionDef()),
            (ArrayDef() | LiteralTypeDef() | MapDef() | ObjectDef() | TaggedUnionDef()),
        ]:
            return OneOfDef(items=[a, b], name=a.name)
        case _:
            raise TypeError(f'Cannot merge "{a.type}" and "{b.type}"')


@dataclass(frozen=True)
class TypeBuilder:
    """Turns one record into a TypeDef, following the discovered layout."""

    layout: Layout
    options: Options

    def build(self, obj: object, name: str = ROOT) -> TypeDef:
        match obj:
            case str():
                return MaybeStringEnumDef(
                    name=name, values=Counter([obj]), options=self.options
                )
            case int() | float() | bool() | None:
                return LiteralTypeDef.from_type(type(obj), name)
            case dict():
                return self._build_object(cast(dict[str, object], obj), name)
            case list():
                items = NeverDef()
                for value in cast(list[object], obj):
                    items = merge_types(items, self.build(value, f"{name}/*"))
                return ArrayDef(name=name, items=items)
            case _:
                raise TypeError(f"Not a JSON value: {obj!r}")

    def _build_object(self, obj: dict[str, object], name: str) -> TypeDef:
        path = self.layout.object_path(obj, name)
        obj_def: MapDef | ObjectDef
        if path in self.layout.maps:
            values = NeverDef()
            for value in obj.values():
                values = merge_types(values, self.build(value, f"{path}/*"))
            keys = MaybeStringEnumDef(
                name=f"{path}/{MAP_KEYS_SEGMENT}",
                values=Counter(obj.keys()),
                options=self.options,
            )
            obj_def = MapDef(name=path, keys=keys if obj else None, values=values)
        else:
            obj_def = ObjectDef(
                name=path,
                properties={
                    key: self.build(value, f"{path}/{key}") for key, value in obj.items()
                },
            )
        if path == name:
            return obj_def
        return TaggedUnionDef(name=name, variants={path: obj_def})


def build_types(
    records: Iterable[object], layout: Layout, options: Options = Options()
) -> TypeDef:
    """Merge the type of every record into one TypeDef."""
    builder = TypeBuilder(layout, options)
    result: TypeDef = NeverDef()
    for record in records:
        result = merge_types(result, builder.build(record))
    return result
