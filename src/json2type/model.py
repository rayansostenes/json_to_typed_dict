"""Type definitions inferred from the records, and how they merge."""

import copy
import dataclasses
import enum
import functools
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Self, cast

from json2type.formats import NumberFormat, StringFormat
from json2type.layout import Layout, TagValue, tag_keys
from json2type.options import Options
from json2type.parallel import Workers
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


# Definitions of the same kind merge into one; different kinds form a OneOfDef
KIND_BY_TYPE = {TypeEnum.INT: "number", TypeEnum.FLOAT: "number"}


@dataclass(kw_only=True)
class TypeDef:
    name: str = field(repr=False)
    type: TypeEnum

    @property
    def kind(self) -> str:
        return KIND_BY_TYPE.get(self.type, self.type.value)

    def merge(self, other: TypeDef) -> TypeDef:
        """Merge a definition of the same kind and name, possibly in place."""
        return self


@dataclass(kw_only=True)
class LiteralTypeDef(TypeDef):
    """A bool or None."""


@dataclass(kw_only=True)
class TagDef(TypeDef):
    """The field selecting a tagged union's variant: always a Literal."""

    values: list[TagValue]

    @classmethod
    def of(cls, value: TagValue, name: str) -> Self:
        match value:
            case bool():
                type_ = TypeEnum.BOOL
            case int():
                type_ = TypeEnum.INT
            case str():
                type_ = TypeEnum.STRING
        return cls(name=name, type=type_, values=[value])

    @property
    def kind(self) -> str:
        return "tag"

    def merge(self, other: TypeDef) -> Self:
        assert isinstance(other, TagDef)
        self.values += [value for value in other.values if value not in self.values]
        return self


@dataclass(kw_only=True)
class MaybeStringEnumDef(TypeDef):
    type: TypeEnum = field(init=False, default=TypeEnum.STRING, repr=False)
    values: Counter[str]
    options: Options = field(repr=False, compare=False)
    is_open: bool = field(default=False, init=False)
    formats: set[StringFormat] = field(init=False, repr=False)
    sample: str | None = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self.formats = StringFormat.matching(self.values, field_name(self.name))
        self.sample = next(iter(self.values), None)
        self._open_if_not_enum_like()

    def merge(self, other: TypeDef) -> Self:
        assert isinstance(other, MaybeStringEnumDef)
        self.formats &= other.formats
        self.values.update(other.values)
        self.is_open = self.is_open or other.is_open
        self.sample = self.sample if self.sample is not None else other.sample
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
class NumberDef(TypeDef):
    type: TypeEnum
    options: Options = field(repr=False, compare=False)
    # Int values while few enough to be a Literal
    values: Counter[int] = field(default_factory=Counter[int])
    count: int = field(default=1, repr=False)
    minimum: float = field(default=0, repr=False, compare=False)
    maximum: float = field(default=0, repr=False, compare=False)
    is_open: bool = field(default=False, repr=False)
    formats: set[NumberFormat] = field(default_factory=set[NumberFormat], repr=False)

    @classmethod
    def of(cls, value: int | float, name: str, options: Options) -> Self:
        is_int = isinstance(value, int)
        return cls(
            name=name,
            type=TypeEnum.INT if is_int else TypeEnum.FLOAT,
            options=options,
            values=Counter([value]) if is_int else Counter[int](),
            minimum=value,
            maximum=value,
            is_open=not is_int,
            formats=NumberFormat.matching(value, field_name(name)),
        )

    def merge(self, other: TypeDef) -> Self:
        assert isinstance(other, NumberDef)
        if other.type == TypeEnum.FLOAT:
            self.type = TypeEnum.FLOAT
        self.count += other.count
        self.minimum = min(self.minimum, other.minimum)
        self.maximum = max(self.maximum, other.maximum)
        self.formats &= other.formats
        self.values.update(other.values)
        self.is_open = (
            self.is_open
            or other.is_open
            or len(self.values) > self.options.max_literal_values
        )
        if self.is_open:
            self.values.clear()
        return self

    @property
    def is_literal(self) -> bool:
        """Ints with a few values, each seen many times: likely codes, not counts."""
        repeats = self.options.min_int_literal_repeats
        return (
            not self.is_open
            and len(self.values) > 1
            and self.options.is_enum_like(self.values)
            and self.count >= repeats * len(self.values)
        )

    @property
    def format(self) -> NumberFormat | None:
        return NumberFormat.preferred(self.formats)


@dataclass(kw_only=True)
class ObjectDef(TypeDef):
    properties: dict[str, TypeDef]
    type: TypeEnum = field(init=False, default=TypeEnum.OBJECT, repr=False)
    count: int = field(default=1, repr=False, init=False)
    keys_statistic: Counter[str] = field(
        default_factory=Counter[str], repr=False, init=False
    )

    def __post_init__(self) -> None:
        self.keys_statistic.update(self.properties.keys())

    def merge(self, other: TypeDef) -> Self:
        assert isinstance(other, ObjectDef)
        self.count += other.count
        self.keys_statistic.update(other.keys_statistic)
        for key, value in other.properties.items():
            if key in self.properties:
                value = merge_types(self.properties[key], value)
            self.properties[key] = value
        return self

    @property
    def not_required_keys(self) -> set[str]:
        return {key for key in self.properties if self.keys_statistic[key] < self.count}


@dataclass(kw_only=True)
class MapDef(TypeDef):
    keys: MaybeStringEnumDef | None
    values: TypeDef
    type: TypeEnum = field(init=False, default=TypeEnum.MAP, repr=False)

    def merge(self, other: TypeDef) -> Self:
        assert isinstance(other, MapDef)
        if self.keys is None or other.keys is None:
            self.keys = self.keys or other.keys
        else:
            self.keys.merge(other.keys)
        self.values = merge_types(self.values, other.values)
        return self


@dataclass(kw_only=True)
class TaggedUnionDef(TypeDef):
    """Objects told apart by tags, or by key sets for untagged unions."""

    # Variant path -> definition of that variant
    variants: dict[str, MapDef | ObjectDef]
    type: TypeEnum = field(init=False, default=TypeEnum.TAGGED_UNION, repr=False)

    def merge(self, other: TypeDef) -> Self:
        assert isinstance(other, TaggedUnionDef)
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
    type: TypeEnum = field(init=False, default=TypeEnum.ARRAY, repr=False)

    def merge(self, other: TypeDef) -> Self:
        assert isinstance(other, ArrayDef)
        self.items = merge_types(self.items, other.items)
        return self


@dataclass(kw_only=True)
class OneOfDef(TypeDef):
    items: list[TypeDef]
    type: TypeEnum = field(init=False, default=TypeEnum.ONE_OF, repr=False)


@dataclass(kw_only=True)
class NeverDef(TypeDef):
    name: str = "__never__"
    type: TypeEnum = TypeEnum.NEVER


def merge_types(a: TypeDef, b: TypeDef) -> TypeDef:
    """Merge two definitions of the same value, keeping a's items first."""
    if isinstance(a, NeverDef):
        return b
    if isinstance(b, NeverDef):
        return a
    if a.name != b.name:
        raise TypeError(f"Cannot merge {a.name=} and {b.name=}")
    items = list(a.items) if isinstance(a, OneOfDef) else [a]
    for item in b.items if isinstance(b, OneOfDef) else [b]:
        for i, existing in enumerate(items):
            if existing.kind == item.kind:
                items[i] = existing.merge(item)
                break
        else:
            items.append(item)
    return items[0] if len(items) == 1 else OneOfDef(name=a.name, items=items)


def rebased(type_def: TypeDef, old: str, new: str) -> TypeDef:
    """A deep copy whose paths starting with `old` start with `new` instead."""

    def rebase(path: str) -> str:
        return new + path.removeprefix(old) if path.startswith(old) else path

    def walk(value: object) -> None:
        match value:
            case TaggedUnionDef():
                value.variants = {rebase(p): v for p, v in value.variants.items()}
            case _:
                pass
        if isinstance(value, TypeDef):
            value.name = rebase(value.name)
            for f in dataclasses.fields(value):
                walk(getattr(value, f.name))
        elif isinstance(value, dict | list):
            items = cast(dict[object, object] | list[object], value)
            for item in items.values() if isinstance(items, dict) else items:
                walk(item)

    result = copy.deepcopy(type_def)
    walk(result)
    return result


def merged_variants(union: TaggedUnionDef, path: str) -> list[TypeDef]:
    """The variants of `union` under `path`, merged into one definition each
    of a kind (ObjectDef, MapDef), named after `path`."""
    result: TypeDef = NeverDef()
    for variant_path, variant in union.variants.items():
        if variant_path.startswith(path):
            result = merge_types(result, rebased(variant, variant_path, path))
    return result.items if isinstance(result, OneOfDef) else [result]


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
            case bool() | None:
                type_ = TypeEnum.BOOL if obj is not None else TypeEnum.NONE
                return LiteralTypeDef(name=name, type=type_)
            case int() | float():
                return NumberDef.of(obj, name, self.options)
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
            tags = tag_keys(path)
            obj_def = ObjectDef(
                name=path,
                properties={
                    key: TagDef.of(cast(TagValue, value), f"{path}/{key}")
                    if key in tags
                    else self.build(value, f"{path}/{key}")
                    for key, value in obj.items()
                },
            )
        if path == name:
            return obj_def
        return TaggedUnionDef(name=name, variants={path: obj_def})


def build_types(
    records: Iterable[object],
    layout: Layout,
    options: Options = Options(),
    workers: Workers | None = None,
) -> TypeDef:
    """Merge the type of every record into one TypeDef, by parts in `workers`
    when the records split."""
    build = functools.partial(build_part, layout=layout, options=options)
    parts = workers.map(build, records) if workers else None
    return functools.reduce(merge_types, parts, NeverDef()) if parts else build(records)


def build_part(records: Iterable[object], layout: Layout, options: Options) -> TypeDef:
    builder = TypeBuilder(layout, options)
    result: TypeDef = NeverDef()
    for record in records:
        result = merge_types(result, builder.build(record))
    return result
